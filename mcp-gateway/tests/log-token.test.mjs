import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { mkdtempSync, readdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { EventOutbox } from '../dist/behavior-logger.js';

const event = (id) => ({
  timestamp: new Date().toISOString(), user_id: 'local-user', agent_id: 'claude_code', session_id: 's1',
  request_id: id, sequence_no: 0, tool_name: 'execute_sql', action: 'read', resource: 'mcp:dbhub',
  status: 'success', duration_ms: 3, error_code: null, metadata: { transport: 'stdio', resource_type: 'service' },
});

test('토큰이 있으면 Authorization: Bearer 헤더로 보낸다', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'gw-token-'));
  const headers = [];
  const server = createServer((req, res) => {
    headers.push(req.headers.authorization);
    req.resume();
    req.on('end', () => {
      res.writeHead(201, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ data: { log_id: 'x' } }));
    });
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  try {
    const id = '00000000-0000-4000-8000-0000000000aa';
    writeFileSync(join(dir, `${id}.pending.json`), JSON.stringify(event(id)));
    const outbox = new EventOutbox({
      url: `http://127.0.0.1:${server.address().port}/api/v1/logs`, dir, retryMs: 60000, timeoutMs: 500,
      token: 'sat_test_token',
    });
    await outbox.flush();
    assert.deepEqual(headers, ['Bearer sat_test_token']);
    assert.equal(readdirSync(dir).filter((f) => f.endsWith('.pending.json')).length, 0);
  } finally {
    server.close();
  }
});

test('토큰이 없으면 Authorization 헤더를 보내지 않는다 (로컬 로그 API)', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'gw-notoken-'));
  const headers = [];
  const server = createServer((req, res) => {
    headers.push(req.headers.authorization ?? null);
    req.resume();
    req.on('end', () => {
      res.writeHead(201, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ data: { log_id: 'x' } }));
    });
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  try {
    const id = '00000000-0000-4000-8000-0000000000bb';
    writeFileSync(join(dir, `${id}.pending.json`), JSON.stringify(event(id)));
    const outbox = new EventOutbox({ url: `http://127.0.0.1:${server.address().port}/api/v1/logs`, dir, retryMs: 60000, timeoutMs: 500 });
    await outbox.flush();
    assert.deepEqual(headers, [null]);
  } finally {
    server.close();
  }
});

test('토큰은 https 또는 loopback 주소에서만 보낸다', () => {
  const dir = mkdtempSync(join(tmpdir(), 'gw-transport-'));
  const make = (url, token = 'sat_x') => new EventOutbox({ url, dir, retryMs: 60000 + 0, token });
  // 원격 http는 거부 (토큰이 평문으로 나간다)
  assert.throws(() => make('http://203.0.113.10/gate/logs'), /https/);
  // https는 허용
  const ok = make('https://3-35-12-34.sslip.io/gate/logs');
  clearInterval(ok.timer);
  // loopback 개발 주소는 허용
  const local = make('http://127.0.0.1:8000/api/v1/logs');
  clearInterval(local.timer);
  // 토큰이 없으면 http 원격도 기존처럼 허용 (기존 동작 유지)
  const plain = new EventOutbox({ url: 'http://203.0.113.10/api/v1/logs', dir, retryMs: 60000 });
  clearInterval(plain.timer);
});
