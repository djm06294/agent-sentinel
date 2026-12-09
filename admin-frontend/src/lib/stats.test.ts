import { describe, expect, it } from 'vitest'

import { niceTicks, percent, shortDate } from '@/lib/stats'

describe('niceTicks', () => {
  it('0부터 최댓값을 덮는 1·2·5 간격', () => {
    expect(niceTicks(0)).toEqual([0, 1])
    expect(niceTicks(3)).toEqual([0, 1, 2, 3])
    expect(niceTicks(47)).toEqual([0, 20, 40, 60])
    expect(niceTicks(100)).toEqual([0, 50, 100])
    expect(niceTicks(1234)).toEqual([0, 500, 1000, 1500])
  })
})

describe('percent', () => {
  it('소수 한 자리, 분모 0이면 null', () => {
    expect(percent(1, 3)).toBe(33.3)
    expect(percent(0, 5)).toBe(0)
    expect(percent(0, 0)).toBeNull()
  })
})

it('shortDate', () => {
  expect(shortDate('2026-12-09')).toBe('12.9')
})
