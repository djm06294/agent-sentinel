import { useState } from 'react'

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { SERIES, niceTicks, shortDate, type DailyCount } from '@/lib/stats'

const PLOT_HEIGHT = 200

function Swatch({ color }: { color: string }) {
  return <span className="inline-block size-2.5 shrink-0 rounded-[3px]" style={{ background: color }} aria-hidden />
}

export function Legend() {
  return (
    <ul className="text-muted-foreground flex gap-4 text-xs">
      {SERIES.map((s) => (
        <li key={s.key} className="flex items-center gap-1.5">
          <Swatch color={s.color} />
          {s.label}
        </li>
      ))}
    </ul>
  )
}

/** 날짜별 결과 쌓은 막대. 막대 위에 올리면 그날 값을 보여준다 */
export function DailyChart({ daily }: { daily: DailyCount[] }) {
  const [hover, setHover] = useState<number | null>(null)
  const ticks = niceTicks(Math.max(...daily.map((d) => d.total), 0))
  const top = ticks[ticks.length - 1]
  // 날짜 글자가 겹치지 않게 30일이면 5일마다, 14일이면 이틀마다 쓴다
  const labelEvery = daily.length > 20 ? 5 : daily.length > 10 ? 2 : 1

  return (
    <div className="flex gap-3">
      <div className="text-muted-foreground relative w-8 shrink-0 text-right text-[11px] tabular-nums" style={{ height: PLOT_HEIGHT }}>
        {ticks.map((t) => (
          <span key={t} className="absolute right-0 -translate-y-1/2" style={{ top: PLOT_HEIGHT - (t / top) * PLOT_HEIGHT }}>
            {t.toLocaleString('ko-KR')}
          </span>
        ))}
      </div>

      <div className="min-w-0 flex-1">
        <div className="relative" style={{ height: PLOT_HEIGHT }}>
          {ticks.map((t) => (
            <div
              key={t}
              className={t === 0 ? 'bg-border absolute inset-x-0 h-px' : 'bg-border/60 absolute inset-x-0 h-px'}
              style={{ top: PLOT_HEIGHT - (t / top) * PLOT_HEIGHT }}
            />
          ))}
          <div className="absolute inset-0 flex items-end">
            {daily.map((d, i) => (
              <div
                key={d.date}
                className="relative flex h-full flex-1 items-end justify-center px-[3px]"
                onMouseEnter={() => setHover(i)}
                onMouseLeave={() => setHover(null)}
              >
                {hover === i && <div className="bg-muted absolute inset-0 rounded-sm" />}
                {/* column-reverse: 첫 계열(성공)이 바닥에 붙는다. 조각 사이 2px 틈 */}
                <div className="relative flex w-full max-w-7 flex-col-reverse gap-[2px]">
                  {SERIES.filter((s) => d[s.key] > 0).map((s, index, shown) => (
                    <div
                      key={s.key}
                      className={index === shown.length - 1 ? 'rounded-t-[4px]' : undefined}
                      style={{ height: Math.max(2, (d[s.key] / top) * PLOT_HEIGHT - 2), background: s.color }}
                    />
                  ))}
                </div>
                {hover === i && <Tooltip day={d} alignRight={i > daily.length / 2} />}
              </div>
            ))}
          </div>
        </div>
        <div className="text-muted-foreground mt-1.5 flex text-[11px] tabular-nums">
          {daily.map((d, i) => (
            <span key={d.date} className="flex-1 text-center">
              {(daily.length - 1 - i) % labelEvery === 0 ? shortDate(d.date) : ''}
            </span>
          ))}
        </div>
      </div>
    </div>
  )
}

function Tooltip({ day, alignRight }: { day: DailyCount; alignRight: boolean }) {
  return (
    <div
      className={`bg-popover text-popover-foreground pointer-events-none absolute top-2 z-10 w-36 rounded-md border px-3 py-2 text-xs shadow-md ${
        alignRight ? 'right-full mr-1' : 'left-full ml-1'
      }`}
    >
      <p className="mb-1 font-medium">{day.date}</p>
      {[...SERIES].reverse().map((s) => (
        <p key={s.key} className="flex items-center gap-1.5">
          <Swatch color={s.color} />
          <span className="text-muted-foreground flex-1">{s.label}</span>
          <span className="tabular-nums">{day[s.key].toLocaleString('ko-KR')}</span>
        </p>
      ))}
      <p className="mt-1 flex border-t pt-1">
        <span className="text-muted-foreground flex-1">합계</span>
        <span className="font-medium tabular-nums">{day.total.toLocaleString('ko-KR')}</span>
      </p>
    </div>
  )
}

/** 차트와 같은 값을 표로 (색 없이 읽을 수 있게) */
export function DailyTable({ daily }: { daily: DailyCount[] }) {
  return (
    <div className="max-h-64 overflow-y-auto rounded-md border">
      <Table>
        <TableHeader className="bg-card sticky top-0">
          <TableRow>
            <TableHead className="pl-4">날짜</TableHead>
            {SERIES.map((s) => (
              <TableHead key={s.key} className="text-right">
                {s.label}
              </TableHead>
            ))}
            <TableHead className="pr-4 text-right">합계</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {[...daily].reverse().map((d) => (
            <TableRow key={d.date}>
              <TableCell className="pl-4 tabular-nums">{d.date}</TableCell>
              {SERIES.map((s) => (
                <TableCell key={s.key} className="text-right tabular-nums">
                  {d[s.key].toLocaleString('ko-KR')}
                </TableCell>
              ))}
              <TableCell className="pr-4 text-right font-medium tabular-nums">{d.total.toLocaleString('ko-KR')}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
