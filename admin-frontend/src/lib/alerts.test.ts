import { describe, expect, it } from 'vitest'

import { alertName, alertQueryString, evidence, type Alert } from '@/lib/alerts'
import { formatKstTime } from '@/lib/utils'

const base: Alert = {
  alert_id: '3f0e',
  rule_id: 'CALL_SPIKE',
  user_id: 'local-user',
  agent_id: 'dbhub-agent',
  window_start: '2026-12-01T05:10:00Z',
  window_end: '2026-12-01T05:20:00Z',
  event_count: 47,
  threshold: 20,
  baseline: {
    type: 'subject',
    period_start: '2026-11-17',
    period_end: '2026-11-30',
    active_windows: 86,
    active_days: 9,
    mean: 8,
    std: 4,
  },
  first_event_at: '2026-12-01T05:10:04Z',
  last_event_at: '2026-12-01T05:18:52Z',
  status: 'open',
  reviewed_at: null,
  created_at: '2026-12-01T05:13:31Z',
  updated_at: '2026-12-01T05:19:01Z',
}

describe('합치기 전 알림의 판단 근거 (문서 8절 문구)', () => {
  it('호출 급증은 평소 평균과 기준을 보여준다', () => {
    expect(evidence(base)).toBe('10분 동안 호출 47건. 평소 평균 8건, 기준 20건')
  })

  it('실패 급증은 평균을 소수 한 자리까지 보여준다', () => {
    const alert: Alert = { ...base, rule_id: 'FAILURE_SPIKE', event_count: 12, threshold: 5, baseline: { ...base.baseline, mean: 0.417 } }
    expect(evidence(alert)).toBe('10분 동안 실패 12건. 평소 평균 0.4건, 기준 5건')
  })

  it('기록이 부족하면 고정 기준이라고 알린다', () => {
    const alert: Alert = { ...base, event_count: 63, threshold: 60, baseline: { ...base.baseline, type: 'fixed', mean: undefined } }
    expect(evidence(alert)).toBe('10분 동안 호출 63건. 기록 부족으로 고정 기준 60건 적용')
  })

  it('평소와 다른 시간대는 시각과 기준 기간을 보여준다', () => {
    const alert: Alert = {
      ...base,
      rule_id: 'UNUSUAL_HOUR',
      event_count: 5,
      threshold: 3,
      baseline: { ...base.baseline, mean: undefined, hour: 3, hour_active_days: 0 },
    }
    expect(evidence(alert)).toBe('03시에 호출 5건. 지난 14일 동안 이 시간대 사용 기록 없음')
  })
})

describe('평소와 다른 행동 알림', () => {
  it('모델이 꼽은 다른 점 제목을 근거로 보여준다', () => {
    const alert: Alert = {
      ...base,
      rule_id: 'BEHAVIOR_ANOMALY',
      baseline: { ...base.baseline, type: 'model', title: '삭제(DELETE)·바뀐 행(합계) 평소와 다름' },
    }
    expect(evidence(alert)).toBe('삭제(DELETE)·바뀐 행(합계) 평소와 다름')
    expect(evidence({ ...alert, baseline: { ...alert.baseline, title: '' } })).toBe('평소와 다른 행동')
  })

  it('평소 기록이 부족해 고정 기준을 넘은 알림도 제목을 근거로 보여준다', () => {
    const alert: Alert = {
      ...base,
      rule_id: 'BEHAVIOR_ANOMALY',
      threshold: 1,
      baseline: { ...base.baseline, type: 'fixed', mean: undefined, std: undefined, title: '호출 수가 고정 기준 이상' },
    }
    expect(evidence(alert)).toBe('호출 수가 고정 기준 이상')
  })
})

describe('항목 이름', () => {
  const named = (...aspects: string[]) =>
    alertName({
      ...base,
      rule_id: 'BEHAVIOR_ANOMALY',
      baseline: { ...base.baseline, type: 'model', differences: aspects.map((aspect) => ({ aspect, usual: '', current: '' })) },
    })

  it.each([
    ['호출 수', '호출량 이상'],
    ['실패 수', '실패 이상'],
    ['시간대', '시간대 이상'],
    ['삭제(DELETE)', '데이터 변경 이상'],
    ['바뀐 행(합계)', '데이터 변경 이상'],
    ['권한 변경', '구조·권한 변경 이상'],
    ['받은 행(한 번 최대)', '대량 조회 이상'],
    ['처음 쓴 테이블 수', '테이블 접근 이상'],
  ])('%s → %s', (aspect, name) => {
    expect(named(aspect)).toBe(name)
  })

  it('가장 크게 벗어난 첫 번째 값으로 정한다', () => {
    expect(named('시간대', '호출 수')).toBe('시간대 이상')
  })

  it('분류에 없는 값이거나 다른 점이 없으면 평소와 다른 행동이다', () => {
    expect(named('응답 시간(중앙값)', '호출 수')).toBe('평소와 다른 행동')
    expect(named()).toBe('평소와 다른 행동')
    expect(alertName({ ...base, rule_id: 'BEHAVIOR_ANOMALY' })).toBe('평소와 다른 행동')
  })

  it('합치기 전 알림은 예전 이름을 쓴다', () => {
    expect(alertName(base)).toBe('호출 급증')
  })
})

describe('알림 목록 요청', () => {
  it('상태를 고르지 않으면 보내지 않는다', () => {
    expect(alertQueryString({ limit: 50, offset: 0 })).toBe('?limit=50&offset=0')
    expect(alertQueryString({ status: 'open', limit: 50, offset: 50 })).toBe('?limit=50&offset=50&status=open')
  })

  it('구간 끝 시각을 한국 시간으로 표시한다', () => {
    expect(formatKstTime('2026-12-01T05:20:00Z')).toBe('14:20')
    expect(formatKstTime('2026-12-01T05:20:05Z', true)).toBe('14:20:05')
  })

  it('시간대가 빠진 서버 시각도 UTC로 읽는다 (SQLite)', () => {
    expect(formatKstTime('2026-12-01T05:20:00')).toBe('14:20')
    expect(formatKstTime('2026-12-01T05:20:00.123456')).toBe('14:20')
    expect(formatKstTime('2026-12-01T05:20:00+00:00')).toBe('14:20')
    expect(formatKstTime('2026-12-01T14:20:00+09:00')).toBe('14:20')
  })
})
