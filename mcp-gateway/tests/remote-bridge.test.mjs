import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { writeStoredToken } from '../dist/token-store.js';

const BRIDGE = join(dirname(fileURLToPath(import.meta.url)), '../dist/remote-bridge.js');
const TOKEN = 'sat_test_token';

// 가짜 접근 게이트: 토큰을 검사하고, 메서드에 따라 다른 응답을 준다
function startGate(received) {
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      received.push({ auth: req.headers.authorization, session: req.headers['mcp-session-id'], agent: req.headers['x-agent-id'], body });
      if (req.headers.authorization !== `Bearer ${TOKEN}`) {
        res.writeHead(401, { 'content-type': 'application/json' });
        return res.end('{"error":"unauthorized"}');
      }
      const msg = JSON.parse(body);
      if (msg.method === 'forbidden') {
        res.writeHead(403, { 'content-type': 'application/json' });
        return res.end('{"error":"forbidden","reason":"NO_MATCHING_POLICY"}');
      }
      if (msg.method === 'initialize') {
        res.writeHead(200, { 'content-type': 'application/json', 'mcp-session-id': 'sess-1' });
        return res.end(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: { ok: true } }, null, 2));
      }
      if (msg.method === 'tools/call') {
        res.writeHead(200, { 'content-type': 'text/event-stream' });
        return res.end(`event: message\ndata: ${JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: { rows: 1 } })}\n\n`);
      }
      // 알림: 본문 없이 202
      res.writeHead(202);
      res.end();
    });
  });
  server.listen(0, '127.0.0.1');
  return server;
}

// 이 PC에 등록된 실제 토큰 파일을 읽지 않도록, 따로 정하지 않으면 없는 파일을 가리킨다
async function runBridge(url, token, lines, extraEnv = {}) {
  const env = { ...process.env, GATEWAY_TOKEN_FILE: join(mkdtempSync(join(tmpdir(), 'gw-bridge-')), 'none.json'), ...extraEnv };
  delete env.GATEWAY_REMOTE_URL;
  delete env.GATEWAY_REMOTE_TOKEN;
  if (url) env.GATEWAY_REMOTE_URL = url;
  if (token) env.GATEWAY_REMOTE_TOKEN = token;
  const child = spawn(process.execPath, [BRIDGE], { env, stdio: ['pipe', 'pipe', 'pipe'] });
  let out = '';
  child.stdout.on('data', (c) => (out += c));
  for (const line of lines) child.stdin.write(line + '\n');
  child.stdin.end();
  const [code] = await once(child, 'close');
  return { code, lines: out.split('\n').filter(Boolean).map((l) => JSON.parse(l)) };
}

test('중계기가 토큰·세션을 붙이고 JSON·SSE 응답을 한 줄씩 돌려준다', async () => {
  const received = [];
  const server = startGate(received);
  await once(server, 'listening');
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  try {
    const { code, lines } = await runBridge(url, TOKEN, [
      JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: {} }),
      JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }),
      JSON.stringify({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'execute_sql' } }),
    ]);
    assert.equal(code, 0);
    assert.deepEqual(lines.map((l) => l.id), [1, 2]);
    assert.deepEqual(lines[0].result, { ok: true });
    assert.deepEqual(lines[1].result, { rows: 1 });

    // 모든 요청에 토큰이 붙고, 첫 응답의 세션 ID가 이후 요청에 붙는다
    assert.ok(received.every((r) => r.auth === `Bearer ${TOKEN}`));
    assert.equal(received[0].session, undefined);
    assert.equal(received[1].session, 'sess-1');
    assert.equal(received[2].session, 'sess-1');
  } finally {
    server.close();
  }
});

test('게이트가 거부하면 요청 id로 JSON-RPC 오류를 돌려준다', async () => {
  const received = [];
  const server = startGate(received);
  await once(server, 'listening');
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  try {
    const { lines } = await runBridge(url, TOKEN, [
      JSON.stringify({ jsonrpc: '2.0', id: 7, method: 'forbidden' }),
    ]);
    assert.equal(lines.length, 1);
    assert.equal(lines[0].id, 7);
    assert.match(lines[0].error.message, /access gate 403/);
  } finally {
    server.close();
  }
});

test('토큰이 틀려도 연결은 유지하고, DB 호출에는 401 사유를 돌려준다 (토큰 원문은 응답에 없다)', async () => {
  const received = [];
  const server = startGate(received);
  await once(server, 'listening');
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  try {
    const { lines } = await runBridge(url, 'sat_wrong', [
      JSON.stringify({ jsonrpc: '2.0', id: 3, method: 'initialize', params: { protocolVersion: '2025-11-25' } }),
      JSON.stringify({ jsonrpc: '2.0', id: 4, method: 'tools/list' }),
      JSON.stringify({ jsonrpc: '2.0', id: 5, method: 'tools/call', params: { name: 'execute_sql', arguments: { sql: 'SELECT 1' } } }),
    ]);
    assert.deepEqual(lines.map((l) => l.id), [3, 4, 5]);
    // 등록 도구를 쓸 수 있도록 initialize·tools/list에는 중계기가 답한다
    assert.equal(lines[0].result.protocolVersion, '2025-11-25');
    assert.match(lines[0].result.instructions, /access gate 401/);
    assert.deepEqual(lines[1].result, { tools: [] });
    assert.match(lines[2].error.message, /access gate 401/);
    assert.ok(!JSON.stringify(lines).includes('sat_wrong'));
  } finally {
    server.close();
  }
});

test('게이트 주소도 등록 정보도 없으면 등록 전 상태로 답한다', async () => {
  const { code, lines } = await runBridge(undefined, undefined, [
    JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: {} }),
    JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }),
    JSON.stringify({ jsonrpc: '2.0', id: 2, method: 'tools/list' }),
    JSON.stringify({ jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'execute_sql', arguments: { sql: 'SELECT 1' } } }),
  ]);
  assert.equal(code, 0);
  assert.deepEqual(lines.map((l) => l.id), [1, 2, 3]);
  assert.equal(lines[0].result.protocolVersion, '2025-06-18');
  assert.deepEqual(lines[0].result.capabilities, { tools: { listChanged: true } });
  assert.deepEqual(lines[1].result, { tools: [] });
  assert.match(lines[2].error.message, /not enrolled/);
});

test('GATEWAY_REMOTE_URL이 없으면 등록할 때 저장한 게이트 주소와 토큰을 쓴다', async () => {
  const received = [];
  const server = startGate(received);
  await once(server, 'listening');
  const tokenFile = join(mkdtempSync(join(tmpdir(), 'gw-bridge-')), 'token.json');
  writeStoredToken({ gate: `http://127.0.0.1:${server.address().port}`, token: TOKEN, user_id: 'u1',
    expires_at: '2099-01-01T00:00:00Z' }, tokenFile);
  try {
    const { lines } = await runBridge(undefined, undefined, [
      JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: {} }),
    ], { GATEWAY_TOKEN_FILE: tokenFile });
    assert.deepEqual(lines[0].result, { ok: true });
    assert.equal(received[0].auth, `Bearer ${TOKEN}`);
  } finally {
    server.close();
  }
});

test('게이트에 닿지 않으면 연결은 유지하고 DB 호출에는 사유를 돌려준다', async () => {
  const server = createServer();
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  server.close();
  await once(server, 'close');
  const { lines } = await runBridge(url, TOKEN, [
    JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: {} }),
    JSON.stringify({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'execute_sql' } }),
  ]);
  assert.match(lines[0].result.instructions, /unreachable/);
  assert.match(lines[1].error.message, /access gate unreachable/);
});

const initialize = (clientName) => JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize',
  params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: clientName, version: '1' } } });

test('모든 요청에 에이전트 종류(x-agent-id)를 붙인다 (initialize의 clientInfo로 정한다)', async () => {
  const received = [];
  const server = startGate(received);
  await once(server, 'listening');
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  try {
    await runBridge(url, TOKEN, [initialize('claude-code'),
      JSON.stringify({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'execute_sql', arguments: { sql: 'SELECT 1' } } })]);
    assert.deepEqual(received.map((r) => r.agent), ['claude_code', 'claude_code']);
  } finally {
    server.close();
  }
});

test('모르는 클라이언트는 unknown_agent로 보낸다', async () => {
  const received = [];
  const server = startGate(received);
  await once(server, 'listening');
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  try {
    await runBridge(url, TOKEN, [initialize('some-unknown-client')]);
    assert.deepEqual(received.map((r) => r.agent), ['unknown_agent']);
  } finally {
    server.close();
  }
});
