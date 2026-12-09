import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { gateBase, logTarget, parseEnrollment, readStoredToken, writeStoredToken } from '../dist/token-store.js';

const enrollment = (payload) => 'ENR-' + Buffer.from(JSON.stringify(payload)).toString('base64url');

test('등록 문자열을 읽어 게이트 주소와 등록 코드를 꺼낸다', () => {
  const parsed = parseEnrollment(enrollment({ v: 1, g: 'https://52-78-23-66.sslip.io/gate/', c: 'enr_abc123' }));
  assert.deepEqual(parsed, { gate: 'https://52-78-23-66.sslip.io/gate', code: 'enr_abc123' });
});

test('형식이 틀린 등록 문자열은 거부한다', () => {
  assert.throws(() => parseEnrollment('sat_not_enrollment'), /ENR-/);
  assert.throws(() => parseEnrollment('ENR-!!!'), /읽을 수 없습니다|형식/);
  assert.throws(() => parseEnrollment(enrollment({ v: 2, g: 'https://x.example/gate', c: 'enr_a' })), /형식/);
  assert.throws(() => parseEnrollment(enrollment({ v: 1, g: 'https://x.example/gate', c: 'sat_a' })), /형식/);
});

test('원격 주소는 https만 허용한다 (같은 PC 주소는 예외)', () => {
  assert.throws(() => parseEnrollment(enrollment({ v: 1, g: 'http://203.0.113.10/gate', c: 'enr_a' })), /https/);
  assert.equal(parseEnrollment(enrollment({ v: 1, g: 'http://127.0.0.1:8000/gate', c: 'enr_a' })).gate,
    'http://127.0.0.1:8000/gate');
});

test('저장한 토큰을 다시 읽고, 없거나 깨진 파일은 없는 것으로 본다', () => {
  const dir = mkdtempSync(join(tmpdir(), 'gw-store-'));
  const path = join(dir, 'nested', 'token.json');
  writeStoredToken({ gate: 'https://x.example/gate', token: 'sat_t', user_id: 'test_A', expires_at: '2027-03-09T00:00:00Z' }, path);
  assert.equal(readStoredToken(path).user_id, 'test_A');
  if (process.platform !== 'win32') assert.equal(statSync(path).mode & 0o777, 0o600);
  assert.equal(readStoredToken(join(dir, 'missing.json')), undefined);
  writeFileSync(join(dir, 'broken.json'), '{not json');
  assert.equal(readStoredToken(join(dir, 'broken.json')), undefined);
});

test('로그 주소와 토큰 우선순위: 환경 변수 > 등록 파일 > 로컬 로그 API', () => {
  const dir = mkdtempSync(join(tmpdir(), 'gw-target-'));
  const path = join(dir, 'token.json');
  // 등록 전: 로컬 로그 API, 토큰 없음
  assert.deepEqual(logTarget({}, path), { url: 'http://127.0.0.1:8000/api/v1/logs', token: undefined });

  writeStoredToken({ gate: 'https://x.example/gate', token: 'sat_file', user_id: 'test_A', expires_at: 'e' }, path);
  assert.deepEqual(logTarget({}, path), { url: 'https://x.example/gate/logs', token: 'sat_file' });
  // 환경 변수가 있으면 그쪽이 이긴다
  assert.deepEqual(logTarget({ GATEWAY_LOG_API_URL: 'http://127.0.0.1:9/api/v1/logs', GATEWAY_LOG_TOKEN: 'sat_env' }, path),
    { url: 'http://127.0.0.1:9/api/v1/logs', token: 'sat_env' });
  assert.equal(logTarget({ GATEWAY_REMOTE_TOKEN: 'sat_remote' }, path).token, 'sat_remote');
});

test('토큰 확인 주소는 로그 주소가 게이트 것일 때 그 게이트를 쓴다', () => {
  const dir = mkdtempSync(join(tmpdir(), 'gw-base-'));
  const path = join(dir, 'token.json');
  assert.equal(gateBase({ GATEWAY_LOG_API_URL: 'https://x.example/gate/logs' }, path), 'https://x.example/gate');
  assert.equal(gateBase({}, path), undefined);
  writeStoredToken({ gate: 'https://y.example/gate', token: 'sat_f', user_id: 'u', expires_at: 'e' }, path);
  assert.equal(gateBase({}, path), 'https://y.example/gate');
});
