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

// 시작 직후 보낸 첫 SQL 호출이 'unknown'이 아니라 실제 종류(read)로 기록되어야 한다.
// SQL 분석기는 시작할 때 비동기로 불러오므로, 준비되기 전에 분석하면 첫 호출이 unknown이 된다.
test('시작 직후 보낸 첫 SQL 호출도 종류(read)로 기록한다', async () => {
  const received = [];
  // /mcp는 가짜 접근 게이트, 그 밖은 로그 API
  const log = createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => (body += chunk));
    req.on('end', () => {
      if (req.url === '/mcp') {
        const msg = JSON.parse(body);
        if (msg.id === undefined) { res.writeHead(202); return res.end(); }
        const result = msg.method === 'initialize'
          ? { protocolVersion: '2025-06-18', capabilities: { tools: {} }, serverInfo: { name: 'fake-gate', version: '1' } }
          : { content: [{ type: 'text', text: '{"success":true}' }] };
        res.writeHead(200, { 'content-type': 'application/json' });
        return res.end(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result }));
      }
      received.push(JSON.parse(body));
      res.writeHead(201, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ data: { log_id: '00000000-0000-4000-8000-000000000001' } }));
    });
  });
  log.listen(0, '127.0.0.1');
  await once(log, 'listening');

  const dir = mkdtempSync(join(tmpdir(), 'gw-first-call-'));
  const env = { ...process.env };
  for (const key of ['GATEWAY_LOG_TOKEN', 'GATEWAY_REMOTE_TOKEN', 'GATEWAY_REMOTE_URL', 'GATEWAY_POLICY_API_URL']) {
    delete env[key];
  }
  Object.assign(env, {
    GATEWAY_LOG_DIR: dir,
    GATEWAY_LOG_API_URL: `http://127.0.0.1:${log.address().port}/api/v1/logs`,
    GATEWAY_REMOTE_URL: `http://127.0.0.1:${log.address().port}/mcp`,
    GATEWAY_TOKEN_FILE: join(dir, 'no-token.json'),
    GATEWAY_USER_ID: 'tester',
  });
  const child = spawn(process.execPath, [ENTRY], { env, stdio: ['pipe', 'pipe', 'pipe'] });
  let stdout = '';
  child.stdout.on('data', (chunk) => (stdout += chunk));
  child.stderr.resume();

  // 분석기가 준비되기 전에 바로 보낸다 (기다리지 않는다)
  child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: {
    protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'claude-code', version: '2.1.0' } } }) + '\n');
  child.stdin.write(JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }) + '\n');
  child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: {
    name: 'execute_sql', arguments: { sql: 'SELECT 1 AS ok' } } }) + '\n');
  child.stdin.end();

  try {
    const timeout = new Promise((_, reject) => setTimeout(() => reject(new Error('gateway did not exit')), 60000).unref());
    await Promise.race([once(child, 'close'), timeout]);
    const answered = stdout.split('\n').filter(Boolean).map((line) => JSON.parse(line)).some((m) => m.id === 2);
    assert.equal(answered, true, 'DB 호출에 응답이 와야 한다');
    const events = received.filter((e) => e.tool_name === 'execute_sql');
    assert.equal(events.length, 1);
    assert.equal(events[0].action, 'read');
  } finally {
    log.close();
  }
});
