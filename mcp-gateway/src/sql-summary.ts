// SQL 분석: execute_sql 요청의 SQL에서 문장 종류와 테이블 이름만 뽑는다 (docs/GATEWAY_LOG_SPEC.md 2절).
//
// - 1계층(동작 단위 차단)과 2계층(이상탐지 로그) 모두 이 결과를 쓴다.
// - PostgreSQL의 실제 문법 분석기(libpg-query, WASM)를 쓴다. 앞 단어만 보면 `WITH … DELETE` 같은 SQL을 놓친다.
// - SQL 원문·값·주석·오류 문구는 돌려주지 않는다. 종류와 규칙에 맞는 테이블 이름만 남긴다.
// - 어떤 입력에도 예외를 던지지 않는다. 분석하지 못하면 action이 'unknown'이다.
//   차단에 쓸 때는 'unknown'을 막아야 한다 (fail-closed). 그러지 않으면 분석기를 헷갈리게 하는 SQL로 우회할 수 있다.
// - 함수·트리거 안에서 일어나는 쓰기, DO 블록·동적 SQL 안의 문장은 보이지 않는다.

import { loadModule, parseSync } from 'libpg-query';

export type SqlKind = 'read' | 'insert' | 'update' | 'delete' | 'ddl' | 'privilege' | 'other';
export type SqlAction = SqlKind | 'unknown';

export interface SqlSummary {
  /** 요청 전체의 종류. 문장이 여럿이면 가장 위험한 것 */
  action: SqlAction;
  /** 문장별 종류 (순서대로). 분석하지 못하면 빈 배열 */
  statements: SqlKind[];
  /** 로그에 남길 테이블 이름. 최대 10개, 이름 합계 600바이트 */
  tables: string[];
  /** 중복을 뺀 전체 테이블 수 (tables에 다 담지 못해도 센다) */
  tableCount: number;
}

export interface ToolCallSummary {
  action: SqlAction | 'search' | 'tool_call';
  /** JSON.stringify(arguments)의 UTF-8 바이트 수 */
  requestBytes: number;
  /** execute_sql이고 sql이 문자열일 때만 */
  sql?: SqlSummary;
}

export const MAX_SQL_BYTES = 100_000;
export const MAX_TABLES = 10;
export const MAX_TABLE_BYTES = 600;
export const MAX_TABLE_COUNT = 1000;
export const OTHER_TABLE = 'other';

// 낮은 것부터. 여러 문장이면 가장 뒤(위험한) 값을 쓴다.
const RISK: SqlKind[] = ['read', 'other', 'insert', 'update', 'delete', 'ddl', 'privilege'];
// 따옴표 없이 쓴 이름은 분석기가 소문자로 바꾼다. 이 규칙 밖(대문자·공백·한글 등)은 'other'로 남긴다.
const NAME_PART = /^[a-z_][a-z0-9_$]{0,62}$/;
const MAX_DEPTH = 2000;

const FIXED_KIND: Record<string, SqlKind> = {
  InsertStmt: 'insert',
  UpdateStmt: 'update',
  DeleteStmt: 'delete',
  TruncateStmt: 'ddl', // 구조 변경(D-4): 서버 게이트와 같은 분류
  VariableShowStmt: 'read',
  GrantStmt: 'privilege',
  GrantRoleStmt: 'privilege',
  CreateRoleStmt: 'privilege',
  AlterRoleStmt: 'privilege',
  AlterRoleSetStmt: 'privilege',
  DropRoleStmt: 'privilege',
  AlterDefaultPrivilegesStmt: 'privilege',
  AlterOwnerStmt: 'privilege',
  ReassignOwnedStmt: 'privilege',
  DropOwnedStmt: 'privilege',
  IndexStmt: 'ddl',
  ViewStmt: 'ddl',
  RuleStmt: 'ddl',
  RenameStmt: 'ddl',
  CommentStmt: 'ddl',
  CompositeTypeStmt: 'ddl',
  DefineStmt: 'ddl',
  SecLabelStmt: 'ddl',
  ImportForeignSchemaStmt: 'ddl',
  RefreshMatViewStmt: 'ddl',
};
// 쓰기 문장의 대상(relation)은 CTE와 이름이 같아도 실제 테이블이다.
const WRITE_TARGETS = new Set(['InsertStmt', 'UpdateStmt', 'DeleteStmt', 'MergeStmt']);
const DROPPED_TABLES = new Set(['OBJECT_TABLE', 'OBJECT_VIEW', 'OBJECT_MATVIEW', 'OBJECT_FOREIGN_TABLE']);
// EXPLAIN (ANALYZE off) 처럼 끈 경우. 그 밖의 값은 켠 것으로 본다 (실행되는 쪽으로 판단).
const OPTION_OFF = /^(f|fa|fal|fals|false|n|no|of|off|0)$/i;
// SET ROLE과 같은 효과를 내는 설정 이름
const ROLE_SETTINGS = new Set(['role', 'session_authorization']);
const MERGE_ACTIONS: Record<string, SqlKind> = { CMD_INSERT: 'insert', CMD_UPDATE: 'update', CMD_DELETE: 'delete' };

type Node = Record<string, unknown>;

let ready = false;

/** Gateway 시작 시 한 번 부른다. 실패하면 모든 SQL이 'unknown'이 된다. */
export async function loadSqlParser(): Promise<boolean> {
  try {
    await loadModule();
    ready = true;
  } catch {
    ready = false;
  }
  return ready;
}

function unknown(): SqlSummary {
  return { action: 'unknown', statements: [], tables: [], tableCount: 0 };
}

function isNode(value: unknown): value is Node {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function summarizeSql(sql: unknown): SqlSummary {
  if (!ready || typeof sql !== 'string' || Buffer.byteLength(sql, 'utf8') > MAX_SQL_BYTES) return unknown();
  try {
    const stmts = parseSync(sql).stmts ?? [];
    if (stmts.length === 0) return unknown();
    const statements: SqlKind[] = [];
    const found = new Map<string, string>(); // 원래 이름 → 로그에 남길 이름
    for (const raw of stmts) {
      if (!isNode(raw.stmt)) return unknown();
      const risk = riskIn(raw.stmt, 0);
      statements.push(risk < 0 ? 'other' : RISK[risk]);
      new TableCollector(raw.stmt, found).run();
    }
    return { action: riskiest(statements), statements, ...tableList(found) };
  } catch {
    // 분석기 오류 문구에는 SQL 조각이 들어갈 수 있으므로 어디에도 남기지 않는다.
    return unknown();
  }
}

/** tools/call 하나의 요약. 1계층 정책 확인과 행동 로그에 함께 쓴다. */
export function summarizeToolCall(toolName: unknown, args: unknown): ToolCallSummary {
  let requestBytes = 0;
  try {
    requestBytes = Math.min(Buffer.byteLength(JSON.stringify(args ?? {}) ?? '', 'utf8'), 2 ** 31 - 1);
  } catch {
    // arguments는 JSON에서 온 값이라 실제로는 여기 오지 않는다.
  }
  if (toolName === 'search_objects') return { action: 'search', requestBytes };
  if (toolName !== 'execute_sql') return { action: 'tool_call', requestBytes };
  const sql = isNode(args) ? args.sql : undefined;
  if (typeof sql !== 'string') return { action: 'unknown', requestBytes };
  const summary = summarizeSql(sql);
  return { action: summary.action, requestBytes, sql: summary };
}

function riskiest(kinds: SqlKind[]): SqlKind {
  return RISK[Math.max(...kinds.map((kind) => RISK.indexOf(kind)))];
}

/** 하위 트리에서 가장 위험한 문장의 순위. 문장이 없으면 -1 */
function riskIn(value: unknown, depth: number): number {
  if (depth > MAX_DEPTH) throw new Error('too deep');
  if (Array.isArray(value)) return value.reduce((best: number, item) => Math.max(best, riskIn(item, depth + 1)), -1);
  if (!isNode(value)) return -1;
  let best = -1;
  for (const [key, child] of Object.entries(value)) {
    const risk = key.endsWith('Stmt') && isNode(child) ? statementRisk(key, child, depth) : riskIn(child, depth + 1);
    best = Math.max(best, risk, key === 'FuncCall' && isNode(child) ? functionRisk(child) : -1);
  }
  return best;
}

/**
 * 함수 안에서 하는 일은 볼 수 없다. 다만 set_config는 SET과 같으므로 SET처럼 본다.
 * set_config('role', …)는 SET ROLE과 같고, 설정 이름이 상수가 아니면 무엇을 바꾸는지 몰라 권한 변경으로 본다.
 */
function functionRisk(call: Node): number {
  const name = Array.isArray(call.funcname) ? call.funcname.at(-1) : undefined;
  if (!isNode(name) || !isNode(name.String) || name.String.sval !== 'set_config') return -1;
  const first = Array.isArray(call.args) ? call.args[0] : undefined;
  const constant = isNode(first) && isNode(first.A_Const) && isNode(first.A_Const.sval) ? first.A_Const.sval.sval : undefined;
  if (typeof constant !== 'string') return RISK.indexOf('privilege');
  return RISK.indexOf(ROLE_SETTINGS.has(constant.toLowerCase()) ? 'privilege' : 'other');
}

function statementRisk(type: string, body: Node, depth: number): number {
  const read = RISK.indexOf('read');
  // EXPLAIN은 실행하지 않는다. EXPLAIN ANALYZE는 실제로 실행하므로 안쪽 문장으로 판단한다.
  if (type === 'ExplainStmt') return analyzes(body.options) ? Math.max(read, riskIn(body.query, depth + 1)) : read;
  return Math.max(RISK.indexOf(baseKind(type, body)), riskIn(body, depth + 1));
}

function baseKind(type: string, body: Node): SqlKind {
  switch (type) {
    case 'SelectStmt':
      return body.intoClause ? 'ddl' : 'read'; // SELECT INTO는 테이블을 만든다
    case 'CopyStmt':
      if (body.is_from) return 'insert';
      // COPY TO STDOUT은 조회. 서버 파일·프로그램으로 내보내면 그 밖의 동작이다.
      return body.filename || body.is_program ? 'other' : 'read';
    case 'VariableSetStmt':
      return ROLE_SETTINGS.has(String(body.name)) ? 'privilege' : 'other';
    case 'MergeStmt':
      return mergeKind(body.mergeWhenClauses);
    case 'AlterTableStmt':
      return changesOwner(body.cmds) ? 'privilege' : 'ddl'; // ALTER TABLE … OWNER TO
  }
  return FIXED_KIND[type] ?? (/^(Create|Alter|Drop)/.test(type) ? 'ddl' : 'other');
}

/** MERGE는 WHEN 절마다 추가·수정·삭제를 할 수 있다. 가장 위험한 것을 쓰고, 모르면 수정으로 본다. */
function mergeKind(clauses: unknown): SqlKind {
  const kinds = (Array.isArray(clauses) ? clauses : [])
    .map((clause) => (isNode(clause) && isNode(clause.MergeWhenClause) ? MERGE_ACTIONS[String(clause.MergeWhenClause.commandType)] : undefined))
    .filter((kind): kind is SqlKind => kind !== undefined);
  return kinds.length > 0 ? riskiest(kinds) : 'update';
}

function changesOwner(cmds: unknown): boolean {
  return Array.isArray(cmds) && cmds.some((cmd) => isNode(cmd) && isNode(cmd.AlterTableCmd) && cmd.AlterTableCmd.subtype === 'AT_ChangeOwner');
}

function analyzes(options: unknown): boolean {
  if (!Array.isArray(options)) return false;
  return options.some((option) => {
    const elem = isNode(option) && isNode(option.DefElem) ? option.DefElem : undefined;
    if (elem?.defname !== 'analyze') return false;
    const arg = elem.arg;
    if (!isNode(arg)) return true; // EXPLAIN ANALYZE, EXPLAIN (ANALYZE)
    if (isNode(arg.String)) return !OPTION_OFF.test(String(arg.String.sval ?? ''));
    if (isNode(arg.Boolean)) return arg.Boolean.boolval === true;
    if (isNode(arg.Integer)) return Number(arg.Integer.ival ?? 0) !== 0;
    return true;
  });
}

/** 문장 하나에서 테이블 이름을 모은다. CTE 이름은 테이블이 아니므로 뺀다. */
class TableCollector {
  private readonly cteNames = new Set<string>();
  private readonly targets = new Set<Node>();

  constructor(private readonly stmt: Node, private readonly found: Map<string, string>) {}

  run(): void {
    this.findCtes(this.stmt, 0);
    this.visit(this.stmt, 0);
  }

  private findCtes(value: unknown, depth: number): void {
    if (depth > MAX_DEPTH) throw new Error('too deep');
    if (Array.isArray(value)) return value.forEach((item) => this.findCtes(item, depth + 1));
    if (!isNode(value)) return;
    const cte = value.CommonTableExpr;
    if (isNode(cte) && typeof cte.ctename === 'string') this.cteNames.add(cte.ctename);
    for (const child of Object.values(value)) this.findCtes(child, depth + 1);
  }

  private visit(value: unknown, depth: number): void {
    if (depth > MAX_DEPTH) throw new Error('too deep');
    if (Array.isArray(value)) return value.forEach((item) => this.visit(item, depth + 1));
    if (!isNode(value)) return;
    if (typeof value.relname === 'string') this.addRangeVar(value);
    for (const [key, child] of Object.entries(value)) {
      if (!isNode(child)) continue;
      if (WRITE_TARGETS.has(key) && isNode(child.relation)) this.targets.add(child.relation);
      if (key === 'DropStmt') this.addDropped(child);
    }
    for (const child of Object.values(value)) this.visit(child, depth + 1);
  }

  private addRangeVar(rv: Node): void {
    const schema = typeof rv.schemaname === 'string' ? rv.schemaname : undefined;
    const table = rv.relname as string;
    if (!schema && this.cteNames.has(table) && !this.targets.has(rv)) return;
    this.add(schema ? [schema, table] : [table]);
  }

  /** DROP TABLE의 대상은 RangeVar가 아니라 이름 목록이다. */
  private addDropped(drop: Node): void {
    if (!DROPPED_TABLES.has(String(drop.removeType)) || !Array.isArray(drop.objects)) return;
    for (const object of drop.objects) {
      const items = isNode(object) && isNode(object.List) && Array.isArray(object.List.items) ? object.List.items : [];
      const parts = items.map((item) => (isNode(item) && isNode(item.String) ? item.String.sval : undefined));
      if (parts.length > 0 && parts.every((part): part is string => typeof part === 'string')) this.add(parts);
    }
  }

  /** [catalog,] [schema,] table. 데이터베이스 이름(catalog)은 남기지 않는다. */
  private add(parts: string[]): void {
    const name = parts.slice(-2);
    const key = JSON.stringify(name);
    if (this.found.has(key)) return;
    this.found.set(key, name.every((part) => NAME_PART.test(part)) ? name.join('.') : OTHER_TABLE);
  }
}

function tableList(found: Map<string, string>): Pick<SqlSummary, 'tables' | 'tableCount'> {
  const tables: string[] = [];
  let bytes = 0;
  for (const name of new Set(found.values())) {
    // 이름 규칙상 ASCII뿐이라 글자 수가 바이트 수다.
    if (tables.length >= MAX_TABLES || bytes + name.length > MAX_TABLE_BYTES) break;
    tables.push(name);
    bytes += name.length;
  }
  return { tables, tableCount: Math.min(found.size, MAX_TABLE_COUNT) };
}
