import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { mkdtempSync, readdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { once } from 'node:events';
import { randomUUID } from 'node:crypto';
import { EventOutbox } from '../dist/behavior-logger.js';

// 토큰이 없거나 틀리면(401) 이벤트를 버리지 않고 대기시킨다. 토큰이 생기면 재시작 없이 바로 보낸다.
function startLogApi(status, seen) {
  const server = createServer((req, res) => {
    seen.push(req.headers.authorization ?? null);
    req.resume();
    req.on('end', () => {
      res.writeHead(status, { 'content-type': 'application/json' });
      res.end(JSON.stringify(status === 201 ? { data: { log_id: randomUUID() } } : { reason: 'TOKEN_MISSING' }));
    });
  });
  server.listen(0, '127.0.0.1');
  return server;
}

const event = () => ({
  request_id: randomUUID(), session_id: 's', sequence_no: 0, timestamp: new Date().toISOString(),
  user_id: 'test_A', agent_id: 'claude_code', tool_name: 'execute_sql', action: 'read', resource: 'mcp:dbhub',
  status: 'success', duration_ms: 1, error_code: null, metadata: { transport: 'stdio', resource_type: 'service' },
});

test('401이면 대기 파일을 남기고, 잠시 동안 다시 보내지 않는다', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'gw-auth-'));
  const seen = [];
  const server = startLogApi(401, seen);
  await once(server, 'listening');
  const reports = [];
  const outbox = new EventOutbox({
    url: `http://127.0.0.1:${server.address().port}/gate/logs`, dir, retryMs: 60000, timeoutMs: 500,
    authRetryMs: 60000, report: (m) => reports.push(m),
  });
  try {
    await outbox.flush(); // 생성자가 시작한 첫 전송이 끝날 때까지 기다린다
    writeFileSync(join(dir, 'e1.pending.json'), JSON.stringify(event()));
    await outbox.flush();
    await outbox.flush(); // 막혀 있으므로 서버에 다시 묻지 않는다
    assert.equal(seen.length, 1);
    const files = readdirSync(dir);
    assert.ok(files.includes('e1.pending.json'));
    assert.ok(!files.includes('e1.rejected.json'));
    assert.ok(reports.some((m) => m.includes('log_auth_failed=401 reason=TOKEN_MISSING')));
  } finally {
    await outbox.close();
    server.close();
  }
});

test('대상이 바뀌면(등록으로 토큰이 생기면) 막힌 시간을 풀고 대기 파일을 보낸다', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'gw-resolve-'));
  const seen = [];
  let token;
  const server = createServer((req, res) => {
    seen.push(req.headers.authorization ?? null);
    req.resume();
    req.on('end', () => {
      const ok = req.headers.authorization === 'Bearer sat_now_enrolled';
      res.writeHead(ok ? 201 : 401, { 'content-type': 'application/json' });
      res.end(JSON.stringify(ok ? { data: { log_id: randomUUID() } } : { reason: 'TOKEN_MISSING' }));
    });
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const url = `http://127.0.0.1:${server.address().port}/gate/logs`;
  const outbox = new EventOutbox({
    url, dir, retryMs: 60000, timeoutMs: 500, authRetryMs: 3600000,
    resolveTarget: () => ({ url, token }),
  });
  try {
    await outbox.flush();
    writeFileSync(join(dir, 'e2.pending.json'), JSON.stringify(event()));
    await outbox.flush(); // 토큰 없이 한 번 거절
    token = 'sat_now_enrolled';
    await outbox.flush(); // 토큰이 바뀌었으므로 바로 다시 보낸다
    assert.deepEqual(seen, [null, 'Bearer sat_now_enrolled']);
    assert.ok(!readdirSync(dir).includes('e2.pending.json'));
  } finally {
    await outbox.close();
    server.close();
  }
});

test('대상 주소가 원격 http면 토큰을 보내지 않고 대기 파일을 둔다', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'gw-bad-target-'));
  const reports = [];
  const outbox = new EventOutbox({
    url: 'https://127.0.0.1:9/gate/logs', dir, retryMs: 60000, timeoutMs: 200,
    resolveTarget: () => ({ url: 'http://203.0.113.10/gate/logs', token: 'sat_x' }),
    report: (m) => reports.push(m),
  });
  try {
    await outbox.flush();
    writeFileSync(join(dir, 'e3.pending.json'), JSON.stringify(event()));
    await outbox.flush();
    assert.ok(reports.some((m) => m.startsWith('log_target_invalid')));
    assert.ok(readdirSync(dir).includes('e3.pending.json'));
  } finally {
    await outbox.close();
  }
});
