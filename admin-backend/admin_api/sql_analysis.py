"""SQL 분석 (서버 게이트용): 쿼리 종류와 테이블별 종류를 PostgreSQL 문법 분석기(pglast)로 뽑는다.

PC Gateway의 mcp-gateway/src/sql-summary.ts와 같은 분류를 쓰되, 판정에 맞게 고쳤다 (명세 PR A, A-4).
- TRUNCATE는 ddl, COPY는 copy로 본다.
- 테이블마다 필요한 종류를 준다 (INSERT/UPDATE/DELETE 대상은 그 종류, 그 밖은 read, DDL 안은 ddl).
- CTE 이름은 그 CTE가 보이는 범위 안에서만 테이블이 아니다. PC 쪽처럼 문장 전체에서 빼면,
  바깥의 실제 테이블 접근이 CTE 이름과 같을 때 가려진다.
- 예외를 밖으로 던지지 않는다. 어떤 오류든 action='unknown'을 돌려준다. 오류 문구는 남기지 않는다 (SQL 조각이 섞일 수 있음).
- 한계: 함수·트리거 안에서 일어나는 쓰기, DO 블록과 동적 SQL 안의 문장은 보이지 않는다.
  그래서 읽기 요청은 읽기 전용 계정으로 보내는 것(PR B·C)으로 막는다.
"""
import re
from dataclasses import dataclass

from pglast import ast, parse_sql

MAX_SQL_BYTES = 100_000
MAX_DEPTH = 2000
DEFAULT_SCHEMA = 'public'
OTHER = 'other'
NAME_PART = re.compile(r'^[a-z_][a-z0-9_$]{0,62}$')

# 낮은 것부터 위험한 순서. 차단 종류끼리의 순서는 결과에 영향이 없다.
ACTION_ORDER = ('read', 'insert', 'update', 'delete', 'ddl', 'copy', 'other', 'privilege', 'unknown')
RANK = {kind: index for index, kind in enumerate(ACTION_ORDER)}
TABLE_KINDS = ('read', 'insert', 'update', 'delete', 'ddl')

WRITE_KINDS = {'InsertStmt': 'insert', 'UpdateStmt': 'update', 'DeleteStmt': 'delete'}
WRITE_NODES = {'InsertStmt', 'UpdateStmt', 'DeleteStmt', 'MergeStmt'}
WITH_OWNERS = {'SelectStmt', 'InsertStmt', 'UpdateStmt', 'DeleteStmt', 'MergeStmt'}
PRIVILEGE_STATEMENTS = {
    'GrantStmt', 'GrantRoleStmt', 'CreateRoleStmt', 'AlterRoleStmt', 'AlterRoleSetStmt', 'DropRoleStmt',
    'AlterDefaultPrivilegesStmt', 'AlterOwnerStmt', 'ReassignOwnedStmt', 'DropOwnedStmt',
}
DDL_STATEMENTS = {
    'TruncateStmt', 'DropStmt', 'IndexStmt', 'ViewStmt', 'RuleStmt', 'RenameStmt', 'CommentStmt',
    'CompositeTypeStmt', 'DefineStmt', 'SecLabelStmt', 'ImportForeignSchemaStmt', 'RefreshMatViewStmt',
}
DROPPED_TABLES = {'OBJECT_TABLE', 'OBJECT_VIEW', 'OBJECT_MATVIEW', 'OBJECT_FOREIGN_TABLE'}
# SET ROLE과 같은 효과를 내는 설정 이름
ROLE_SETTINGS = {'role', 'session_authorization'}
# EXPLAIN (ANALYZE off)처럼 끈 경우. 그 밖의 값은 켠 것으로 본다.
OPTION_OFF = {'f', 'fa', 'fal', 'fals', 'false', 'n', 'no', 'of', 'off', '0'}


@dataclass(frozen=True)
class TableUse:
    table: str  # 'schema.table' 또는 'other' (규칙 밖 이름)
    kind: str   # read | insert | update | delete | ddl


@dataclass(frozen=True)
class Analysis:
    action: str                 # 요청 전체에서 가장 위험한 종류
    tables: tuple[TableUse, ...]  # 테이블마다 가장 위험한 종류 하나


def analyze(sql: object, default_schema: str = DEFAULT_SCHEMA) -> Analysis:
    unknown = Analysis('unknown', ())
    if not isinstance(sql, str) or len(sql.encode('utf-8')) > MAX_SQL_BYTES:
        return unknown
    try:
        raw_statements = parse_sql(sql)
        if not raw_statements:
            return unknown
        walker = _Walker(default_schema)
        for raw in raw_statements:
            walker.visit(raw.stmt, frozenset(), 'read', True, 0)
        kinds = walker.ops + list(walker.tables.values())
        if not kinds:
            return unknown
        action = max(kinds, key=RANK.__getitem__)
        tables = tuple(TableUse(table, kind) for table, kind in sorted(walker.tables.items()))
        return Analysis(action, tables)
    except Exception:  # noqa: BLE001 - 분석기 오류 문구에는 SQL 조각이 들어갈 수 있어 남기지 않는다
        return unknown


def _name(value: object) -> str:
    """pglast가 주는 열거형 값을 이름 문자열로 바꾼다."""
    return str(getattr(value, 'name', value))


def _string(node: object) -> str | None:
    if isinstance(node, ast.String):
        return node.sval
    return None


def _analyzes(options: object) -> bool:
    """EXPLAIN 옵션에 ANALYZE가 켜져 있는지. 실제로 실행되는 경우만 참이다."""
    if not isinstance(options, (list, tuple)):
        return False
    for option in options:
        if not isinstance(option, ast.DefElem) or option.defname != 'analyze':
            continue
        arg = option.arg
        if arg is None:
            return True  # EXPLAIN ANALYZE
        if isinstance(arg, ast.String):
            return str(arg.sval).lower() not in OPTION_OFF
        if isinstance(arg, ast.Boolean):
            return bool(arg.boolval)
        if isinstance(arg, ast.Integer):
            return arg.ival != 0
        return True
    return False


class _Walker:
    def __init__(self, default_schema: str):
        self.default_schema = default_schema
        self.ops: list[str] = []
        self.tables: dict[str, str] = {}

    # ── 테이블 기록 ─────────────────────────────────────────
    def _add_table(self, parts: list[str], kind: str) -> None:
        if len(parts) == 3:  # catalog.schema.table: 다른 DB일 수 있어 규칙 밖으로 본다
            key = OTHER
        else:
            schema, name = ([self.default_schema] + parts) if len(parts) == 1 else parts
            key = f'{schema}.{name}' if NAME_PART.match(schema) and NAME_PART.match(name) else OTHER
        current = self.tables.get(key)
        if current is None or RANK[kind] > RANK[current]:
            self.tables[key] = kind

    def _add_relation(self, rel: ast.RangeVar, kind: str) -> None:
        self._add_table(_range_parts(rel), kind)

    # ── 방문 ───────────────────────────────────────────────
    def visit(self, node: object, scope: frozenset[str], mode: str, execute: bool, depth: int) -> None:
        if depth > MAX_DEPTH:
            raise RecursionError('too deep')
        if isinstance(node, (list, tuple)):
            for item in node:
                self.visit(item, scope, mode, execute, depth + 1)
            return
        if not isinstance(node, ast.Node):
            return
        if isinstance(node, ast.RangeVar):
            self._range_var(node, scope, mode, execute)
            return
        if isinstance(node, ast.FuncCall):
            self._func_call(node, execute)

        name = type(node).__name__
        skip: set[str] = set()
        if name in WITH_OWNERS and getattr(node, 'withClause', None) is not None:
            scope = self._with(node.withClause, scope, mode, execute, depth)
            skip.add('withClause')

        if name == 'SelectStmt':
            self._op('ddl' if node.intoClause is not None else 'read', execute)
            if node.intoClause is not None:
                self._add_relation(node.intoClause.rel, 'ddl' if execute else 'read')
                skip.add('intoClause')
        elif name in WRITE_KINDS:
            kind = WRITE_KINDS[name]
            self._op(kind, execute)
            self._add_relation(node.relation, kind if execute else 'read')
            skip.add('relation')
        elif name == 'MergeStmt':
            kind = _merge_kind(node.mergeWhenClauses)
            self._op(kind, execute)
            self._add_relation(node.relation, kind if execute else 'read')
            skip.add('relation')
        elif name == 'TruncateStmt':
            self._op('ddl', execute)
            for rel in node.relations or ():
                self._add_relation(rel, 'ddl' if execute else 'read')
            return
        elif name == 'DropStmt':
            self._op('ddl', execute)
            if _name(node.removeType) in DROPPED_TABLES:
                for obj in node.objects or ():
                    # 이름 목록은 문자열 노드의 튜플이다 (pglast는 별도 List 노드를 쓰지 않는다)
                    parts = [_string(item) for item in obj] if isinstance(obj, (list, tuple)) else []
                    if parts and all(part is not None for part in parts):
                        self._add_table(parts, 'ddl' if execute else 'read')
            return
        elif name == 'CopyStmt':
            self._op('copy', execute)
            if node.relation is not None:
                self._add_relation(node.relation, 'read')
                skip.add('relation')
        elif name == 'ExplainStmt':
            analyzed = _analyzes(node.options)
            self.visit(node.query, scope, 'read', execute and analyzed, depth + 1)
            return
        elif name == 'VariableSetStmt':
            self._op('privilege' if str(node.name).lower() in ROLE_SETTINGS else 'other', execute)
            return
        elif name == 'VariableShowStmt':
            self._op('read', execute)
            return
        elif name == 'TransactionStmt':
            self._op('other', execute)
            return
        elif name == 'AlterTableStmt':
            owner = any(isinstance(cmd, ast.AlterTableCmd) and _name(cmd.subtype) == 'AT_ChangeOwner'
                        for cmd in node.cmds or ())
            self._op('privilege' if owner else 'ddl', execute)
            if node.relation is not None:
                self._add_relation(node.relation, 'ddl' if execute else 'read')
                skip.add('relation')
            mode = 'ddl' if not owner else 'read'
        elif name in PRIVILEGE_STATEMENTS:
            self._op('privilege', execute)
        elif name in DDL_STATEMENTS or re.match(r'^(Create|Alter|Drop)', name):
            self._op('ddl', execute)
            mode = 'ddl'
        elif name.endswith('Stmt') and name != 'RawStmt':
            self._op('other', execute)  # 분류되지 않은 문장은 모두 차단 대상

        for field in type(node).__slots__:
            if field in skip or field == 'ancestors':
                continue
            self.visit(getattr(node, field, None), scope, mode, execute, depth + 1)

    def _op(self, kind: str, execute: bool) -> None:
        # 실행되지 않는 문장(EXPLAIN without ANALYZE)은 읽기로 본다
        self.ops.append(kind if execute else 'read')

    def _with(self, clause: ast.WithClause, scope: frozenset[str], mode: str, execute: bool,
              depth: int) -> frozenset[str]:
        names = [cte.ctename for cte in clause.ctes or ()]
        for index, cte in enumerate(clause.ctes or ()):
            # 재귀가 아니면 CTE는 앞에 선언된 CTE만 본다. 재귀면 자기 자신까지 본다.
            visible = scope | (frozenset(names) if clause.recursive else frozenset(names[:index]))
            self.visit(cte.ctequery, visible, mode, execute, depth + 1)
        return scope | frozenset(names)

    def _range_var(self, rel: ast.RangeVar, scope: frozenset[str], mode: str, execute: bool) -> None:
        if rel.schemaname is None and rel.catalogname is None and rel.relname in scope:
            return  # 같은 문장 안에서 정의한 CTE를 가리킨다. 테이블이 아니다.
        self._add_relation(rel, mode if execute else 'read')

    def _func_call(self, call: ast.FuncCall, execute: bool) -> None:
        name = call.funcname[-1] if call.funcname else None
        if _string(name) != 'set_config':
            return
        first = call.args[0] if call.args else None
        value = first.val if isinstance(first, ast.A_Const) else None
        constant = _string(value)
        # 설정 이름을 모르면 무엇을 바꾸는지 알 수 없으므로 권한 변경으로 본다
        if constant is None or constant.lower() in ROLE_SETTINGS:
            self._op('privilege', execute)
        else:
            self._op('other', execute)


def _range_parts(rel: ast.RangeVar) -> list[str]:
    parts = [rel.catalogname, rel.schemaname, rel.relname]
    return [part for part in parts if part is not None]


def _merge_kind(clauses: object) -> str:
    kinds = []
    for clause in clauses or ():
        if isinstance(clause, ast.MergeWhenClause):
            kinds.append({'CMD_INSERT': 'insert', 'CMD_UPDATE': 'update', 'CMD_DELETE': 'delete'}.get(
                _name(clause.commandType), 'update'))
    return max(kinds, key=RANK.__getitem__) if kinds else 'update'
