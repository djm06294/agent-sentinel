/**
 * 대시보드 통계 API 클라이언트 (docs/API_SPEC.md "대시보드 통계").
 * 통계는 로그 서버(Log API, :8000)에 있다. 개발 서버는 /api/v1을 그쪽으로 넘긴다.
 */
import { ApiError, request } from '@/lib/api'
import type { LogStatus } from '@/lib/logs'

export interface DailyCount {
  /** 한국 날짜 YYYY-MM-DD */
  date: string
  success: number
  failure: number
  denied: number
  total: number
}

export interface SubjectCount {
  id: string
  total: number
  failure: number
  denied: number
}

export interface Stats {
  timezone: string
  days: number
  today: DailyCount
  daily: DailyCount[]
  top_users: SubjectCount[]
  top_agents: SubjectCount[]
  open_alerts: number
  alerts_today: number
}

export const statsApi = {
  get: (days: number) =>
    request<{ data: Stats }>('GET', `/v1/stats?days=${days}`)
      .then((r) => r.data)
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.code === 'network_error') {
          throw new ApiError(0, 'network_error', '로그 서버(Log API)에 연결할 수 없습니다.')
        }
        throw error
      }),
}

export const STAT_PERIODS = [
  { days: 7, label: '최근 7일' },
  { days: 14, label: '최근 14일' },
  { days: 30, label: '최근 30일' },
] as const

/**
 * 결과별 막대 색. 쌓는 순서(아래→위)도 이 순서다.
 * 색약 시뮬레이션에서도 이웃한 색끼리 구분되도록 검증한 조합이다(dataviz validate_palette).
 * 실패 색은 흰 배경 대비가 3:1에 못 미치므로 범례·툴팁·표 보기로 값을 함께 보여준다.
 */
export const SERIES: { key: LogStatus; label: string; color: string }[] = [
  { key: 'success', label: '성공', color: '#2f6fd1' },
  { key: 'failure', label: '실패', color: '#d68a00' },
  { key: 'denied', label: '차단', color: '#c62f3a' },
]

/** 0부터 max를 덮는 깔끔한 눈금 (1·2·5 × 10^n 간격, 눈금 4개 안팎) */
export function niceTicks(max: number, count = 4): number[] {
  if (max <= 0) return [0, 1]
  const raw = max / count
  const power = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? 10 * power
  const ticks = []
  for (let value = 0; value < max + step; value += step) ticks.push(value)
  return ticks
}

/** 비율(%) 한 자리. 분모가 0이면 null */
export function percent(part: number, whole: number): number | null {
  return whole === 0 ? null : Math.round((part / whole) * 1000) / 10
}

/** 'YYYY-MM-DD' → 'M.D' */
export function shortDate(day: string) {
  const [, month, date] = day.split('-')
  return `${Number(month)}.${Number(date)}`
}
