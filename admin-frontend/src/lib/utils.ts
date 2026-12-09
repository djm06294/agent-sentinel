import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** 서버 시각은 UTC다. 시간대 표시가 빠진 값(SQLite 등)도 현지 시각이 아니라 UTC로 읽는다 */
function parseServerTime(iso: string) {
  return new Date(/(Z|[+-]\d{2}:?\d{2})$/i.test(iso) || !iso.includes('T') ? iso : `${iso}Z`)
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
  }).format(parseServerTime(iso))
}

/** 같은 날 안의 시각만 (예: 14:20, seconds면 14:20:05) */
export function formatKstTime(iso: string, seconds = false) {
  return new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul',
    hour: '2-digit',
    minute: '2-digit',
    second: seconds ? '2-digit' : undefined,
    hourCycle: 'h23',
  }).format(parseServerTime(iso))
}
