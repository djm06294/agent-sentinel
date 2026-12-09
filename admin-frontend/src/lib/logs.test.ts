import { describe, expect, it } from 'vitest'

import { logQueryString, periodStart, rowsSummary } from '@/lib/logs'

describe('logQueryString', () => {
  it('보낸 조건만 넣는다', () => {
    expect(logQueryString({ limit: 50, offset: 0 })).toBe('?limit=50&offset=0')
    const query = logQueryString({
      limit: 50,
      offset: 100,
      status: 'denied',
      user_id: 'local-user',
      session_id: undefined,
      from: '2026-12-01T00:00:00.000Z',
    })
    const params = new URLSearchParams(query)
    expect(Object.fromEntries(params)).toEqual({
      limit: '50',
      offset: '100',
      status: 'denied',
      user_id: 'local-user',
      from: '2026-12-01T00:00:00.000Z',
    })
  })
})

describe('periodStart', () => {
  const now = Date.parse('2026-12-09T12:00:00Z')
  it('기간만큼 앞선 UTC 시각, 전체 기간이면 없음', () => {
    expect(periodStart('1h', now)).toBe('2026-12-09T11:00:00.000Z')
    expect(periodStart('7d', now)).toBe('2026-12-02T12:00:00.000Z')
    expect(periodStart('all', now)).toBeUndefined()
  })
})

describe('rowsSummary', () => {
  it('있는 값만 보여준다', () => {
    expect(rowsSummary({})).toBe('—')
    expect(rowsSummary({ result_count: 1200 })).toBe('1,200행 받음')
    expect(rowsSummary({ result_count: 0, rows_affected: 3 })).toBe('3행 변경 · 0행 받음')
  })
})
