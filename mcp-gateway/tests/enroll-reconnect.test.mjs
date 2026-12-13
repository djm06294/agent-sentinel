import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { once } from 'node:events';

const ENTRY = join(dirname(fileURLToPath(import.meta.url)), '../dist/index.js');
const TOKEN = 'sat_enrolled_token';

// 가짜 접근 게이트: /gate/enroll은 토큰을 주고, /gate/mcp는 그 토큰이 있을 때만 DB 도구를 보여 준다
function startGate() {
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      if (req.url === '/gate/enroll') {
        res.writeHead(201, { 'content-type': 'application/json' });
        return res.end(JSON.stringify({ token: TOKEN, user_id: 'u1', expires_at: '2099-01-01T00:00:00Z' }));
      }
      if (req.headers.authorization !== `Bearer ${TOKEN}`) {
        res.writeHead(401, { 'content-type': 'application/json' });
        return res.end('{"error":"unauthorized","reason":"TOKEN_MISSING"}');
      }
      const msg = JSON.parse(body);
      if (msg.id === undefined) { res.writeHead(202); return res.end(); }
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: { tools: [{ name: 'execute_sql', inputSchema: { type: 'object' } }] } }));
    });
  });
  server.listen(0, '127.0.0.1');
  return server;
}

test('등록 전에도 연결되고, 등록하면 도구 목록을 다시 받게 알린 뒤 게이트의 DB 도구가 보인다', async () => {
  const server = startGate();
  await once(server, 'listening');
  const gate = `http://127.0.0.1:${server.address().port}/gate`;
  const dir = mkdtempSync(join(tmpdir(), 'gw-enroll-'));
  const env = { ...process.env };
  for (const key of ['GATEWAY_REMOTE_URL', 'GATEWAY_REMOTE_TOKEN', 'GATEWAY_LOG_API_URL', 'GATEWAY_LOG_TOKEN']) delete env[key];
  Object.assign(env, { GATEWAY_LOG_DIR: dir, GATEWAY_LOG_ENABLED: 'false', GATEWAY_TOKEN_FILE: join(dir, 'token.json') });

  const child = spawn(process.execPath, [ENTRY], { env, stdio: ['pipe', 'pipe', 'pipe'] });
  child.stderr.resume();
  const messages = [];
  let buffer = '';
  child.stdout.on('data', (chunk) => {
    buffer += chunk;
    const lines = buffer.split('\n');
    buffer = lines.pop();
    for (const line of lines) if (line.trim()) messages.push(JSON.parse(line));
  });
  const send = (msg) => child.stdin.write(JSON.stringify(msg) + '\n');
  async function waitFor(predicate) {
    const deadline = Date.now() + 30000;
    while (Date.now() < deadline) {
      const found = messages.find(predicate);
      if (found) return found;
      await new Promise((r) => setTimeout(r, 20));
    }
    throw new Error('응답이 오지 않았다');
  }
  const toolNames = (msg) => msg.result.tools.map((t) => t.name).sort();

  try {
    send({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {},
      clientInfo: { name: 'claude-code', version: '2' } } });
    const init = await waitFor((m) => m.id === 1);
    assert.equal(init.result.capabilities.tools.listChanged, true);

    send({ jsonrpc: '2.0', id: 2, method: 'tools/list' });
    assert.deepEqual(toolNames(await waitFor((m) => m.id === 2)), ['sentinel_enroll', 'sentinel_token_status']);

    const enrollment = 'ENR-' + Buffer.from(JSON.stringify({ v: 1, g: gate, c: 'enr_code' })).toString('base64url');
    send({ jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'sentinel_enroll', arguments: { enrollment } } });
    const enrolled = await waitFor((m) => m.id === 3);
    assert.equal(enrolled.result.isError, false);
    await waitFor((m) => m.method === 'notifications/tools/list_changed');

    send({ jsonrpc: '2.0', id: 4, method: 'tools/list' });
    assert.deepEqual(toolNames(await waitFor((m) => m.id === 4)), ['execute_sql', 'sentinel_enroll', 'sentinel_token_status']);
    assert.ok(!JSON.stringify(messages).includes(TOKEN), '토큰 원문은 응답에 없다');
  } finally {
    child.stdin.end();
    await once(child, 'close');
    server.close();
  }
});
