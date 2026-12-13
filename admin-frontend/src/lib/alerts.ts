/**
 * 이상 알림 API 클라이언트와 표시 문구 (docs/ANOMALY_DETECTION.md 7·8절).
 * 알림은 관리자 백엔드가 아니라 로그 서버(Log API, :8000)에 있다. 개발 서버는 /api/v1을 그쪽으로 넘긴다.
 */
import { ApiError, request } from '@/lib/api'

/** 탐지기는 BEHAVIOR_ANOMALY만 만든다. 앞의 셋은 학습 모델로 합치기 전에 만들어진 알림이다. */
export type RuleId = 'CALL_SPIKE' | 'FAILURE_SPIKE' | 'UNUSUAL_HOUR' | 'BEHAVIOR_ANOMALY'
export type AlertStatus = 'open' | 'normal' | 'suspicious'

export type Severity = 'low' | 'medium' | 'high'

/** 평소와 가장 다른 점 (고정 기준이면 기준과 이번 값) */
export interface Difference {
  aspect: string
  usual: string
  current: string
}

/**
 * 알림을 만들 때의 판단 근거. model이면 학습 모델의 판단, fixed면 평소 기록이 부족해 고정 기준과 비교한 것이다.
 * subject와 mean·std·hour는 합치기 전 알림(CALL_SPIKE 등)에만 있다.
 */
export interface AlertBaseline {
  type: 'subject' | 'fixed' | 'model'
  period_start: string
  period_end: string
  active_windows: number
  active_days: number
  mean?: number
  std?: number
  hour?: number
  hour_active_days?: number
  model?: string
  features?: 'sql' | 'basic'
  score?: number
  threshold?: number
  severity?: Severity
  title?: string
  reason?: string
  differences?: Difference[]
}

export interface Alert {
  alert_id: string
  rule_id: RuleId
  user_id: string
  agent_id: string
  window_start: string
  window_end: string
  event_count: number
  threshold: number
  baseline: AlertBaseline
  first_event_at: string
  last_event_at: string
  status: AlertStatus
  reviewed_at: string | null
  created_at: string
  updated_at: string
}

export interface AlertEvent {
  log_id: string
  timestamp: string
  session_id: string
  sequence_no: number
  tool_name: string
  status: string
  error_code: string | null
  duration_ms: number
}

export interface AlertDetail extends Alert {
  events: AlertEvent[]
}

export interface AlertList {
  data: Alert[]
  meta: { total: number; limit: number; offset: number }
}

export interface AlertQuery {
  status?: AlertStatus
  limit: number
  offset: number
}

/** 로그 서버 연결 실패를 관리자 백엔드 문구와 구분한다 */
function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  return request<T>(method, `/v1/alerts${path}`, body).catch((error: unknown) => {
    if (error instanceof ApiError && error.code === 'network_error') {
      throw new ApiError(0, 'network_error', '로그 서버(Log API)에 연결할 수 없습니다.')
    }
    throw error
  })
}

export function alertQueryString({ status, limit, offset }: AlertQuery) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (status) params.set('status', status)
  return `?${params}`
}

export const alertsApi = {
  list: (query: AlertQuery) => call<AlertList>('GET', alertQueryString(query)),
  get: (id: string) => call<{ data: AlertDetail }>('GET', `/${encodeURIComponent(id)}`).then((r) => r.data),
  review: (id: string, status: AlertStatus) =>
    call<{ data: Alert }>('PATCH', `/${encodeURIComponent(id)}`, { status }).then((r) => r.data),
}

export const RULES: Record<RuleId, { name: string; description: string }> = {
  CALL_SPIKE: {
    name: '호출 급증',
    description: '10분 동안 평소보다 훨씬 많이 호출했습니다. 폭주 루프나 대량 조회일 수 있습니다.',
  },
  FAILURE_SPIKE: {
    name: '실패 급증',
    description: '10분 동안 평소보다 SQL이 훨씬 많이 실패했습니다. 모르는 스키마를 더듬거나 오류 루프에 빠졌을 수 있습니다.',
  },
  UNUSUAL_HOUR: {
    name: '평소와 다른 시간대',
    description: '평소 쓰지 않던 시간에 호출했습니다. 계정·에이전트 도용이나 무인 실행일 수 있습니다.',
  },
  BEHAVIOR_ANOMALY: {
    name: '평소와 다른 행동',
    description:
      '이 사용자·에이전트의 평소 행동을 학습한 모델과 비교해 크게 벗어났습니다(평소 기록이 부족하면 고정 기준과 비교합니다). 평소에 없던 일일 뿐 위험하다는 뜻은 아니니 근거 로그를 확인하세요.',
  },
}

/**
 * 가장 크게 벗어난 값(differences의 첫 번째) → 항목 이름. 여기에 없는 값이면 "평소와 다른 행동"으로 둔다.
 * 키는 app/detector/features.py의 FEATURES label과 같아야 한다.
 */
const BEHAVIOR_NAMES = new Map<string, string>([
  ['호출 수', '호출량 이상'],
  ['실패 수', '실패 이상'],
  ['시간대', '시간대 이상'],
  ['추가(INSERT)', '데이터 변경 이상'],
  ['수정(UPDATE)', '데이터 변경 이상'],
  ['삭제(DELETE)', '데이터 변경 이상'],
  ['바뀐 행(합계)', '데이터 변경 이상'],
  ['바뀐 행(한 번 최대)', '데이터 변경 이상'],
  ['구조 변경(DDL)', '구조·권한 변경 이상'],
  ['권한 변경', '구조·권한 변경 이상'],
  ['받은 행(합계)', '대량 조회 이상'],
  ['받은 행(한 번 최대)', '대량 조회 이상'],
  ['쓴 테이블 수', '테이블 접근 이상'],
  ['처음 쓴 테이블 수', '테이블 접근 이상'],
])

/** 목록·상세의 항목 이름. 표시만 나누며 rule_id와 탐지 결과는 그대로다. */
export function alertName(alert: Alert): string {
  const top = alert.rule_id === 'BEHAVIOR_ANOMALY' ? alert.baseline.differences?.[0]?.aspect : undefined
  return (top && BEHAVIOR_NAMES.get(top)) || RULES[alert.rule_id].name
}

export const SEVERITY_LABEL: Record<Severity, string> = { low: '낮음', medium: '보통', high: '높음' }

export const STATUS_LABEL: Record<AlertStatus, string> = { open: '미판정', normal: '정상', suspicious: '이상' }

const decimal = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 })

/** 기준 기간 일수 (period_start~period_end, 양 끝 포함) */
function periodDays(baseline: AlertBaseline) {
  const day = 24 * 60 * 60 * 1000
  return Math.round((Date.parse(baseline.period_end) - Date.parse(baseline.period_start)) / day) + 1
}

/** 목록·상세에 보여줄 판단 근거 한 줄 (문서 8절의 문구) */
export function evidence(alert: Alert): string {
  const { baseline, event_count: count, threshold } = alert
  if (alert.rule_id === 'BEHAVIOR_ANOMALY') return baseline.title || '평소와 다른 행동'
  if (alert.rule_id === 'UNUSUAL_HOUR') {
    const hour = String(baseline.hour ?? 0).padStart(2, '0')
    return `${hour}시에 호출 ${count}건. 지난 ${periodDays(baseline)}일 동안 이 시간대 사용 기록 없음`
  }
  const what = alert.rule_id === 'CALL_SPIKE' ? '호출' : '실패'
  const usual =
    baseline.type === 'fixed'
      ? `기록 부족으로 고정 기준 ${threshold}건 적용`
      : `평소 평균 ${decimal.format(baseline.mean ?? 0)}건, 기준 ${threshold}건`
  return `10분 동안 ${what} ${count}건. ${usual}`
}
