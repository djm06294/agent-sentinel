// Gateway가 직접 답하는 MCP 도구 (DBHub로 보내지 않는다, DB 행동 로그에도 남기지 않는다).
// - sentinel_token_status: 이 PC의 사용자 토큰이 누구의 것이고 언제까지인지 알려 준다. 토큰 값은 보이지 않는다.
// - sentinel_enroll: 관리자가 준 등록 문자열로 토큰을 받아 이 PC에 저장한다. 토큰 값은 응답에 없다.
import { readdirSync } from 'node:fs';

import { gateBase, normalizeGateUrl, parseEnrollment, readStoredToken, writeStoredToken } from './token-store.js';

export const LOCAL_TOOLS = [
  {
    name: 'sentinel_token_status',
    description: 'agent-sentinel 사용자 토큰의 사용자, 상태, 만료 시각을 확인한다. 토큰 값은 표시하지 않는다.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'sentinel_enroll',
    description: '관리자가 준 등록 문자열(ENR-로 시작)로 이 PC의 사용자 토큰을 등록한다. 토큰은 파일에 저장되고 대화에 표시되지 않는다. 등록 문자열은 한 번만 쓸 수 있다.',
    inputSchema: {
      type: 'object',
      properties: { enrollment: { type: 'string', description: '관리자가 발급한 등록 문자열 (ENR-로 시작)' } },
      required: ['enrollment'],
      additionalProperties: false,
    },
  },
];

const LOCAL_NAMES = new Set(LOCAL_TOOLS.map((tool) => tool.name));

export interface LocalCall { id: unknown; name: string; args: Record<string, unknown> }

export interface LocalToolDeps {
  env: NodeJS.ProcessEnv;
  storePath: string;
  outboxDir: string;
  fetch: typeof fetch;
}

export interface LocalToolResult { text: string; isError: boolean }

// 클라이언트 → Gateway 메시지가 로컬 도구 호출이면 그 내용을 돌려준다
export function localToolCall(line: string): LocalCall | undefined {
  let message: any;
  try { message = JSON.parse(line); } catch { return undefined; }
  if (message?.method !== 'tools/call' || message.id === undefined) return undefined;
  const name = message.params?.name;
  if (typeof name !== 'string' || !LOCAL_NAMES.has(name)) return undefined;
  const args = message.params?.arguments;
  return { id: message.id, name, args: args && typeof args === 'object' ? args : {} };
}

// tools/list 요청이면 응답을 찾을 키를 돌려준다
export function toolsListKey(line: string): string | undefined {
  let message: any;
  try { message = JSON.parse(line); } catch { return undefined; }
  if (message?.method !== 'tools/list' || message.id === undefined) return undefined;
  return JSON.stringify(message.id);
}

// 서버 → 클라이언트 응답이 pending의 tools/list 응답이면 로컬 도구를 덧붙인다
export function withLocalTools(line: string, pending: Set<string>): string {
  if (pending.size === 0) return line; // 대부분의 응답은 파싱하지 않는다
  let message: any;
  try { message = JSON.parse(line); } catch { return line; }
  const key = JSON.stringify(message?.id);
  if (message?.id === undefined || !pending.delete(key) || !Array.isArray(message?.result?.tools)) return line;
  message.result.tools.push(...LOCAL_TOOLS.map((tool) => ({ ...tool })));
  return JSON.stringify(message);
}

export async function runLocalTool(call: LocalCall, deps: LocalToolDeps): Promise<LocalToolResult> {
  try {
    return call.name === 'sentinel_enroll' ? await enroll(call.args, deps) : await tokenStatus(deps);
  } catch (err) {
    return { text: `처리하지 못했습니다: ${(err as Error).message}`, isError: true };
  }
}

const ENROLL_MESSAGES: Record<string, string> = {
  ENROLL_CODE_INVALID: '등록 문자열이 잘못되었거나 이미 쓰였습니다. 관리자에게 새 등록 문자열을 요청하세요.',
  ENROLL_CODE_EXPIRED: '등록 문자열이 만료되었습니다 (10분). 관리자에게 새 등록 문자열을 요청하세요.',
  USER_INACTIVE: '이 사용자는 비활성 상태라 등록할 수 없습니다. 관리자에게 문의하세요.',
};

async function enroll(args: Record<string, unknown>, deps: LocalToolDeps): Promise<LocalToolResult> {
  const text = typeof args.enrollment === 'string' ? args.enrollment : '';
  if (!text) {
    return { text: '등록 문자열(enrollment)이 필요합니다. 관리자에게 받은 ENR-로 시작하는 값을 넣으세요.', isError: true };
  }
  const { gate, code } = parseEnrollment(text);

  let response: Response;
  try {
    response = await deps.fetch(`${gate}/enroll`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ code }),
      signal: AbortSignal.timeout(10_000),
    });
  } catch {
    return {
      text: '게이트에 연결하지 못했습니다. 네트워크를 확인한 뒤 다시 시도하세요. 응답을 받지 못했다면 등록 문자열이 이미 쓰였을 수 있으니, 실패하면 관리자에게 새 등록 문자열을 요청하세요.',
      isError: true,
    };
  }

  const body = await response.json().catch(() => null) as any;
  if (response.status !== 201 || typeof body?.token !== 'string') {
    const message = ENROLL_MESSAGES[body?.reason] ?? `등록하지 못했습니다 (HTTP ${response.status}).`;
    return { text: message, isError: true };
  }

  writeStoredToken({ gate, token: body.token, user_id: body.user_id, expires_at: body.expires_at }, deps.storePath);
  const lines = [
    `등록 완료. 사용자 ${body.user_id}, 토큰 만료 ${body.expires_at}.`,
    '토큰은 이 PC의 사용자 전용 파일에 저장했고 대화에는 표시하지 않습니다. 다음 로그 전송부터 이 토큰을 씁니다.',
  ];
  if (deps.env.GATEWAY_LOG_API_URL) {
    lines.push(`주의: GATEWAY_LOG_API_URL(${deps.env.GATEWAY_LOG_API_URL})이 지정되어 있어 로그는 그 주소로 갑니다. 서버로 보내려면 이 설정을 지우세요.`);
  }
  return { text: lines.join('\n'), isError: false };
}

const STATUS_MESSAGES: Record<string, string> = {
  TOKEN_EXPIRED: '토큰이 만료되었습니다. 관리자에게 새 등록 문자열을 요청해 sentinel_enroll로 등록하세요.',
  TOKEN_INVALID: '토큰이 맞지 않거나 폐기되었습니다. 관리자에게 새 등록 문자열을 요청하세요.',
  TOKEN_MISSING: '토큰이 전달되지 않았습니다.',
};

async function tokenStatus(deps: LocalToolDeps): Promise<LocalToolResult> {
  const stored = readStoredToken(deps.storePath);
  const token = deps.env.GATEWAY_LOG_TOKEN || deps.env.GATEWAY_REMOTE_TOKEN || stored?.token;
  const pending = countPending(deps.outboxDir);
  const pendingLine = `대기 중인 행동 로그: ${pending}건 (서버에 보내지 못한 것. 연결되면 자동으로 전송합니다)`;

  if (!token) {
    return {
      text: `이 PC에 사용자 토큰이 없습니다. 관리자에게 등록 문자열을 받아 sentinel_enroll로 등록하세요.\n${pendingLine}`,
      isError: false,
    };
  }
  const gate = gateBase(deps.env, deps.storePath);
  if (!gate) {
    return { text: `토큰은 있지만 게이트 주소를 알 수 없습니다 (등록을 다시 하거나 GATEWAY_LOG_API_URL을 지정하세요).\n${pendingLine}`, isError: true };
  }

  const savedExpiry = stored?.expires_at ?? '알 수 없음';
  let response: Response;
  try {
    response = await deps.fetch(`${normalizeGateUrl(gate)}/token`, {
      headers: { authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(10_000),
    });
  } catch {
    return { text: `서버에 연결하지 못해 상태를 확인하지 못했습니다. 저장된 만료 시각: ${savedExpiry}\n${pendingLine}`, isError: false };
  }

  const body = await response.json().catch(() => null) as any;
  let status: string;
  if (response.status === 200) {
    status = `사용자 ${body.user_id}: 사용 가능. 만료 ${body.expires_at} (약 ${body.days_left}일 남음).`;
  } else if (response.status === 401) {
    const reason = STATUS_MESSAGES[body?.reason] ? body.reason : 'TOKEN_INVALID';
    const expiry = body?.expires_at ? ` (만료 시각 ${body.expires_at})` : '';
    status = `${STATUS_MESSAGES[reason]}${expiry}`;
  } else if (response.status === 403) {
    status = '이 사용자는 비활성 상태입니다. 관리자에게 문의하세요.';
  } else {
    status = `상태를 확인하지 못했습니다 (HTTP ${response.status}).`;
  }
  return { text: `${status}\n${pendingLine}`, isError: false };
}

function countPending(outboxDir: string): number {
  try {
    return readdirSync(outboxDir).filter((name) => name.endsWith('.pending.json')).length;
  } catch {
    return 0;
  }
}

