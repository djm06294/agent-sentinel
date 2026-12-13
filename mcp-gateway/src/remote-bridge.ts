#!/usr/bin/env node
// 원격 접근 게이트 중계기 (docs/BUSINESS_DB_ACCESS.md)
// Gateway <-(stdio, JSON-RPC 1줄 = 메시지 1개)-> 이 중계기 <-(HTTPS POST)-> 서버의 접근 게이트 → DBHub
//
// 환경변수
// - GATEWAY_REMOTE_URL: 접근 게이트 주소 (예: https://<서버>/gate/mcp). 없으면 등록할 때 저장한 게이트 주소를 쓴다.
// - GATEWAY_REMOTE_TOKEN: 사용자 토큰 (없으면 등록된 토큰 파일을 쓴다). Authorization: Bearer로 보낸다.
//   주소와 토큰은 보낼 때마다 정하므로, 등록으로 바뀌어도 재시작 없이 반영된다.
//
// stdout은 MCP 응답 전용이므로 중계기 자체 출력은 stderr로만 보낸다.
// 요청은 한 번에 하나씩 보낸다. 첫 응답의 Mcp-Session-Id를 이후 요청에 붙이기 위해서다.

import { createInterface } from 'node:readline';

import { AgentIdentity } from './agent-kind.js';
import { readStoredToken, remoteUrl, tokenFilePath } from './token-store.js';

const storePath = tokenFilePath();
// 에이전트 종류는 initialize의 clientInfo로 알아낸다 (GATEWAY_AGENT_ID가 있으면 그 값). 게이트가 X-Agent-Id로 읽는다.
const agent = new AgentIdentity(process.env.GATEWAY_AGENT_ID || undefined);
// 게이트에 붙지 못한 채 initialize에 답할 때 쓰는 버전 (클라이언트가 버전을 보내지 않은 경우)
const FALLBACK_PROTOCOL_VERSION = '2025-06-18';

function currentToken(): string | undefined {
  return process.env.GATEWAY_REMOTE_TOKEN || readStoredToken(storePath)?.token;
}

let sessionId: string | undefined;
let queue: Promise<void> = Promise.resolve();

function emit(message: string): void {
  process.stdout.write(message + '\n');
}

function parse(requestLine: string): { id?: unknown; method?: unknown; params?: { protocolVersion?: unknown } } | undefined {
  try {
    return JSON.parse(requestLine);
  } catch {
    return undefined;
  }
}

// 응답 메시지 하나를 JSON-RPC 오류로 바꿔 돌려준다 (요청에 id가 있을 때만; 알림에는 응답하지 않는다)
function emitError(requestLine: string, message: string): void {
  const id = parse(requestLine)?.id;
  if (id === undefined) return;
  emit(JSON.stringify({ jsonrpc: '2.0', id, error: { code: -32000, message } }));
}

// 게이트에 붙지 못할 때(등록 전, 토큰 만료·거부, 서버 연결 실패)도 MCP 연결은 살려 둔다.
// initialize와 tools/list에만 여기서 답한다. 그래야 Gateway가 덧붙이는 등록·상태 도구를 쓸 수 있다.
// 그 밖의 요청은 사유를 JSON-RPC 오류로 돌려준다.
function answerOffline(requestLine: string, reason: string): void {
  const msg = parse(requestLine);
  if (msg?.id === undefined) return;
  if (msg.method === 'initialize') {
    const requested = msg.params?.protocolVersion;
    emit(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: {
      protocolVersion: typeof requested === 'string' ? requested : FALLBACK_PROTOCOL_VERSION,
      capabilities: { tools: { listChanged: true } },
      serverInfo: { name: 'agent-sentinel-gateway', version: '0.1.0' },
      instructions: `접근 게이트에 연결하지 못했습니다 (${reason}). `
        + 'sentinel_token_status로 상태를 확인하고, 필요하면 관리자에게 받은 등록 문자열로 sentinel_enroll을 실행하세요.',
    } }));
  } else if (msg.method === 'tools/list') {
    emit(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: { tools: [] } }));
  } else {
    emitError(requestLine, reason);
  }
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
  const url = remoteUrl(process.env, storePath);
  if (!url) {
    process.stderr.write('[remote-bridge] 게이트 주소 없음: 등록 전이거나 GATEWAY_REMOTE_URL이 없습니다\n');
    answerOffline(line, 'not enrolled: 등록 문자열로 sentinel_enroll을 먼저 실행하세요');
    return;
  }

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
    response = await fetch(url, { method: 'POST', headers, body: line });
  } catch (err) {
    process.stderr.write(`[remote-bridge] 접근 게이트 연결 실패: ${(err as Error).message}\n`);
    answerOffline(line, 'access gate unreachable');
    return;
  }

  const assignedSession = response.headers.get('mcp-session-id');
  if (assignedSession) sessionId = assignedSession;

  const text = await response.text();
  if (!response.ok) {
    // 게이트가 거부하면(401·403) 사유를 전달한다. 그 밖의 오류도 JSON-RPC 오류로 돌려준다
    process.stderr.write(`[remote-bridge] 게이트 응답 ${response.status}\n`);
    const reason = `access gate ${response.status}: ${text.slice(0, 200)}`;
    if (response.status === 401 || response.status === 403) answerOffline(line, reason);
    else emitError(line, reason);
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
