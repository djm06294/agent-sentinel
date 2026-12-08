import { Mono } from '@/components/common'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { errorMessage } from '@/lib/api'
import { RULES, SEVERITY_LABEL, evidence, type Alert } from '@/lib/alerts'
import { useAlert } from '@/lib/queries'
import { formatKst, formatKstTime } from '@/lib/utils'
import { RuleBadge, StatusBadge } from '@/pages/alerts/AlertBadges'
import { ReviewButtons } from '@/pages/alerts/ReviewButtons'

const RESULT_LABEL: Record<string, string> = { success: '성공', failure: '실패' }

/** 알림 상세: 판단 근거와 이 알림이 센 로그 (최대 100건) */
export function AlertDetailDialog({
  alert,
  subject,
  onOpenChange,
}: {
  alert: Alert | null
  subject: (alert: Alert) => { user: string; agent: string }
  onOpenChange: (open: boolean) => void
}) {
  const detail = useAlert(alert?.alert_id ?? null)
  const current = detail.data ?? alert
  const events = detail.data?.events ?? []
  const names = current ? subject(current) : null

  return (
    <Dialog open={alert !== null} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-3xl">
        {current && names && (
          <>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <RuleBadge rule={current.rule_id} />
                {evidence(current)}
              </DialogTitle>
              <DialogDescription>{RULES[current.rule_id].description}</DialogDescription>
            </DialogHeader>

            <dl className="bg-muted/40 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 rounded-md px-4 py-3 text-sm sm:grid-cols-[auto_1fr_auto_1fr]">
              <dt className="text-muted-foreground">사용자</dt>
              <dd>{names.user}</dd>
              <dt className="text-muted-foreground">에이전트</dt>
              <dd>{names.agent}</dd>
              <dt className="text-muted-foreground">탐지 구간</dt>
              <dd className="tabular-nums">
                {formatKst(current.window_start)} – {formatKstTime(current.window_end)}
              </dd>
              <dt className="text-muted-foreground">상태</dt>
              <dd>
                <StatusBadge status={current.status} />
              </dd>
              <dt className="text-muted-foreground">기준 기간</dt>
              <dd className="tabular-nums sm:col-span-3">
                {current.baseline.period_start} ~ {current.baseline.period_end} · 활동한 날 {current.baseline.active_days}일 ·
                활동 구간 {current.baseline.active_windows}개
                {current.baseline.type === 'fixed' && ' (기록이 부족해 고정 기준 사용)'}
              </dd>
            </dl>

            {current.rule_id === 'BEHAVIOR_ANOMALY' && (
              <div className="space-y-2 rounded-md border px-4 py-3 text-sm">
                <p>{current.baseline.reason}</p>
                {!!current.baseline.differences?.length && (
                  <ul className="space-y-1">
                    {current.baseline.differences.map((d, i) => (
                      <li key={i}>
                        <strong>{d.aspect}</strong>
                        <span className="text-muted-foreground">
                          {' '}
                          · {current.baseline.type === 'model' ? '평소 ' : ''}
                          {d.usual} → 이번 {d.current}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                <p className="text-muted-foreground text-xs">
                  확인 우선순위 {SEVERITY_LABEL[current.baseline.severity ?? 'low']}
                  {current.baseline.type === 'model' && (
                    <>
                      {' '}
                      · 벗어남 점수 {current.baseline.score} (알림 기준 {current.baseline.threshold}) · 모델{' '}
                      {current.baseline.model}
                      {current.baseline.features === 'sql' ? ' (SQL 특징 포함)' : ' (기본 특징)'}
                    </>
                  )}
                </p>
              </div>
            )}

            <div className="max-h-80 overflow-y-auto rounded-md border">
              <Table>
                <TableHeader className="bg-card sticky top-0">
                  <TableRow>
                    <TableHead className="pl-4">시각</TableHead>
                    <TableHead>도구</TableHead>
                    <TableHead>결과</TableHead>
                    <TableHead>오류 코드</TableHead>
                    <TableHead className="text-right">소요(ms)</TableHead>
                    <TableHead className="pr-4">세션 · 순번</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {detail.isLoading && (
                    <TableRow>
                      <TableCell colSpan={6} className="text-muted-foreground h-16 text-center">
                        불러오는 중…
                      </TableCell>
                    </TableRow>
                  )}
                  {detail.error && (
                    <TableRow>
                      <TableCell colSpan={6} className="text-deny h-16 text-center">
                        {errorMessage(detail.error)}
                      </TableCell>
                    </TableRow>
                  )}
                  {events.map((e) => (
                    <TableRow key={e.log_id}>
                      <TableCell className="pl-4 tabular-nums">{formatKstTime(e.timestamp, true)}</TableCell>
                      <TableCell>
                        <Mono>{e.tool_name}</Mono>
                      </TableCell>
                      <TableCell className={e.status === 'failure' ? 'text-deny' : undefined}>
                        {RESULT_LABEL[e.status] ?? e.status}
                      </TableCell>
                      <TableCell>{e.error_code ? <Mono>{e.error_code}</Mono> : '—'}</TableCell>
                      <TableCell className="text-right tabular-nums">{e.duration_ms}</TableCell>
                      <TableCell className="text-muted-foreground pr-4 text-xs">
                        <Mono>{e.session_id.slice(0, 8)}</Mono> · #{e.sequence_no}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            {current.event_count > events.length && events.length > 0 && (
              <p className="text-muted-foreground -mt-2 text-xs">
                {current.event_count}건 중 앞의 {events.length}건만 표시합니다.
              </p>
            )}

            <DialogFooter className="items-center sm:justify-between">
              <p className="text-muted-foreground text-xs">
                정상으로 판정하면 이 행동은 평소 행동에 들어가고, 이상으로 판정하면 계속 제외됩니다.
              </p>
              <ReviewButtons alert={current} />
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
