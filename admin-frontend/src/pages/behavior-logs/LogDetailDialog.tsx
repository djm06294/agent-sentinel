import type { ReactNode } from 'react'

import { Mono } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { ACTION_LABEL, type BehaviorLog } from '@/lib/logs'
import { formatKst } from '@/lib/utils'
import { LogStatusBadge } from '@/pages/behavior-logs/LogBadges'

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-all">{children}</dd>
    </>
  )
}

const count = (value: number | null | undefined, unit: string) =>
  value == null ? '—' : `${value.toLocaleString('ko-KR')}${unit}`

/** 로그 한 건의 모든 필드. SQL 원문과 결과 행은 저장하지 않으므로 없다 */
export function LogDetailDialog({
  log,
  subject,
  onSession,
  onOpenChange,
}: {
  log: BehaviorLog | null
  subject: (log: BehaviorLog) => { user: string; agent: string }
  onSession: (sessionId: string) => void
  onOpenChange: (open: boolean) => void
}) {
  const names = log ? subject(log) : null
  const meta = log?.metadata ?? {}

  return (
    <Dialog open={log !== null} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        {log && names && (
          <>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <LogStatusBadge status={log.status} />
                <Mono>{log.tool_name}</Mono>
                <span className="text-muted-foreground font-normal">· {ACTION_LABEL[log.action] ?? log.action}</span>
              </DialogTitle>
              <DialogDescription>
                {formatKst(log.timestamp, true)} · {names.user} · {names.agent}
              </DialogDescription>
            </DialogHeader>

            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
              <Row label="결과">
                {log.error_code ? <Mono>{log.error_code}</Mono> : '정상 처리'}
              </Row>
              <Row label="소요 시간">{log.duration_ms.toLocaleString('ko-KR')}ms</Row>
              <Row label="대상">
                <Mono>{log.resource}</Mono>
              </Row>
              <Row label="테이블">
                {meta.tables?.length ? <Mono>{meta.tables.join(', ')}</Mono> : '—'}
                {meta.table_count != null && meta.table_count > (meta.tables?.length ?? 0) && (
                  <span className="text-muted-foreground"> (전체 {meta.table_count}개)</span>
                )}
              </Row>
              <Row label="받은 행">{count(meta.result_count, '행')}</Row>
              <Row label="바뀐 행">{count(meta.rows_affected, '행')}</Row>
              <Row label="요청 크기">{count(meta.request_bytes, '바이트')}</Row>
            </dl>

            <dl className="bg-muted/40 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 rounded-md px-4 py-3 text-xs">
              <Row label="세션 · 순번">
                <Mono>{log.session_id}</Mono> · #{log.sequence_no}
              </Row>
              <Row label="사용자 ID">
                <Mono>{log.user_id}</Mono>
              </Row>
              <Row label="에이전트 ID">
                <Mono>{log.agent_id}</Mono>
              </Row>
              <Row label="요청 ID">
                <Mono>{log.request_id}</Mono>
              </Row>
              <Row label="로그 ID">
                <Mono>{log.log_id}</Mono>
              </Row>
              <Row label="받은 시각">{formatKst(log.received_at)}</Row>
            </dl>

            <div className="flex justify-end">
              <Button variant="outline" size="sm" onClick={() => onSession(log.session_id)}>
                이 세션의 로그만 보기
              </Button>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
