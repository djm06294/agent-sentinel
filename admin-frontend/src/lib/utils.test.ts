import { describe, expect, it } from 'vitest'

import { remainingLabel } from '@/lib/utils'

describe('remainingLabel', () => {
  const at = '2026-12-10T03:10:00Z'
  const base = new Date(at).getTime()

  it('남은 시간을 분:초로 보여 준다', () => {
    expect(remainingLabel(at, base - 10 * 60_000)).toBe('10:00')
    expect(remainingLabel(at, base - 65_000)).toBe('1:05')
  })

  it('1초 미만은 올려서 0:01', () => {
    expect(remainingLabel(at, base - 200)).toBe('0:01')
  })

  it('시간대 표기가 없으면 UTC로 본다', () => {
    expect(remainingLabel('2026-12-10T03:10:00', base - 65_000)).toBe('1:05')
    expect(remainingLabel('2026-12-10T12:10:00+09:00', base - 65_000)).toBe('1:05')
  })

  it('지났으면 null', () => {
    expect(remainingLabel(at, base)).toBeNull()
    expect(remainingLabel(at, base + 1000)).toBeNull()
  })
})
