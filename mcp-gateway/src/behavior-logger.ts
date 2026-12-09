import { randomUUID } from 'node:crypto';
import { appendFileSync, mkdirSync, readdirSync, readFileSync, renameSync, unlinkSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

import { summarizeToolCall, type SqlKind } from './sql-summary.js';

type Message = Record<string, any>;
export interface EventMetadata {
  transport: 'stdio'; resource_type: 'service';
  // docs/GATEWAY_LOG_SPEC.md 2절. 값을 모르면 키를 생략한다.
  request_bytes?: number; tables?: string[]; table_count?: number;
  result_count?: number; rows_affected?: number;
}
export interface BehaviorEvent {
  timestamp: string; user_id: string; agent_id: string; session_id: string;
  request_id: string; sequence_no: number; tool_name: string; action: string;
  resource: string; status: 'success' | 'failure' | 'denied'; duration_ms: number;
  error_code: string | null;
  metadata: EventMetadata;
}

const MAX_INT = 2147483647;
// behavior_logs.error_code 식별자 규칙 (행동 로그 명세와 같다)
const DENIAL_REASON = /^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$/;
const WRITES = new Set<SqlKind>(['insert', 'update', 'delete']);

/**
 * DBHub execute_sql 응답의 statements[]에서 행 수만 센다 (docs/GATEWAY_LOG_SPEC.md 2절 "행 수를 세는 법").
 * result_count: 에이전트가 받은 행 수. rows_affected: 쓰기 문장이 바꾼 행 수 (쓰기가 없으면 생략).
 * 문장 수가 분석 결과와 다르면 종류를 모르는 것으로 센다.
 */
export function countRows(statements: unknown, kinds?: SqlKind[]): Pick<EventMetadata, 'result_count' | 'rows_affected'> | undefined {
  if (!Array.isArray(statements)) return undefined;
  const paired = kinds?.length === statements.length ? kinds : undefined;
  let returned = 0;
  let changed: number | undefined;
  statements.forEach((statement, i) => {
    const rows = Array.isArray(statement?.rows) ? statement.rows.length : 0;
    const count = Number.isSafeInteger(statement?.count) && statement.count > 0 ? statement.count : 0;
    const kind = paired?.[i];
    returned += rows;
    if ((kind && WRITES.has(kind)) || (!kind && rows === 0 && count > 0)) changed = (changed ?? 0) + count;
  });
  return { result_count: Math.min(returned, MAX_INT), ...(changed === undefined ? {} : { rows_affected: Math.min(changed, MAX_INT) }) };
}
export interface DeliveryOptions {
  url: string; dir: string; timeoutMs?: number; retryMs?: number;
  report?: (message: string) => void;
  // 사용자 토큰 (Authorization: Bearer). 서버 접근 게이트로 보낼 때 지정한다. 원문은 기록하지 않는다.
  token?: string;
  // 보내기 전에 대상(주소·토큰)을 다시 정한다. 등록으로 토큰이 바뀌어도 재시작 없이 반영된다.
  resolveTarget?: () => { url: string; token?: string };
  // 401·403(토큰 없음·틀림·만료, 사용자 비활성) 뒤 다시 보내기까지 기다릴 시간
  authRetryMs?: number;
}

// 토큰은 암호화된 연결에서만 보낸다. 같은 PC(loopback)의 개발용 로그 API만 예외다.
function checkTokenTransport(url: URL, token: string | undefined): void {
  if (token === undefined) return;
  const loopback = url.hostname === '127.0.0.1' || url.hostname === 'localhost';
  if (url.protocol !== 'https:' && !loopback) {
    throw new Error('GATEWAY_LOG_TOKEN은 https 주소에서만 보냅니다 (loopback 개발 주소는 예외)');
  }
}

function checkEndpoint(raw: string, token: string | undefined): URL {
  const url = new URL(raw);
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
    throw new Error('GATEWAY_LOG_API_URL must be an HTTP(S) endpoint without credentials, query or fragment');
  }
  checkTokenTransport(url, token);
  return url;
}

// Disk-backed at-least-once delivery. Retries reuse the same session/sequence/UUID.
// Files contain only normalized events, never SQL, tool arguments or result rows.
export class EventOutbox {
  private timer: NodeJS.Timeout;
  private running?: Promise<void>;
  private stopping = false;
  private deadline = Infinity;
  private timeout: number;
  private report: (message: string) => void;
  private authBlockedUntil = 0;
  private lastToken?: string;
  constructor(private options: DeliveryOptions) {
    checkEndpoint(options.url, options.token);
    mkdirSync(options.dir, { recursive: true });
    this.timeout = options.timeoutMs ?? 2000;
    this.report = options.report ?? (() => {});
    this.timer = setInterval(() => void this.flush(), options.retryMs ?? 5000).unref();
    void this.flush();
  }
  enqueue(event: BehaviorEvent): void {
    const path = join(this.options.dir, `${event.request_id}.pending.json`);
    try {
      writeFileSync(path + '.tmp', JSON.stringify(event), { mode: 0o600 });
      renameSync(path + '.tmp', path);
      void this.flush();
    } catch {
      this.report('outbox_write_failed: event could not be persisted');
    }
  }
  flush(): Promise<void> {
    if (this.running) return this.running;
    this.running = this.deliver().catch(() => {
      this.report('outbox_read_failed: pending events retained');
    }).finally(() => { this.running = undefined; });
    return this.running;
  }
  private async deliver(): Promise<void> {
    const target = this.options.resolveTarget?.() ?? { url: this.options.url, token: this.options.token };
    // 토큰이 바뀌었으면(등록 등) 막아 둔 시간을 풀고 바로 다시 보낸다
    if (target.token !== this.lastToken) {
      this.lastToken = target.token;
      this.authBlockedUntil = 0;
    }
    if (Date.now() < this.authBlockedUntil) return;
    let endpoint: URL;
    try {
      endpoint = checkEndpoint(target.url, target.token);
    } catch (err) {
      this.report(`log_target_invalid: ${(err as Error).message}`);
      return;
    }
    // Bound each pass so an unavailable API cannot monopolize a gateway process.
    const files = readdirSync(this.options.dir).filter(f => f.endsWith('.pending.json')).slice(0, 100);
    for (const name of files) {
      if (Date.now() >= this.deadline) break;
      const path = join(this.options.dir, name);
      let payload: string;
      try { payload = readFileSync(path, 'utf8'); } catch { continue; }
      try {
        const headers: Record<string, string> = { 'Content-Type': 'application/json' };
        if (target.token) headers.Authorization = `Bearer ${target.token}`;
        const response = await fetch(endpoint.href, {
          method: 'POST', headers, body: payload,
          signal: AbortSignal.timeout(Math.max(1, Math.min(this.timeout, this.deadline - Date.now()))),
        });
        const body = await response.json().catch(() => null) as any;
        if ((response.status === 201 && typeof body?.data?.log_id === 'string') ||
            (response.status === 409 && body?.error?.code === 'duplicate_log')) {
          // 409 means the unique session sequence already exists; it is not proof of identical contents.
          const event = JSON.parse(payload) as BehaviorEvent;
          appendFileSync(join(this.options.dir, 'receipts.jsonl'), JSON.stringify({
            request_id: event.request_id, session_id: event.session_id, sequence_no: event.sequence_no,
            log_id: body?.data?.log_id ?? null, http_status: response.status,
          }) + '\n');
          try { unlinkSync(path); } catch { /* another gateway may have delivered it */ }
          this.report(`log_delivery=${response.status} sequence=${event.sequence_no}`);
        } else if (response.status === 401 || response.status === 403) {
          // 토큰이 없거나 틀리거나 만료됐거나 사용자가 비활성이다. 고치면 보낼 수 있으므로 대기 파일을 남기고 잠시 쉰다
          this.authBlockedUntil = Date.now() + (this.options.authRetryMs ?? 60000);
          this.report(`log_auth_failed=${response.status} reason=${typeof body?.reason === 'string' ? body.reason : 'unknown'}: pending events retained`);
          break;
        } else if ([400, 404, 405, 413, 422].includes(response.status)) {
          try { renameSync(path, path.replace('.pending.json', '.rejected.json')); } catch {}
          this.report(`log_rejected=${response.status}: retained for inspection`);
        } else {
          this.report(`log_delivery_retry=${response.status}: pending event retained`);
          break;
        }
      } catch {
        this.report('log_delivery_unavailable: pending event retained');
        break;
      }
    }
  }
  async close(): Promise<void> {
    if (this.stopping) return;
    this.stopping = true;
    clearInterval(this.timer);
    this.deadline = Date.now() + 5000;
    await this.flush();
    // An enqueue can occur while a previous pass is already running.
    if (Date.now() < this.deadline) await this.flush();
  }
}

type Pending = { event: BehaviorEvent; started: number; kinds?: SqlKind[] };
export class BehaviorLogger {
  private pending = new Map<string, Pending>();
  private sequence = 0;
  private timer: NodeJS.Timeout;
  constructor(private session: string, private user: string, private agent: string,
              private outbox: EventOutbox, private report: (message: string) => void,
              private responseTimeoutMs = 120000) {
    for (const value of [session, user, agent]) {
      if (!/^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$/.test(value)) throw new Error('Invalid gateway identity');
    }
    this.timer = setInterval(() => {
      for (const [key, call] of this.pending) {
        if (performance.now() - call.started >= this.responseTimeoutMs) this.finish(key, 'MCP_RESPONSE_TIMEOUT');
      }
    }, 1000).unref();
  }
  /** initialize에서 에이전트 종류를 알아낸 뒤 호출. 이후 기록하는 이벤트의 agent_id가 바뀐다. */
  setAgent(agent: string): void {
    if (!/^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$/.test(agent)) throw new Error('Invalid gateway identity');
    this.agent = agent;
  }
  observe(direction: 'client_to_server' | 'server_to_client', line: string): void {
    let msg: Message;
    try { msg = JSON.parse(line); } catch { return; }
    if (!msg || Array.isArray(msg) || msg.jsonrpc !== '2.0' ||
        !['number', 'string'].includes(typeof msg.id)) return;
    const key = JSON.stringify(msg.id); // Numeric 1 and string "1" are distinct MCP ids.
    if (direction === 'client_to_server') {
      if (msg.method !== 'tools/call') return;
      if (this.pending.has(key)) { this.report('duplicate_inflight_id: not recorded twice'); return; }
      if (this.pending.size >= 1000) { this.report('tracking_limit: tool call not recorded'); return; }
      // Only known public tool names are copied. Never copy arbitrary names/arguments/error messages.
      const tool = ['execute_sql', 'search_objects'].includes(msg.params?.name) ? msg.params.name : 'unknown_tool';
      // SQL은 여기서 분석만 하고 종류·테이블 이름·크기만 남긴다. 정책 확인 전이라 차단된 호출에도 남는다.
      const call = summarizeToolCall(msg.params?.name, msg.params?.arguments);
      const sql = call.sql && call.sql.action !== 'unknown' ? call.sql : undefined;
      this.pending.set(key, { started: performance.now(), kinds: sql?.statements, event: {
        timestamp: new Date().toISOString(), user_id: this.user, agent_id: this.agent,
        session_id: this.session, request_id: randomUUID(), sequence_no: this.sequence++,
        tool_name: tool, action: call.action, resource: 'mcp:dbhub', status: 'success',
        duration_ms: 0, error_code: null, metadata: {
          transport: 'stdio', resource_type: 'service', request_bytes: call.requestBytes,
          ...(sql ? { tables: sql.tables, table_count: sql.tableCount } : {}),
        },
      }});
    } else if (this.pending.has(key) && !msg.method) {
      // 접근 게이트가 차단한 호출: 사유 코드를 그대로 기록한다 (status=denied). 형식에 맞지 않으면 POLICY_DENY로 바꾼다.
      const denial = msg.result?.isError === true ? msg.result._meta?.['agent-sentinel/denial'] : undefined;
      if (denial !== undefined) {
        const reason = typeof denial?.reason === 'string' && DENIAL_REASON.test(denial.reason) ? denial.reason : 'POLICY_DENY';
        this.finish(key, reason, 'denied');
        return;
      }
      let error: string | null = null;
      if (msg.error) error = 'MCP_RPC_ERROR';
      else if (!msg.result || typeof msg.result !== 'object') error = 'MCP_INVALID_RESULT';
      else if (msg.result.isError === true) error = 'MCP_TOOL_ERROR';
      else {
        const parts = [msg.result.structuredContent];
        for (const item of Array.isArray(msg.result.content) ? msg.result.content : []) {
          if (item?.type === 'text') {
            try { parts.push(JSON.parse(item.text)); } catch { /* no raw text retained */ }
          }
        }
        if (parts.some(p => p && p.success === false)) error = 'TOOL_EXECUTION_FAILED';
        else {
          // 행 수만 센다. 행 내용은 남기지 않는다.
          const call = this.pending.get(key)!;
          const done = parts.find(p => p && p.success === true && Array.isArray(p.data?.statements));
          const rows = done ? countRows(done.data.statements, call.kinds) : undefined;
          if (rows) Object.assign(call.event.metadata, rows);
        }
      }
      this.finish(key, error);
    }
  }
  /** 정책에 의해 차단된 호출 (DBHub로 보내지 않음). error_code에 차단 사유를 남긴다. */
  deny(id: string | number, reason: string): void {
    this.finish(JSON.stringify(id), reason, 'denied');
  }
  private finish(key: string, error: string | null, outcome: 'failure' | 'denied' = 'failure'): void {
    const call = this.pending.get(key);
    if (!call) return;
    this.pending.delete(key);
    call.event.duration_ms = Math.min(2147483647, Math.max(0, Math.round(performance.now() - call.started)));
    call.event.status = error ? outcome : 'success';
    call.event.error_code = error;
    this.outbox.enqueue(call.event);
  }
  async close(): Promise<void> {
    clearInterval(this.timer);
    for (const key of this.pending.keys()) this.finish(key, 'MCP_SESSION_ENDED');
    await this.outbox.close();
  }
}
