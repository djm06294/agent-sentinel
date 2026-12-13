// 사용자 토큰 저장소 (docs/BUSINESS_DB_ACCESS.md 4절).
// 등록 문자열(ENR-...)로 받은 토큰은 사용자 전용 파일에 저장한다. 토큰 값은 대화나 MCP 응답에 나오지 않는다.
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';

export interface StoredToken {
  gate: string;       // 접근 게이트 주소 (예: https://<접속 주소>/gate)
  token: string;      // 사용자 토큰 (sat_...)
  user_id: string;
  expires_at: string; // ISO 8601
}

const LOCAL_LOG_URL = 'http://127.0.0.1:8000/api/v1/logs';

export function tokenFilePath(env: NodeJS.ProcessEnv = process.env): string {
  return env.GATEWAY_TOKEN_FILE || join(homedir(), '.agent-sentinel', 'token.json');
}

export function readStoredToken(path: string = tokenFilePath()): StoredToken | undefined {
  try {
    const data = JSON.parse(readFileSync(path, 'utf8'));
    if (typeof data?.gate === 'string' && typeof data?.token === 'string' &&
        typeof data?.user_id === 'string' && typeof data?.expires_at === 'string') {
      return data as StoredToken;
    }
  } catch {
    // 파일이 없거나 깨졌으면 등록되지 않은 것으로 본다
  }
  return undefined;
}

export function writeStoredToken(record: StoredToken, path: string = tokenFilePath()): void {
  mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
  const tmp = `${path}.tmp`;
  writeFileSync(tmp, JSON.stringify(record, null, 2) + '\n', { mode: 0o600 });
  renameSync(tmp, path);
}

export function isLoopback(url: URL): boolean {
  return url.hostname === '127.0.0.1' || url.hostname === 'localhost';
}

// 토큰은 https 또는 같은 PC(loopback)의 개발 주소로만 보낸다
export function normalizeGateUrl(gate: string): string {
  const url = new URL(gate);
  if (url.username || url.password || url.search || url.hash) {
    throw new Error('게이트 주소 형식이 맞지 않습니다');
  }
  if (url.protocol !== 'https:' && !isLoopback(url)) {
    throw new Error('게이트 주소는 https만 허용합니다 (같은 PC의 개발 주소는 예외)');
  }
  return gate.replace(/\/+$/, '');
}

// 등록 문자열: ENR- + base64url({"v":1,"g":게이트 주소,"c":등록 코드})
export function parseEnrollment(text: string): { gate: string; code: string } {
  const trimmed = text.trim();
  if (!trimmed.startsWith('ENR-')) throw new Error('등록 문자열은 ENR-로 시작해야 합니다');
  let data: any;
  try {
    data = JSON.parse(Buffer.from(trimmed.slice(4), 'base64url').toString('utf8'));
  } catch {
    throw new Error('등록 문자열을 읽을 수 없습니다');
  }
  if (data?.v !== 1 || typeof data.g !== 'string' || typeof data.c !== 'string' || !data.c.startsWith('enr_')) {
    throw new Error('등록 문자열 형식이 맞지 않습니다');
  }
  return { gate: normalizeGateUrl(data.g), code: data.c };
}

// 로그를 보낼 주소와 토큰. GATEWAY_LOG_API_URL이 우선이고, 없으면 등록된 게이트, 그것도 없으면 로컬 로그 API.
export function logTarget(env: NodeJS.ProcessEnv, path: string = tokenFilePath(env)): { url: string; token?: string } {
  const stored = readStoredToken(path);
  const url = env.GATEWAY_LOG_API_URL || (stored ? `${stored.gate}/logs` : LOCAL_LOG_URL);
  const token = env.GATEWAY_LOG_TOKEN || env.GATEWAY_REMOTE_TOKEN || stored?.token || undefined;
  return { url, token };
}

// 요청을 중계할 접근 게이트 주소. GATEWAY_REMOTE_URL이 우선이고, 없으면 등록할 때 저장한 게이트 주소를 쓴다.
export function remoteUrl(env: NodeJS.ProcessEnv, path: string = tokenFilePath(env)): string | undefined {
  if (env.GATEWAY_REMOTE_URL) return env.GATEWAY_REMOTE_URL;
  const stored = readStoredToken(path);
  return stored ? `${stored.gate}/mcp` : undefined;
}

// 토큰을 확인할 게이트 주소. 로그 주소가 게이트 것이면 거기서 /logs를 떼고, 아니면 등록된 주소를 쓴다.
export function gateBase(env: NodeJS.ProcessEnv, path: string = tokenFilePath(env)): string | undefined {
  const url = logTarget(env, path).url;
  if (url.endsWith('/gate/logs')) return url.slice(0, -'/logs'.length);
  return readStoredToken(path)?.gate;
}
