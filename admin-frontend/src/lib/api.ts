/** 관리자 백엔드(admin-backend) API 클라이언트. 형식은 docs/specs/11_관리자백엔드.md 5절. */


/** 권한 수준 (명세 1-1). 허용 쿼리와 색은 화면 표시용이다. */
export type PermissionLevel = 'NO_ACCESS' | 'READ_ONLY' | 'READ_WRITE' | 'ADMIN'
export const PERMISSION_LEVELS: readonly {
  value: PermissionLevel
  label: string
  description: string
  tone: 'deny' | 'neutral' | 'write' | 'admin'
}[] = [
  { value: 'NO_ACCESS', label: '접근 금지', description: '조회도 할 수 없습니다', tone: 'deny' },
  { value: 'READ_ONLY', label: '조회', description: 'SELECT', tone: 'neutral' },
  { value: 'READ_WRITE', label: '조회·변경', description: 'SELECT, INSERT, UPDATE, DELETE', tone: 'write' },
  { value: 'ADMIN', label: '관리', description: '조회·변경 + 구조 변경(DDL). 구조 변경은 아직 게이트에서 차단됩니다', tone: 'admin' },
]

interface Timestamps {
  created_at: string
  updated_at: string
}

export interface AgentUser extends Timestamps {
  id: string
  name: string
  department: string | null
  /** 이 사용자가 쓸 수 있는 에이전트 종류. 목록에 없는 에이전트로 오면 차단 */
  agent_ids: string[]
  is_active: boolean
  /** 스스로 등록한 사용자는 관리자가 승인하기 전까지 false (모든 접근 차단) */
  is_approved: boolean
  has_token: boolean
}

/** 첫 화면(/api/admin, /api/self)에서 쓰는 형식. 백엔드 admin_api/auth_routes.py */
export interface AdminSession {
  user: string
  /** 로그인 설정이 없는 로컬 개발 모드 */
  dev: boolean
}

export interface TokenStatus {
  has_token: boolean
  status: 'none' | 'active' | 'expired'
  expires_at: string | null
}

export interface EnrollmentIssued {
  user_id: string
  enrollment: string
  code_expires_at: string
  token_expires_in_days: number
}

export interface SelfProfile {
  id: string
  name: string
  department: string | null
  agents: { id: string; name: string }[]
  is_active: boolean
  is_approved: boolean
  has_policy: boolean
  token: TokenStatus
}

export interface SelfRegisterInput {
  id: string
  name: string
  department: string
  agent_ids: string[]
}
export type SelfLoginInput = Omit<SelfRegisterInput, 'agent_ids'>

/** 사용자가 고르는 부서. 백엔드 admin_api/schemas.py DEPARTMENTS와 같은 값 */
export const DEPARTMENTS = ['연구개발팀', '생산관리팀', '품질관리팀', '구매팀', '경영지원팀'] as const

/** 에이전트 종류. 백엔드 AgentKind, Gateway의 clientInfo 인식 결과와 같은 값 */
export const AGENT_KINDS = [
  { value: 'claude_code', label: 'Claude Code' },
  { value: 'cursor', label: 'Cursor' },
  { value: 'codex', label: 'Codex' },
] as const

export interface Agent extends Timestamps {
  id: string
  name: string
  is_active: boolean
}

export const DB_TYPES = [
  { value: 'POSTGRESQL', label: 'PostgreSQL' },
  { value: 'MYSQL', label: 'MySQL' },
  { value: 'MARIADB', label: 'MariaDB' },
  { value: 'SQLSERVER', label: 'SQL Server' },
  { value: 'SQLITE', label: 'SQLite' },
  { value: 'ORACLE', label: 'Oracle' },
] as const

export const MCP_TYPES = [{ value: 'DBHUB', label: 'DBHub' }] as const

export const labelOf = (list: readonly { value: string; label: string }[], value: string) =>
  list.find((o) => o.value === value)?.label ?? value

export interface Server extends Timestamps {
  id: string
  name: string
  db_type: string
  mcp_type: string
  database: string
  is_active: boolean
}

/** (사용자·부서) × 에이전트 × 대상 서버 × 스키마·테이블 → 권한 수준. all_*가 true면 "전체"이고 목록은 비어 있다 */
export interface Policy extends Timestamps {
  id: string
  name: string
  permission_level: PermissionLevel
  priority: number
  all_users: boolean
  user_ids: string[]
  departments: string[]
  all_agents: boolean
  agent_ids: string[]
  all_servers: boolean
  server_ids: string[]
  all_schemas: boolean
  schema_names: string[]
  all_tables: boolean
  /** '스키마.테이블' 소문자 */
  table_names: string[]
  is_active: boolean
  description: string | null
  created_by: string | null
  updated_by: string | null
}

/** 대상 DB의 테이블 한 개 (정책 화면의 선택 목록) */
export interface ServerObject {
  schema: string
  table: string
}

export type PolicyInput = Omit<Policy, 'id' | 'created_by' | 'updated_by' | keyof Timestamps>
export type AgentUserInput = Omit<AgentUser, 'has_token' | 'is_approved' | keyof Timestamps>
export type AgentInput = Omit<Agent, keyof Timestamps>
export type ServerInput = Omit<Server, keyof Timestamps>

/** 백엔드 오류 응답 {"error": {code, message, fields}} */
export class ApiError extends Error {
  status: number
  code: string
  fields: { loc: string[]; msg: string }[]

  constructor(status: number, code: string, message: string, fields: ApiError['fields'] = []) {
    super(message)
    this.status = status
    this.code = code
    this.fields = fields
  }
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'network_error', '관리자 백엔드에 연결할 수 없습니다.')
  }
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const err = data?.error
    const apiError = new ApiError(response.status, err?.code ?? 'http_error', err?.message ?? response.statusText, err?.fields)
    // 관리자 로그인이 풀리면(쿠키 만료·로그아웃) 첫 화면으로 돌아간다. 사용자 화면(/self)은 화면이 직접 처리한다.
    if (apiError.code === 'not_authenticated' && !path.startsWith('/self') && !path.startsWith('/admin/')) {
      window.location.assign('/')
    }
    throw apiError
  }
  return data as T
}

const resource = <T, Input>(path: string) => ({
  list: () => request<T[]>('GET', path),
  create: (input: Input) => request<T>('POST', path, input),
  update: (id: string, changes: Partial<Input>) => request<T>('PATCH', `${path}/${encodeURIComponent(id)}`, changes),
})

export const api = {
  users: {
    ...resource<AgentUser, AgentUserInput>('/agent-users'),
    remove: (id: string) => request<void>('DELETE', `/agent-users/${encodeURIComponent(id)}`),
    approve: (id: string) => request<AgentUser>('PATCH', `/agent-users/${encodeURIComponent(id)}`, { is_approved: true }),
    issueEnrollment: (id: string, days: number) =>
      request<EnrollmentIssued>('POST', `/agent-users/${encodeURIComponent(id)}/enrollment`, { expires_in_days: days }),
  },
  agents: resource<Agent, AgentInput>('/agents'),
  servers: {
    ...resource<Server, ServerInput>('/servers'),
    remove: (id: string) => request<void>('DELETE', `/servers/${encodeURIComponent(id)}`),
    objects: (id: string) => request<ServerObject[]>('GET', `/servers/${encodeURIComponent(id)}/objects`),
  },
  departments: () => request<string[]>('GET', '/departments'),
  businessDatabases: () => request<string[]>('GET', '/business-databases'),
  admin: {
    login: (username: string, password: string) => request<AdminSession>('POST', '/admin/login', { username, password }),
    logout: () => request<void>('POST', '/admin/logout'),
    session: () => request<AdminSession>('GET', '/admin/session'),
  },
  self: {
    agents: () => request<{ id: string; name: string }[]>('GET', '/self/agents'),
    register: (input: SelfRegisterInput) => request<SelfProfile>('POST', '/self/register', input),
    login: (input: SelfLoginInput) => request<SelfProfile>('POST', '/self/login', input),
    logout: () => request<void>('POST', '/self/logout'),
    me: () => request<SelfProfile>('GET', '/self/me'),
  },
  policies: {
    ...resource<Policy, PolicyInput>('/policies'),
    remove: (id: string) => request<void>('DELETE', `/policies/${encodeURIComponent(id)}`),
  },
}

/** 오류 코드를 화면 문구로 */
export function errorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) return '알 수 없는 오류가 발생했습니다.'
  switch (error.code) {
    case 'already_exists':
      return '같은 ID가 이미 있습니다.'
    case 'invalid_reference':
      return '선택한 대상이 존재하지 않습니다. 목록을 새로고침해 주세요.'
    case 'validation_error':
      return '입력값을 확인해 주세요.'
    case 'not_found':
      return '항목을 찾을 수 없습니다. 이미 삭제되었을 수 있습니다.'
    case 'invalid_credentials':
      return '아이디 또는 비밀번호가 맞지 않습니다.'
    case 'login_failed':
      return '사용자 ID·이름·부서가 등록한 정보와 맞지 않습니다.'
    case 'not_authenticated':
      return '로그인이 필요합니다.'
    case 'unapproved_user':
      return '먼저 사용자를 승인하세요.'
    case 'inactive_user':
      return '사용이 꺼진 사용자입니다. 먼저 사용 스위치를 켜세요.'
    case 'gate_url_not_configured':
      return '게이트 주소(ADMIN_GATE_PUBLIC_URL)가 설정되지 않아 발급할 수 없습니다.'
    default:
      return error.message
  }
}
