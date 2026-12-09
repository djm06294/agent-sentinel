// 에이전트 종류 인식: MCP initialize 요청의 clientInfo.name으로 Claude Code·Cursor·Codex를 구분한다.
//
// 결과는 관리자 백엔드의 에이전트 id(AgentKind)와 같은 값이며, 정책 확인과 행동 로그의 agent_id로 쓴다.
// clientInfo는 클라이언트가 스스로 밝히는 값이라 인증된 신원이 아니다 (인증은 T-03).

type Message = Record<string, any>;

/** 알 수 없는 클라이언트. 관리자에 등록되지 않은 값이라 정책 확인에서 UNKNOWN_AGENT로 차단된다. */
export const UNKNOWN_AGENT = 'unknown_agent';

// 클라이언트 이름에 들어 있는 단어 → 에이전트 종류 (admin-backend schemas.AgentKind와 맞춤)
const KINDS: [RegExp, string][] = [
  [/claude/i, 'claude_code'],
  [/cursor/i, 'cursor'],
  [/codex/i, 'codex'],
];

export function agentKindFromClientName(name: unknown): string | undefined {
  if (typeof name !== 'string') return undefined;
  return KINDS.find(([pattern]) => pattern.test(name))?.[1];
}

/** 연결 하나의 에이전트 종류. 환경변수로 고정했으면 그 값을 쓰고, 아니면 initialize에서 알아낸다. */
export class AgentIdentity {
  private current: string;

  constructor(private readonly fixed: string | undefined, private readonly onChange?: (id: string, clientName: string) => void) {
    this.current = fixed ?? UNKNOWN_AGENT;
  }

  get id(): string {
    return this.current;
  }

  /** 클라이언트 → 서버 메시지 한 줄. initialize면 clientInfo로 종류를 정한다. */
  observe(line: string): void {
    if (this.fixed !== undefined) return;
    let msg: Message;
    try {
      msg = JSON.parse(line);
    } catch {
      return;
    }
    // 최신 Claude Code는 initialize 대신 server/discover를 보내고, clientInfo를 _meta에 넣는다
    let clientName: unknown;
    if (msg?.method === 'initialize') clientName = msg.params?.clientInfo?.name;
    else if (msg?.method === 'server/discover') clientName = msg.params?._meta?.['io.modelcontextprotocol/clientInfo']?.name;
    else return;
    this.current = agentKindFromClientName(clientName) ?? UNKNOWN_AGENT;
    this.onChange?.(this.current, typeof clientName === 'string' ? clientName.slice(0, 64) : '(none)');
  }
}
