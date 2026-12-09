#!/usr/bin/env node
// 원격 접근 게이트 중계기 (docs/BUSINESS_DB_ACCESS.md)
// Gateway <-(stdio, JSON-RPC 1줄 = 메시지 1개)-> 이 중계기 <-(HTTPS POST)-> 서버의 접근 게이트 → DBHub
//
// 환경변수
// - GATEWAY_REMOTE_URL: 접근 게이트 주소 (예: https://<서버>/gate/mcp)
// - GATEWAY_REMOTE_TOKEN: 사용자 토큰 (없으면 등록된 토큰 파일을 쓴다). Authorization: Bearer로 보낸다.
//   토큰은 보낼 때마다 정하므로, 등록으로 바뀌어도 재시작 없이 반영된다.
//
// stdout은 MCP 응답 전용이므로 중계기 자체 출력은 stderr로만 보낸다.
// 요청은 한 번에 하나씩 보낸다. 첫 응답의 Mcp-Session-Id를 이후 요청에 붙이기 위해서다.

import { createInterface } from 'node:readline';

import { AgentIdentity } from './agent-kind.js';
import { readStoredToken, tokenFilePath } from './token-store.js';

const url = process.env.GATEWAY_REMOTE_URL;
const storePath = tokenFilePath();
// 에이전트 종류는 initialize의 clientInfo로 알아낸다 (GATEWAY_AGENT_ID가 있으면 그 값). 게이트가 X-Agent-Id로 읽는다.
const agent = new AgentIdentity(process.env.GATEWAY_AGENT_ID || undefined);
if (!url) {
  process.stderr.write('[remote-bridge] GATEWAY_REMOTE_URL이 필요합니다\n');
  process.exit(1);
}

function currentToken(): string | undefined {
  return process.env.GATEWAY_REMOTE_TOKEN || readStoredToken(storePath)?.token;
}

let sessionId: string | undefined;
let queue: Promise<void> = Promise.resolve();

function emit(message: string): void {
  process.stdout.write(message + '\n');
}

// 응답 메시지 하나를 JSON-RPC 오류로 바꿔 돌려준다 (요청에 id가 있을 때만; 알림에는 응답하지 않는다)
function emitError(requestLine: string, message: string): void {
  let id: unknown;
  try {
    id = (JSON.parse(requestLine) as { id?: unknown }).id;
  } catch {
    return;
  }
  if (id === undefined) return;
  emit(JSON.stringify({ jsonrpc: '2.0', id, error: { code: -32000, message } }));
}

// text/event-stream 응답에서 data: 줄만 모은다 (이벤트 하나 = 메시지 하나)
function sseMessages(text: string): string[] {
  const messages: string[] = [];
  for (const event of text.split(/\r?\n\r?\n/)) {
    const data = event
      .split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).replace(/^ /, ''))
      .join('\n');
    if (data.trim()) messages.push(data.trim());
  }
  return messages;
}

async function send(line: string): Promise<void> {
  const headers: Record<string, string> = {
    'content-type': 'application/json',
    accept: 'application/json, text/event-stream',
  };
  const token = currentToken();
  if (token) headers.authorization = `Bearer ${token}`;
  headers['x-agent-id'] = agent.id;
  if (sessionId) headers['mcp-session-id'] = sessionId;

  let response: Response;
  try {
    response = await fetch(url!, { method: 'POST', headers, body: line });
  } catch (err) {
    process.stderr.write(`[remote-bridge] 접근 게이트 연결 실패: ${(err as Error).message}\n`);
    emitError(line, 'access gate unreachable');
    return;
  }

  const assignedSession = response.headers.get('mcp-session-id');
  if (assignedSession) sessionId = assignedSession;

  const text = await response.text();
  if (!response.ok) {
    // 게이트가 거부하면(401·403) 사유를 JSON-RPC 오류로 전달한다
    process.stderr.write(`[remote-bridge] 게이트 응답 ${response.status}\n`);
    emitError(line, `access gate ${response.status}: ${text.slice(0, 200)}`);
    return;
  }

  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('text/event-stream')) {
    for (const message of sseMessages(text)) emit(message);
  } else if (text.trim()) {
    try {
      emit(JSON.stringify(JSON.parse(text)));
    } catch {
      emitError(line, 'access gate returned a non-JSON response');
    }
  }
}

createInterface({ input: process.stdin, crlfDelay: Infinity }).on('line', (line) => {
  if (!line.trim()) return;
  // 이 줄(initialize 포함)을 보내기 전에 에이전트 종류를 정한다
  agent.observe(line);
  queue = queue.then(() => send(line));
});

// 입력이 끝나면 밀린 요청을 모두 보낸 뒤 자연스럽게 끝낸다.
// process.exit()를 부르면 Windows에서 종료 때 크래시(exit 3221226505)가 나므로 종료 코드만 정한다.
process.stdin.on('end', () => {
  void queue.then(() => {
    process.exitCode = 0;
  });
});
