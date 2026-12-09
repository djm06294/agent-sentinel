/**
 * 등록 문자열 발급 창. curl로 POST /api/agent-users/{id}/enrollment 하던 일을 화면에서 한다.
 * 1단계: 토큰 기간을 정하고 확인 → 2단계: 등록 문자열(이 창에서만 보임)과 남은 시간을 보여 준다.
 */
import { useQueryClient } from '@tanstack/react-query'
import { Check, Copy } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

import { FieldError } from '@/components/common'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  api,
  errorMessage,
  TOKEN_DAYS_DEFAULT,
  TOKEN_DAYS_MAX,
  type AgentUser,
  type EnrollmentIssued,
} from '@/lib/api'
import { keys } from '@/lib/queries'
import { formatKst, remainingLabel } from '@/lib/utils'

export function EnrollmentDialog({ user, onClose }: { user: AgentUser | null; onClose: () => void }) {
  const client = useQueryClient()
  const [days, setDays] = useState(String(TOKEN_DAYS_DEFAULT))
  const [issued, setIssued] = useState<EnrollmentIssued | null>(null)
  const [pending, setPending] = useState(false)
  const [copied, setCopied] = useState(false)
  const [now, setNow] = useState(() => Date.now())

  // 창을 열 때마다 처음 상태로
  useEffect(() => {
    if (user) {
      setDays(String(TOKEN_DAYS_DEFAULT))
      setIssued(null)
      setCopied(false)
    }
  }, [user])

  // 발급 뒤 남은 시간 표시
  useEffect(() => {
    if (!issued) return
    setNow(Date.now())
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [issued])

  const dayCount = Number(days)
  const daysError =
    Number.isInteger(dayCount) && dayCount >= 1 && dayCount <= TOKEN_DAYS_MAX
      ? undefined
      : `1~${TOKEN_DAYS_MAX} 사이의 정수로 입력하세요.`
  const remaining = issued ? remainingLabel(issued.code_expires_at, now) : null

  const issue = async () => {
    if (!user || daysError) return
    setPending(true)
    try {
      setIssued(await api.users.issueEnrollment(user.id, dayCount))
    } catch (error) {
      toast.error(errorMessage(error))
    } finally {
      setPending(false)
    }
  }

  const copy = async () => {
    if (!issued) return
    let ok = false
    try {
      await navigator.clipboard.writeText(issued.enrollment)
      ok = true
    } catch {
      // 클립보드 API가 막힌 환경(권한·내장 브라우저)에서는 입력란을 선택해 복사한다
      const input = document.getElementById('enrollment-value') as HTMLInputElement | null
      input?.select()
      ok = !!input && document.execCommand('copy')
    }
    if (ok) {
      setCopied(true)
      toast.success('등록 문자열을 복사했습니다.')
    } else {
      toast.error('복사하지 못했습니다. 선택된 문자열을 Ctrl+C로 복사하세요.')
    }
  }

  const close = () => {
    // 등록 문자열이 쓰이면 토큰 상태가 바뀌므로 목록을 다시 받아 둔다
    if (issued) void client.invalidateQueries({ queryKey: keys.users })
    onClose()
  }

  return (
    <Dialog open={user !== null} onOpenChange={(open) => !open && close()}>
      <DialogContent
        className="sm:max-w-lg"
        // 발급된 문자열은 다시 볼 수 없으므로 바깥 클릭으로 실수로 닫히지 않게 한다
        onInteractOutside={(e) => issued && e.preventDefault()}
      >
        <DialogHeader>
          <DialogTitle>등록 문자열 발급</DialogTitle>
          <DialogDescription>
            {user && (
              <>
                {user.name} (<span className="font-mono">{user.id}</span>)
              </>
            )}
          </DialogDescription>
        </DialogHeader>

        {!issued ? (
          <div className="grid gap-4 text-sm">
            <ul className="text-muted-foreground list-disc space-y-1 pl-5">
              <li>등록 문자열은 10분 동안 한 번만 쓸 수 있습니다.</li>
              <li>
                사용자가 이 문자열로 등록하는 순간 새 토큰이 발급되고,{' '}
                <strong className="text-foreground">기존 토큰은 다른 PC 것까지 모두 무효</strong>가 됩니다.
              </li>
              <li>이전에 만들고 아직 쓰지 않은 등록 문자열은 지금 바로 무효가 됩니다.</li>
            </ul>
            <div className="grid gap-1.5">
              <Label htmlFor="token-days">토큰 유효기간 (일)</Label>
              <Input
                id="token-days"
                type="number"
                min={1}
                max={TOKEN_DAYS_MAX}
                value={days}
                onChange={(e) => setDays(e.target.value)}
                aria-invalid={!!daysError}
                className="w-32"
              />
              {daysError ? (
                <FieldError message={daysError} />
              ) : (
                <p className="text-muted-foreground text-xs">등록한 날부터 계산합니다. 최대 {TOKEN_DAYS_MAX}일.</p>
              )}
            </div>
          </div>
        ) : (
          <div className="grid gap-4 text-sm">
            <div className="grid gap-1.5">
              <Label htmlFor="enrollment-value">등록 문자열</Label>
              <div className="flex gap-2">
                <Input
                  id="enrollment-value"
                  readOnly
                  value={issued.enrollment}
                  className="font-mono text-xs"
                  onFocus={(e) => e.currentTarget.select()}
                />
                <Button type="button" variant="outline" onClick={copy} aria-label="등록 문자열 복사">
                  {copied ? <Check /> : <Copy />} 복사
                </Button>
              </div>
            </div>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
              <dt className="text-muted-foreground">사용 기한</dt>
              <dd className="tabular-nums">
                {formatKst(issued.code_expires_at, true)}{' '}
                {remaining ? (
                  <span className="text-muted-foreground">({remaining} 남음)</span>
                ) : (
                  <span className="text-deny font-medium">(만료됨 — 다시 발급하세요)</span>
                )}
              </dd>
              <dt className="text-muted-foreground">토큰 유효기간</dt>
              <dd>등록한 날부터 {issued.token_expires_in_days}일</dd>
            </dl>
            <p className="text-muted-foreground bg-muted rounded-md px-3 py-2 text-xs leading-relaxed">
              사용자에게 이 문자열을 전하고, 에이전트에게 “이 등록 문자열로 <span className="font-mono">sentinel_enroll</span>
              을 실행해 줘”라고 요청하게 하세요. 이 창을 닫으면 문자열을 다시 볼 수 없습니다.
            </p>
          </div>
        )}

        <DialogFooter>
          {!issued ? (
            <>
              <Button variant="outline" type="button" onClick={close}>
                취소
              </Button>
              <Button type="button" onClick={issue} disabled={pending || !!daysError}>
                {pending ? '발급 중…' : '발급'}
              </Button>
            </>
          ) : (
            <>
              {!remaining && (
                <Button variant="outline" type="button" onClick={() => setIssued(null)}>
                  다시 발급
                </Button>
              )}
              <Button type="button" onClick={close}>
                닫기
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
