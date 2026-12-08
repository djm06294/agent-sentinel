import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useState } from 'react'

import { Mono, PageHeader, TableState } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { STATUS_LABEL, evidence, type Alert, type AlertStatus } from '@/lib/alerts'
import { useAgents, useAlerts, useUsers } from '@/lib/queries'
import { formatKst, formatKstTime } from '@/lib/utils'
import { AlertDetailDialog } from '@/pages/alerts/AlertDetailDialog'
import { RuleBadge, StatusBadge } from '@/pages/alerts/AlertBadges'
import { ReviewButtons } from '@/pages/alerts/ReviewButtons'

const PAGE_SIZE = 50
type StatusFilter = AlertStatus | 'all'

export function AlertsPage() {
  const [status, setStatus] = useState<StatusFilter>('open')
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<Alert | null>(null)

  const alerts = useAlerts({ status: status === 'all' ? undefined : status, limit: PAGE_SIZE, offset })
  // 이름은 관리자 백엔드에서 가져온다. 연결되지 않으면 ID를 그대로 보여준다.
  const users = useUsers().data ?? []
  const agents = useAgents().data ?? []
  const subject = (a: Alert) => ({
    user: users.find((u) => u.id === a.user_id)?.name ?? a.user_id,
    agent: agents.find((g) => g.id === a.agent_id)?.name ?? a.agent_id,
  })

  const rows = alerts.data?.data ?? []
  const total = alerts.data?.meta.total ?? 0

  const changeStatus = (value: string) => {
    setStatus(value as StatusFilter)
    setOffset(0)
  }

  return (
    <>
      <PageHeader
        title="이상 알림"
        description="정책상 허용된 뒤의 행동 중 평소와 다른 수상한 행동입니다. 확인하고 정상·이상으로 판정하세요."
        actions={
          <Select value={status} onValueChange={changeStatus}>
            <SelectTrigger className="w-32" aria-label="상태 필터">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(['open', 'suspicious', 'normal'] as const).map((s) => (
                <SelectItem key={s} value={s}>
                  {STATUS_LABEL[s]}
                </SelectItem>
              ))}
              <SelectItem value="all">전체</SelectItem>
            </SelectContent>
          </Select>
        }
      />

      <div className="space-y-4 p-8">
        <ul className="bg-card text-muted-foreground grid gap-1 rounded-lg border px-5 py-3 text-xs sm:grid-cols-3">
          <li>
            <strong className="text-foreground">평소와 비교</strong> · 사용자·에이전트마다 지난 14일 행동과 비교
          </li>
          <li>
            <strong className="text-foreground">정상 판정</strong> · 그 행동을 평소 행동으로 학습
          </li>
          <li>
            <strong className="text-foreground">막으려면</strong> · 사용자·에이전트 화면에서 비활성화
          </li>
        </ul>

        <div className="bg-card rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="pl-5">탐지 구간</TableHead>
                <TableHead>항목</TableHead>
                <TableHead>사용자 · 에이전트</TableHead>
                <TableHead>판단 근거</TableHead>
                <TableHead>상태</TableHead>
                <TableHead className="w-36 pr-5 text-right">판정</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableState
                colSpan={6}
                isLoading={alerts.isLoading}
                error={alerts.error}
                isEmpty={rows.length === 0}
                empty={status === 'open' ? '판정할 알림이 없습니다.' : '알림이 없습니다.'}
              />
              {rows.map((a) => {
                const names = subject(a)
                return (
                  <TableRow key={a.alert_id} className="cursor-pointer" onClick={() => setSelected(a)}>
                    <TableCell className="pl-5 tabular-nums">
                      {formatKst(a.window_start)} – {formatKstTime(a.window_end)}
                    </TableCell>
                    <TableCell>
                      <RuleBadge rule={a.rule_id} />
                    </TableCell>
                    <TableCell>
                      {names.user}
                      <span className="text-muted-foreground"> · </span>
                      {names.agent === a.agent_id ? <Mono>{a.agent_id}</Mono> : names.agent}
                    </TableCell>
                    <TableCell className="max-w-md whitespace-normal">
                      {evidence(a)}
                      {a.baseline.type === 'model' && a.baseline.reason && (
                        <p className="text-muted-foreground text-xs">{a.baseline.reason}</p>
                      )}
                      {a.baseline.type === 'fixed' && (
                        <span className="text-muted-foreground ml-1 text-xs">(기록 부족)</span>
                      )}
                    </TableCell>
                    <TableCell>
                      <StatusBadge status={a.status} />
                    </TableCell>
                    <TableCell className="pr-5 text-right" onClick={(e) => e.stopPropagation()}>
                      <div className="flex justify-end">
                        <ReviewButtons alert={a} size="xs" />
                      </div>
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </div>

        {total > PAGE_SIZE && (
          <div className="text-muted-foreground flex items-center justify-end gap-3 text-sm">
            <span className="tabular-nums">
              {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} / {total}
            </span>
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
          </div>
        )}
      </div>

      <AlertDetailDialog alert={selected} subject={subject} onOpenChange={(open) => !open && setSelected(null)} />
    </>
  )
}
