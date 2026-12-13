#!/usr/bin/env node
// MCP Gateway (Wrapper) v0.1
// Claude Code <-(stdio)-> Wrapper <-(stdio)-> 중계기(remote-bridge) <-(HTTPS)-> 서버 접근 게이트 → DBHub
//
// 원본 MCP 메시지 중계 + 결과를 HTTP 로그 서버로 자동 전송. 권한 판정은 서버 접근 게이트가 한다 (PR D: PC 1차 정책 검사 삭제).
// PC에서 DBHub를 직접 띄우던 로컬 모드(--dsn, --demo)는 없앴다. PC에는 DB 접속 정보가 없다.
// stdout은 MCP JSON-RPC 전용 채널이므로 Wrapper 자체 출력은 반드시 stderr로만 보낸다.
import { spawn } from 'node:child_process';
import { dirname, join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { RawLogger, type Direction, type EndReason } from './raw-logger.js';

import { AgentIdentity } from './agent-kind.js';
import { BehaviorLogger, EventOutbox } from './behavior-logger.js';
import { localToolCall, type LocalCall, runLocalTool, toolsListKey, withLocalTools } from './local-tools.js';
import { loadSqlParser } from './sql-summary.js';
import { logTarget, remoteUrl, tokenFilePath } from './token-store.js';

function logInfo(message: string): void {
  process.stderr.write(`[mcp-gateway] ${message}\n`);
}

// 기본 로그 위치: 저장소 루트의 logs/ (git 제외 대상)
const logDir = process.env.GATEWAY_LOG_DIR ?? resolve(dirname(fileURLToPath(import.meta.url)), '../../logs');
const heartbeatMs = Number(process.env.GATEWAY_HEARTBEAT_MS) || undefined;
const rawLogger = new RawLogger(logDir, heartbeatMs);
logInfo(`session_id=${rawLogger.sessionId}, 로그 저장 위치: ${rawLogger.dir}`);
// 예전 등록 방식(--transport stdio --dsn ... 등)의 인자는 쓰지 않는다. DSN이 있을 수 있으므로 값은 남기지 않는다
if (process.argv.length > 2) logInfo(`실행 인자 ${process.argv.length - 2}개는 쓰지 않습니다 (로컬 DBHub 모드 없음)`);

// SQL 분석기(행동 로그의 SQL 종류·테이블)를 불러온다. 준비되기 전에 분석하면 첫 호출이 unknown으로 기록되므로,
// 아래에서 Claude의 요청은 이 준비가 끝난 뒤에 중계한다. 오래 걸리면 기다리지 않고 unknown으로 기록한다.
const SQL_PARSER_WAIT_MS = 10_000;
const sqlParserReady = Promise.race([
  loadSqlParser(),
  new Promise<boolean>((resolve) => {
    setTimeout(() => resolve(false), SQL_PARSER_WAIT_MS).unref();
  }),
]).then((ok) => {
  if (!ok) logInfo('SQL 분석기를 불러오지 못했거나 늦음: SQL 종류는 unknown으로 기록');
  return ok;
});

// Default identity is a local label, not an authenticated user identity.
const userId = process.env.GATEWAY_USER_ID ?? 'local-user';
// 에이전트 종류: GATEWAY_AGENT_ID로 고정하지 않으면 initialize의 clientInfo로 알아낸다 (claude_code 등)
const agent = new AgentIdentity(process.env.GATEWAY_AGENT_ID || undefined, (id, clientName) => {
  behaviorLogger?.setAgent(id);
  logInfo(`에이전트 인식: ${JSON.stringify(clientName)} → ${id}`);
});
// 사용자 토큰 파일 (등록 문자열로 받은 토큰). 로그 주소와 토큰은 보낼 때마다 다시 정하므로 재등록이 재시작 없이 반영된다.
const storePath = tokenFilePath();
const outboxDir = process.env.GATEWAY_OUTBOX_DIR ?? join(logDir, 'behavior-outbox');
const initialTarget = logTarget(process.env, storePath);
const behaviorLogger = process.env.GATEWAY_LOG_ENABLED === 'false' ? undefined : new BehaviorLogger(
  rawLogger.sessionId,
  userId,
  agent.id,
  new EventOutbox({
    url: initialTarget.url,
    dir: outboxDir,
    // 서버 접근 게이트로 보낼 때는 사용자 토큰을 붙인다. 토큰이 없으면 토큰 없이 보낸다 (로컬 로그 API)
    token: initialTarget.token,
    resolveTarget: () => logTarget(process.env, storePath),
    report: logInfo,
  }),
  logInfo,
);
// 요청은 중계기를 거쳐 서버의 접근 게이트로 보낸다 (docs/BUSINESS_DB_ACCESS.md).
// 게이트 주소는 GATEWAY_REMOTE_URL, 없으면 등록할 때 저장한 주소다. 등록 전이면 등록·상태 도구만 쓸 수 있다.
const child = spawn(process.execPath, [join(dirname(fileURLToPath(import.meta.url)), 'remote-bridge.js')],
  { stdio: ['pipe', 'pipe', 'pipe'], env: process.env });
const gateUrl = remoteUrl(process.env, storePath);
logInfo(gateUrl ? `접근 게이트: ${gateUrl} (권한은 서버가 판정)` : '접근 게이트 주소 없음: sentinel_enroll로 등록하면 그 주소를 씁니다');

// 중계기의 stderr는 파일에 남기고, Claude Code 쪽 MCP 로그에서도 보이도록 그대로 흘려보낸다
child.stderr.on('data', (chunk: Buffer) => {
  rawLogger.dbhubStderr(chunk);
  process.stderr.write(chunk);
});

// tools/list 요청 id를 기억해 두었다가 응답에 로컬 도구(토큰 상태·등록)를 덧붙인다
const toolsListRequests = new Set<string>();

// 로컬 도구는 게이트로 보내지 않고 여기서 답한다. DB 행동 로그에도 남기지 않는다.
// 한 번에 하나씩 처리한다: 등록이 끝난 뒤의 상태 확인이 새 토큰을 보도록.
let localToolQueue: Promise<void> = Promise.resolve();
async function answerLocalTool(call: LocalCall): Promise<void> {
  const result = await runLocalTool(call, { env: process.env, storePath, outboxDir, fetch });
  const response = { jsonrpc: '2.0', id: call.id, result: { content: [{ type: 'text', text: result.text }], isError: result.isError } };
  process.stdout.write(JSON.stringify(response) + '\n');
  // 등록되면 게이트의 DB 도구를 쓸 수 있으므로, 클라이언트가 도구 목록을 다시 받게 한다
  if (call.name === 'sentinel_enroll' && !result.isError) {
    process.stdout.write(JSON.stringify({ jsonrpc: '2.0', method: 'notifications/tools/list_changed' }) + '\n');
  }
}

// MCP stdio 전송은 메시지 1개 = JSON 1줄이므로 줄 단위로 중계한다
function forward(direction: Direction, line: string): void {
  if (direction === 'client_to_server') {
    agent.observe(line);
    rawLogger.message(direction, line);
    const call = localToolCall(line);
    if (call) {
      localToolQueue = localToolQueue.then(() => answerLocalTool(call));
      return;
    }
    const listKey = toolsListKey(line);
    if (listKey) toolsListRequests.add(listKey);
  } else {
    rawLogger.message(direction, line);
    line = withLocalTools(line, toolsListRequests);
  }
  behaviorLogger?.observe(direction, line);
  if (direction === 'server_to_client') process.stdout.write(line + '\n');
  else child.stdin.write(line + '\n');
}

// Claude의 요청은 받은 순서대로 한 줄씩 처리한다. 분석기가 준비된 뒤에 시작한다.
let clientQueue: Promise<void> = sqlParserReady.then(() => undefined);
function queueClientLine(line: string): void {
  clientQueue = clientQueue
    .then(() => forward('client_to_server', line))
    .catch((err: unknown) => logInfo(`요청 처리 오류: ${(err as Error).message}`));
}
createInterface({ input: process.stdin, crlfDelay: Infinity }).on('line', queueClientLine);
createInterface({ input: child.stdout, crlfDelay: Infinity }).on('line', (line) =>
  forward('server_to_client', line),
);

// 종료가 어떤 경로로 시작됐는지 기록한다. 아무 경로도 없이 중계기가 끝나면 dbhub_exit (기록 값은 예전 이름 그대로)
let endReason: EndReason = 'dbhub_exit';

// 클라이언트가 연결을 끊으면 중계기의 입력도 닫아 정상 종료를 유도한다
process.stdin.on('end', () => {
  endReason = 'client_closed';
  // 대기 중인 요청까지 중계기에 넘긴 뒤 입력을 닫는다
  void clientQueue
    .then(() => child.stdin.end());
});

for (const signal of ['SIGINT', 'SIGTERM'] as const) {
  process.on(signal, () => {
    endReason = 'signal';
    child.kill(signal);
  });
}

let finishing = false;
async function finish(code: number | null): Promise<void> {
  if (finishing) return;
  finishing = true;
  await behaviorLogger?.close();
  rawLogger.close(code, endReason);
  process.exit(code ?? 1);
}

child.on('error', () => {
  logInfo('중계기 실행 실패');
  endReason = 'dbhub_spawn_error';
  void finish(1);
});

// close fires after stdout is drained, so the last tool result is recorded before shutdown.
child.on('close', (code, signal) => {
  if (code !== 0) logInfo(`중계기 종료 (code=${code}, signal=${signal})`);
  void finish(code);
});