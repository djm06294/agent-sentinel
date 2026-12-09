import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'

import { PageHeader } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { errorMessage } from '@/lib/api'
import { useAgents, useStats, useUsers } from '@/lib/queries'
import { STAT_PERIODS, percent, type SubjectCount } from '@/lib/stats'
import { cn } from '@/lib/utils'
import { DailyChart, DailyTable, Legend } from '@/pages/dashboard/DailyChart'

const number = (value: number) => value.toLocaleString('ko-KR')

function Tile({ label, value, detail, to }: { label: string; value: ReactNode; detail?: ReactNode; to?: string }) {
  const body = (
    <>
      <p className="text-muted-foreground text-sm">{label}</p>
      <p className="mt-1 text-3xl font-semibold tracking-tight tabular-nums">{value}</p>
      {detail && <p className="text-muted-foreground mt-1 text-xs">{detail}</p>}
    </>
  )
  const style = 'bg-card block rounded-lg border px-5 py-4'
  return to ? (
    <Link to={to} className={cn(style, 'hover:border-foreground/30 transition-colors')}>
      {body}
    </Link>
  ) : (
    <div className={style}>{body}</div>
  )
}

/** 호출이 많은 사용자·에이전트. 막대 길이는 1위 대비 호출 수 */
function TopList({ title, rows, name }: { title: string; rows: SubjectCount[]; name: (id: string) => string }) {
  const max = rows[0]?.total ?? 0
  return (
    <section className="bg-card rounded-lg border px-5 py-4">
      <h2 className="mb-3 text-sm font-medium">{title}</h2>
      {rows.length === 0 ? (
        <p className="text-muted-foreground py-6 text-center text-sm">기록이 없습니다.</p>
      ) : (
        <ul className="space-y-2.5">
          {rows.map((r) => (
            <li key={r.id} className="text-sm">
              <div className="flex items-baseline gap-2">
                <span className="min-w-0 flex-1 truncate">{name(r.id)}</span>
                <span className="font-medium tabular-nums">{number(r.total)}</span>
              </div>
              <div className="bg-muted mt-1 h-1.5 overflow-hidden rounded-full">
                <div className="h-full rounded-full bg-[#2f6fd1]" style={{ width: `${(r.total / max) * 100}%` }} />
              </div>
              {(r.failure > 0 || r.denied > 0) && (
                <p className="text-muted-foreground mt-0.5 text-xs tabular-nums">
                  실패 {number(r.failure)} · 차단 {number(r.denied)}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export function DashboardPage() {
  const [days, setDays] = useState(14)
  const [asTable, setAsTable] = useState(false)
  const stats = useStats(days)
  // 이름은 관리자 백엔드에서 가져온다. 연결되지 않으면 ID를 그대로 보여준다.
  const users = useUsers().data ?? []
  const agents = useAgents().data ?? []

  const data = stats.data
  const today = data?.today
  const periodTotal = data?.daily.reduce((sum, d) => sum + d.total, 0) ?? 0
  const deniedRate = today ? percent(today.denied, today.total) : null

  return (
    <>
      <PageHeader
        title="대시보드"
        description="에이전트 호출과 허용·차단, 이상 알림을 한눈에 봅니다. 날짜는 한국 시각 기준입니다."
        actions={
          <Select value={String(days)} onValueChange={(value) => setDays(Number(value))}>
            <SelectTrigger className="w-32" aria-label="기간">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {STAT_PERIODS.map((p) => (
                <SelectItem key={p.days} value={String(p.days)}>
                  {p.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        }
      />

      <div className="space-y-4 p-8">
        {stats.error && !data && (
          <p className="bg-card text-deny rounded-lg border px-5 py-8 text-center text-sm">{errorMessage(stats.error)}</p>
        )}
        {stats.isLoading && <p className="text-muted-foreground py-8 text-center text-sm">불러오는 중…</p>}

        {data && today && (
          <>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <Tile
                label="오늘 호출"
                value={number(today.total)}
                detail={`성공 ${number(today.success)} · 실패 ${number(today.failure)} · 차단 ${number(today.denied)}`}
                to="/logs"
              />
              <Tile
                label="오늘 차단 비율"
                value={deniedRate === null ? '—' : `${deniedRate}%`}
                detail={today.total === 0 ? '오늘 호출 없음' : `${number(today.total)}건 중 ${number(today.denied)}건 차단`}
              />
              <Tile
                label="판정할 이상 알림"
                value={number(data.open_alerts)}
                detail={data.open_alerts > 0 ? '확인하러 가기 →' : '모두 판정함'}
                to="/alerts"
              />
              <Tile label="오늘 새 알림" value={number(data.alerts_today)} to="/alerts" />
            </div>

            <section className="bg-card rounded-lg border px-5 py-4">
              <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2">
                <div className="flex-1">
                  <h2 className="text-sm font-medium">날짜별 호출</h2>
                  <p className="text-muted-foreground text-xs">
                    {STAT_PERIODS.find((p) => p.days === days)?.label} · 모두 {number(periodTotal)}건
                  </p>
                </div>
                <Legend />
                <Button variant="outline" size="sm" onClick={() => setAsTable(!asTable)}>
                  {asTable ? '차트로 보기' : '표로 보기'}
                </Button>
              </div>
              {asTable ? <DailyTable daily={data.daily} /> : <DailyChart daily={data.daily} />}
            </section>

            <div className="grid gap-4 lg:grid-cols-2">
              <TopList
                title="호출이 많은 사용자"
                rows={data.top_users}
                name={(id) => users.find((u) => u.id === id)?.name ?? id}
              />
              <TopList
                title="호출이 많은 에이전트"
                rows={data.top_agents}
                name={(id) => agents.find((g) => g.id === id)?.name ?? id}
              />
            </div>
          </>
        )}
      </div>
    </>
  )
}
