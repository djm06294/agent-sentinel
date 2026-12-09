/**
 * 행동 로그 조회 API 클라이언트와 표시 문구 (docs/API_SPEC.md).
 * 로그는 관리자 백엔드가 아니라 로그 서버(Log API, :8000)에 있다. 개발 서버는 /api/v1을 그쪽으로 넘긴다.
 */
import { ApiError, request } from '@/lib/api'

export type LogStatus = 'success' | 'failure' | 'denied'

/** Gateway가 남기는 값만. SQL 원문·결과 행은 없다 (docs/GATEWAY_LOG_SPEC.md 2절) */
export interface LogMetadata {
  transport?: string | null
  resource_type?: string | null
  request_bytes?: number | null
  tables?: string[] | null
  table_count?: number | null
  result_count?: number | null
  rows_affected?: number | null
  retry_count?: number | null
}

export interface BehaviorLog {
  log_id: string
  timestamp: string
  received_at: string
  user_id: string
  agent_id: string
  session_id: string
  request_id: string
  sequence_no: number
  tool_name: string
  action: string
  resource: string
  status: LogStatus
  duration_ms: number
  error_code: string | null
  metadata: LogMetadata
}

export interface LogList {
  data: BehaviorLog[]
  meta: { total: number; limit: number; offset: number }
}

export interface LogQuery {
  status?: LogStatus
  user_id?: string
  agent_id?: string
  session_id?: string
  /** ISO 8601 (시간대 포함). from 이상 */
  from?: string
  limit: number
  offset: number
}

/** 로그 서버 연결 실패를 관리자 백엔드 문구와 구분한다 */
function call<T>(path: string): Promise<T> {
  return request<T>('GET', `/v1/logs${path}`).catch((error: unknown) => {
    if (error instanceof ApiError && error.code === 'network_error') {
      throw new ApiError(0, 'network_error', '로그 서버(Log API)에 연결할 수 없습니다.')
    }
    throw error
  })
}

export function logQueryString({ limit, offset, ...filters }: LogQuery) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, value)
  }
  return `?${params}`
}

export const logsApi = {
  list: (query: LogQuery) => call<LogList>(logQueryString(query)),
}

export const LOG_STATUS_LABEL: Record<LogStatus, string> = { success: '성공', failure: '실패', denied: '차단' }

/** Gateway가 남기는 action (mcp-gateway/src/sql-summary.ts). 모르는 값은 그대로 보여준다 */
export const ACTION_LABEL: Record<string, string> = {
  search: '구조 검색',
  tool_call: '도구 호출',
  read: '조회',
  insert: '추가',
  update: '수정',
  delete: '삭제',
  ddl: '구조 변경',
  privilege: '권한 변경',
  other: '기타 SQL',
  unknown: '분석 못 함',
}

/** 조회 기간. 시각은 선택할 때 정해 목록 갱신 중에 바뀌지 않게 한다 */
export const PERIODS = [
  { value: '1h', label: '최근 1시간', hours: 1 },
  { value: '24h', label: '최근 24시간', hours: 24 },
  { value: '7d', label: '최근 7일', hours: 24 * 7 },
  { value: '30d', label: '최근 30일', hours: 24 * 30 },
  { value: 'all', label: '전체 기간', hours: null },
] as const
export type Period = (typeof PERIODS)[number]['value']

export function periodStart(period: Period, now = Date.now()): string | undefined {
  const hours = PERIODS.find((p) => p.value === period)?.hours
  return hours == null ? undefined : new Date(now - hours * 60 * 60 * 1000).toISOString()
}

/** 목록에 보여줄 행 수 한 줄. 받은 행과 바꾼 행 중 있는 것만 */
export function rowsSummary({ result_count, rows_affected }: LogMetadata): string {
  const parts = []
  if (rows_affected != null) parts.push(`${rows_affected.toLocaleString('ko-KR')}행 변경`)
  if (result_count != null) parts.push(`${result_count.toLocaleString('ko-KR')}행 받음`)
  return parts.join(' · ') || '—'
}

/** 차단 사유 코드의 한국어 설명 (명세 1-4). 행동 로그의 error_code에 마우스를 올리면 보인다 */
export const DENIAL_LABEL: Record<string, string> = {
  NO_MATCHING_POLICY: '이 DB에 적용되는 정책이 없음',
  TABLE_NOT_ALLOWED: '이 테이블에 대한 정책이 없음',
  TABLE_NO_ACCESS: '접근이 금지된 테이블',
  INSUFFICIENT_PERMISSION: '권한 수준이 부족함',
  ACTION_NOT_ALLOWED: '에이전트로 실행할 수 없는 작업',
  DDL_DISABLED: '구조 변경은 아직 지원하지 않음',
  SQL_UNPARSABLE: 'SQL을 분석할 수 없음',
  TABLE_NAME_UNSUPPORTED: '지원하지 않는 테이블 이름',
  UNKNOWN_TOOL: '허용되지 않은 도구',
  UNKNOWN_USER: '등록되지 않은 사용자',
  USER_INACTIVE: '비활성 사용자',
  USER_NOT_APPROVED: '승인 대기 사용자',
  UNKNOWN_AGENT: '등록되지 않은 에이전트',
  AGENT_INACTIVE: '비활성 에이전트',
  AGENT_NOT_ASSIGNED: '사용자에게 연결되지 않은 에이전트',
  UNKNOWN_SERVER: '대상 DB를 찾을 수 없음',
  SERVER_INACTIVE: '비활성 대상 DB',
  POLICY_DENY: '정책에 의해 차단됨',
}
