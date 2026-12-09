import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** 서버 시각(UTC)을 한국 시간으로 표시 (00_공통_인터페이스 3절: 화면 표시만 KST) */
export function formatKst(iso: string, seconds = false) {
  return new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: seconds ? '2-digit' : undefined,
    hour12: false,
  }).format(parseUtc(iso))
}

/** 날짜만 (예: 2027. 03. 09.) */
export function formatKstDate(iso: string) {
  return new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(parseUtc(iso))
}

/** 서버 시각 문자열을 Date로. 시간대 표기가 없으면(예: SQLite) UTC로 본다 */
export function parseUtc(iso: string) {
  return new Date(/(Z|[+-]\d{2}:?\d{2})$/i.test(iso) ? iso : `${iso}Z`)
}

/** 남은 시간을 "9:41" 형태로 (1초 미만은 올림). 지났으면 null */
export function remainingLabel(expiresAt: string, now: number): string | null {
  const ms = parseUtc(expiresAt).getTime() - now
  if (ms <= 0) return null
  const total = Math.ceil(ms / 1000)
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

/** 같은 날 안의 시각만 (예: 14:20, seconds면 14:20:05) */
export function formatKstTime(iso: string, seconds = false) {
  return new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul',
    hour: '2-digit',
    minute: '2-digit',
    second: seconds ? '2-digit' : undefined,
    hourCycle: 'h23',
  }).format(new Date(iso))
}
