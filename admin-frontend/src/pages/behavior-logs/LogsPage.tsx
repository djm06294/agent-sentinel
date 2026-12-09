import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import { useState } from 'react'

import { Mono, PageHeader, TableState } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { ACTION_LABEL, DENIAL_LABEL, LOG_STATUS_LABEL, PERIODS, periodStart, rowsSummary, type BehaviorLog, type LogStatus, type Period } from '@/lib/logs'
import { useAgents, useLogs, useUsers } from '@/lib/queries'
import { formatKst } from '@/lib/utils'
import { LogDetailDialog } from '@/pages/behavior-logs/LogDetailDialog'
import { LogStatusBadge } from '@/pages/behavior-logs/LogBadges'

const PAGE_SIZE = 50
const ALL = 'all'

interface Filters {
  period: Period
  /** 기간을 고른 시각에 정한 시작점. 30초 갱신 중에 바뀌지 않게 따로 둔다 */
  from?: string
  status: LogStatus | typeof ALL
  user: string
  agent: string
  session?: string
}

const initial = (): Filters => ({ period: '24h', from: periodStart('24h'), status: ALL, user: ALL, agent: ALL })

export function LogsPage() {
  const [filters, setFilters] = useState<Filters>(initial)
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<BehaviorLog | null>(null)

  const logs = useLogs({
    from: filters.from,
    status: filters.status === ALL ? undefined : filters.status,
    user_id: filters.user === ALL ? undefined : filters.user,
    agent_id: filters.agent === ALL ? undefined : filters.agent,
    session_id: filters.session,
    limit: PAGE_SIZE,
    offset,
  })
  // 이름은 관리자 백엔드에서 가져온다. 연결되지 않으면 ID를 그대로 보여준다.
  const users = useUsers().data ?? []
  const agents = useAgents().data ?? []
  const subject = (log: BehaviorLog) => ({
    user: users.find((u) => u.id === log.user_id)?.name ?? log.user_id,
    agent: agents.find((g) => g.id === log.agent_id)?.name ?? log.agent_id,
  })

  const rows = logs.data?.data ?? []
  const total = logs.data?.meta.total ?? 0

  const update = (changes: Partial<Filters>) => {
    setFilters((current) => ({ ...current, ...changes }))
    setOffset(0)
  }
  const showSession = (session: string) => {
    // 세션 하나는 기간과 상관없이 처음부터 끝까지 본다
    update({ session, period: ALL, from: undefined, status: ALL })
    setSelected(null)
  }

  return (
    <>
      <PageHeader
        title="행동 로그"
        description="에이전트가 MCP로 실행한 도구 호출 기록입니다. SQL 원문과 조회 결과는 저장하지 않습니다."
      />

      <div className="space-y-4 p-8">
        <div className="flex flex-wrap items-center gap-2">
          <Select
            value={filters.period}
            onValueChange={(value) => update({ period: value as Period, from: periodStart(value as Period) })}
          >
            <SelectTrigger className="w-32" aria-label="기간">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PERIODS.map((p) => (
                <SelectItem key={p.value} value={p.value}>
                  {p.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={filters.user} onValueChange={(user) => update({ user })}>
            <SelectTrigger className="w-36" aria-label="사용자">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>모든 사용자</SelectItem>
              {users.map((u) => (
                <SelectItem key={u.id} value={u.id}>
                  {u.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={filters.agent} onValueChange={(agent) => update({ agent })}>
            <SelectTrigger className="w-36" aria-label="에이전트">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>모든 에이전트</SelectItem>
              {agents.map((g) => (
                <SelectItem key={g.id} value={g.id}>
                  {g.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={filters.status} onValueChange={(status) => update({ status: status as Filters['status'] })}>
            <SelectTrigger className="w-28" aria-label="결과">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>모든 결과</SelectItem>
              {(['success', 'failure', 'denied'] as const).map((s) => (
                <SelectItem key={s} value={s}>
                  {LOG_STATUS_LABEL[s]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        {filters.session && (
          <div className="bg-card flex items-center gap-2 rounded-lg border px-4 py-2 text-sm">
            <span className="text-muted-foreground">세션</span>
            <Mono>{filters.session}</Mono>
            <span className="text-muted-foreground">의 로그만 보는 중</span>
            <Button
              variant="ghost"
              size="icon-sm"
              className="ml-auto"
              aria-label="세션 필터 해제"
              onClick={() => update({ session: undefined })}
            >
              <X />
            </Button>
          </div>
        )}

        <div className="bg-card rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="pl-5">시각</TableHead>
                <TableHead>사용자 · 에이전트</TableHead>
                <TableHead>도구 · 동작</TableHead>
                <TableHead>테이블</TableHead>
                <TableHead>결과</TableHead>
                <TableHead>행 수</TableHead>
                <TableHead className="pr-5 text-right">소요(ms)</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableState
                colSpan={7}
                isLoading={logs.isLoading}
                error={logs.error}
                isEmpty={rows.length === 0}
                empty="조건에 맞는 로그가 없습니다."
              />
              {rows.map((log) => {
                const names = subject(log)
                const tables = log.metadata.tables ?? []
                return (
                  <TableRow key={log.log_id} className="cursor-pointer" onClick={() => setSelected(log)}>
                    <TableCell className="pl-5 tabular-nums">{formatKst(log.timestamp, true)}</TableCell>
                    <TableCell>
                      {names.user}
                      <span className="text-muted-foreground"> · </span>
                      {names.agent === log.agent_id ? <Mono>{log.agent_id}</Mono> : names.agent}
                    </TableCell>
                    <TableCell>
                      <Mono>{log.tool_name}</Mono>
                      <span className="text-muted-foreground"> · {ACTION_LABEL[log.action] ?? log.action}</span>
                    </TableCell>
                    <TableCell className="max-w-48 truncate">
                      {tables.length ? <Mono>{tables.join(', ')}</Mono> : <span className="text-muted-foreground">—</span>}
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-1.5">
                        <LogStatusBadge status={log.status} />
                        {log.error_code && (
                          <span className="text-muted-foreground font-mono text-xs" title={DENIAL_LABEL[log.error_code]}>{log.error_code}</span>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="text-muted-foreground tabular-nums">{rowsSummary(log.metadata)}</TableCell>
                    <TableCell className="pr-5 text-right tabular-nums">
                      {log.duration_ms.toLocaleString('ko-KR')}
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </div>

        <div className="text-muted-foreground flex items-center justify-end gap-3 text-sm">
          <span className="tabular-nums">
            {total === 0 ? '0건' : `${offset + 1}–${Math.min(offset + PAGE_SIZE, total)} / ${total.toLocaleString('ko-KR')}건`}
          </span>
          {total > PAGE_SIZE && (
            <>
              <Button
                variant="outline"
                size="icon-sm"
                aria-label="이전"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              >
                <ChevronLeft />
              </Button>
              <Button
                variant="outline"
                size="icon-sm"
                aria-label="다음"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset(offset + PAGE_SIZE)}
              >
                <ChevronRight />
              </Button>
            </>
          )}
        </div>
      </div>

      <LogDetailDialog
        log={selected}
        subject={subject}
        onSession={showSession}
        onOpenChange={(open) => !open && setSelected(null)}
      />
    </>
  )
}
