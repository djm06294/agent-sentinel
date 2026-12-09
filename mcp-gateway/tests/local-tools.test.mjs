import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { once } from 'node:events';
import { localToolCall, runLocalTool, toolsListKey, withLocalTools, LOCAL_TOOLS } from '../dist/local-tools.js';
import { writeStoredToken } from '../dist/token-store.js';

const TOKEN = 'sat_secret_value_for_test';
const enrollment = (gate, code = 'enr_test_code') =>
  'ENR-' + Buffer.from(JSON.stringify({ v: 1, g: gate, c: code })).toString('base64url');

// 가짜 접근 게이트: /enroll(등록), /token(상태)을 흉내 낸다
function startGate(handlers) {
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      const handler = handlers[`${req.method} ${req.url}`];
      if (!handler) { res.writeHead(404); return res.end(); }
      const auth = req.headers.authorization;
      const { status, json } = handler({ auth, body: body ? JSON.parse(body) : undefined });
      res.writeHead(status, { 'content-type': 'application/json' });
      res.end(JSON.stringify(json));
    });
  });
  server.listen(0, '127.0.0.1');
  return server;
}

function deps(overrides = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'gw-local-'));
  return {
    env: {}, storePath: join(dir, 'token.json'), outboxDir: join(dir, 'outbox'), fetch,
    ...overrides,
  };
}

test('로컬 도구 호출만 알아보고, DBHub 호출과 알림은 그대로 둔다', () => {
  const call = (name) => JSON.stringify({ jsonrpc: '2.0', id: 7, method: 'tools/call', params: { name, arguments: {} } });
  assert.equal(localToolCall(call('sentinel_token_status'))?.name, 'sentinel_token_status');
  assert.equal(localToolCall(call('execute_sql')), undefined);
  assert.equal(localToolCall(JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' })), undefined);
});

test('tools/list 응답에는 요청한 쪽에만 로컬 도구를 덧붙인다', () => {
  const pending = new Set();
  const request = JSON.stringify({ jsonrpc: '2.0', id: 3, method: 'tools/list' });
  const key = toolsListKey(request);
  pending.add(key);

  const response = JSON.stringify({ jsonrpc: '2.0', id: 3, result: { tools: [{ name: 'execute_sql' }] } });
  const merged = JSON.parse(withLocalTools(response, pending));
  assert.deepEqual(merged.result.tools.map((t) => t.name), ['execute_sql', ...LOCAL_TOOLS.map((t) => t.name)]);
  assert.equal(pending.size, 0);

  // 다른 응답은 그대로 둔다
  const other = JSON.stringify({ jsonrpc: '2.0', id: 9, result: { tools: [] } });
  assert.equal(withLocalTools(other, pending), other);
});

test('상태 도구: 토큰이 없으면 등록 안내를 하고, 있으면 게이트에 묻는다 (토큰 값은 응답에 없다)', async () => {
  const d = deps();
  let r = await runLocalTool({ id: 1, name: 'sentinel_token_status', args: {} }, d);
  assert.match(r.text, /토큰이 없습니다/);

  const server = startGate({
    'GET /token': ({ auth }) => (auth === `Bearer ${TOKEN}`
      ? { status: 200, json: { user_id: 'test_A', status: 'active', expires_at: '2027-03-09T00:00:00+00:00', days_left: 90 } }
      : { status: 401, json: { reason: 'TOKEN_INVALID' } }),
  });
  await once(server, 'listening');
  writeStoredToken({ gate: `http://127.0.0.1:${server.address().port}`, token: TOKEN, user_id: 'test_A', expires_at: 'x' }, d.storePath);
  try {
    r = await runLocalTool({ id: 1, name: 'sentinel_token_status', args: {} }, d);
    assert.match(r.text, /사용자 test_A: 사용 가능/);
    assert.match(r.text, /약 90일/);
    assert.equal(r.text.includes(TOKEN), false);
  } finally {
    server.close();
  }
});

test('상태 도구: 만료된 토큰은 만료라고 말하고 만료 시각을 함께 준다', async () => {
  const d = deps();
  const server = startGate({
    'GET /token': () => ({ status: 401, json: { reason: 'TOKEN_EXPIRED', expires_at: '2026-12-01T00:00:00+00:00' } }),
  });
  await once(server, 'listening');
  writeStoredToken({ gate: `http://127.0.0.1:${server.address().port}`, token: TOKEN, user_id: 'test_A', expires_at: 'x' }, d.storePath);
  try {
    const r = await runLocalTool({ id: 1, name: 'sentinel_token_status', args: {} }, d);
    assert.match(r.text, /토큰이 만료되었습니다/);
    assert.match(r.text, /2026-12-01/);
  } finally {
    server.close();
  }
});

test('상태 도구: 서버에 닿지 않으면 저장된 만료 시각을 보여 준다, 대기 로그 수도 알려 준다', async () => {
  const d = deps();
  mkdirSync(d.outboxDir, { recursive: true });
  writeFileSync(join(d.outboxDir, 'a.pending.json'), '{}');
  writeFileSync(join(d.outboxDir, 'b.pending.json'), '{}');
  writeStoredToken({ gate: 'http://127.0.0.1:9', token: TOKEN, user_id: 'test_A', expires_at: '2027-03-09T00:00:00Z' }, d.storePath);
  const r = await runLocalTool({ id: 1, name: 'sentinel_token_status', args: {} }, d);
  assert.match(r.text, /연결하지 못해/);
  assert.match(r.text, /2027-03-09T00:00:00Z/);
  assert.match(r.text, /대기 중인 행동 로그: 2건/);
});

test('등록 도구: 등록 문자열로 토큰을 받아 파일에 저장하고 응답에는 토큰을 넣지 않는다', async () => {
  const d = deps();
  const seen = [];
  const server = startGate({
    'POST /enroll': ({ body }) => {
      seen.push(body);
      return { status: 201, json: { token: TOKEN, user_id: 'test_A', expires_at: '2027-03-09T00:00:00+00:00' } };
    },
  });
  await once(server, 'listening');
  const gate = `http://127.0.0.1:${server.address().port}`;
  try {
    const r = await runLocalTool({ id: 1, name: 'sentinel_enroll', args: { enrollment: enrollment(gate) } }, d);
    assert.equal(r.isError, false);
    assert.match(r.text, /등록 완료. 사용자 test_A/);
    assert.equal(r.text.includes(TOKEN), false);
    assert.deepEqual(seen, [{ code: 'enr_test_code' }]);
    const saved = JSON.parse(readFileSync(d.storePath, 'utf8'));
    assert.equal(saved.token, TOKEN);
    assert.equal(saved.gate, gate);
  } finally {
    server.close();
  }
});

test('등록 도구: 이미 쓴 코드나 틀린 코드는 이유를 알려 주고 파일을 바꾸지 않는다', async () => {
  const d = deps();
  const server = startGate({
    'POST /enroll': () => ({ status: 401, json: { error: 'unauthorized', reason: 'ENROLL_CODE_INVALID' } }),
  });
  await once(server, 'listening');
  const gate = `http://127.0.0.1:${server.address().port}`;
  try {
    const r = await runLocalTool({ id: 1, name: 'sentinel_enroll', args: { enrollment: enrollment(gate) } }, d);
    assert.equal(r.isError, true);
    assert.match(r.text, /이미 쓰였습니다/);
    assert.throws(() => readFileSync(d.storePath, 'utf8'), /ENOENT/);
  } finally {
    server.close();
  }
});

test('등록 도구: 등록 문자열 형식이 틀리면 게이트에 보내지 않는다', async () => {
  const d = deps();
  const r = await runLocalTool({ id: 1, name: 'sentinel_enroll', args: { enrollment: 'sat_wrong' } }, d);
  assert.equal(r.isError, true);
  assert.match(r.text, /처리하지 못했습니다/);
});
