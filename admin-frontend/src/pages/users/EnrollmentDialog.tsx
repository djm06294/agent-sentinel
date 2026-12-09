import { useQueryClient } from '@tanstack/react-query'
import { Check, Copy, KeyRound } from 'lucide-react'
import { useRef, useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, errorMessage, type AgentUser, type EnrollmentIssued } from '@/lib/api'
import { keys } from '@/lib/queries'
import { formatKst } from '@/lib/utils'

/** 토큰 사용 기간 (일). 서버 기본 90일, 최대 365일 */
const DAY_OPTIONS = [30, 90, 180, 365]

/**
 * 등록 문자열 발급: 관리자가 만들고 사용자에게 전한다. 값은 이 창에서 한 번만 보인다.
 * 사용자가 에이전트로 등록하면 토큰이 발급되고 이전 토큰은 무효가 된다.
 */
export function EnrollmentDialog({ user, onOpenChange }: { user: AgentUser | null; onOpenChange: (open: boolean) => void }) {
  const client = useQueryClient()
  const [days, setDays] = useState('90')
  const [issued, setIssued] = useState<EnrollmentIssued | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const textRef = useRef<HTMLTextAreaElement>(null)

  const close = (open: boolean) => {
    if (open) return
    setIssued(null)
    setCopied(false)
    setDays('90')
    onOpenChange(false)
  }

  const issue = async () => {
    if (!user) return
    setBusy(true)
    try {
      setIssued(await api.users.issueEnrollment(user.id, Number(days)))
      await client.invalidateQueries({ queryKey: keys.users })
    } catch (error) {
      toast.error(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }

  const copy = async () => {
    if (!issued) return
    try {
      await navigator.clipboard.writeText(issued.enrollment)
      setCopied(true)
      return
    } catch {
      // 클립보드 권한이 없으면 글을 선택해서 복사한다
    }
    const box = textRef.current
    box?.focus()
    box?.select()
    if (box && document.execCommand('copy')) setCopied(true)
    else toast.error('복사하지 못했습니다. 문자열을 직접 선택해 복사하세요.')
  }

  return (
    <Dialog open={user !== null} onOpenChange={close}>
      <DialogContent className="sm:max-w-lg">
        {user && (
          <>
            <DialogHeader>
              <DialogTitle>등록 문자열 발급</DialogTitle>
              <DialogDescription>
                {user.name}(<span className="font-mono">{user.id}</span>)님이 에이전트에 붙여 넣으면 접속 토큰이 발급됩니다.
              </DialogDescription>
            </DialogHeader>

            {issued ? (
              <div className="space-y-3 text-sm">
                <textarea
                  ref={textRef}
                  readOnly
                  aria-label="등록 문자열"
                  value={issued.enrollment}
                  onFocus={(e) => e.currentTarget.select()}
                  className="bg-muted/40 h-24 w-full resize-none rounded-md border px-3 py-2 font-mono text-xs break-all"
                />
                <ul className="text-muted-foreground space-y-1 text-xs">
                  <li>
                    · <span className="text-foreground tabular-nums">{formatKst(issued.code_expires_at)}</span>까지(10분) 한
                    번만 쓸 수 있습니다. 지나면 새로 발급하세요.
                  </li>
                  <li>· 이 창을 닫으면 다시 볼 수 없습니다. 사용자에게 바로 전하세요.</li>
                  <li>· 등록하면 토큰은 {issued.token_expires_in_days}일 동안 쓸 수 있고, 이전 토큰은 그때 무효가 됩니다.</li>
                </ul>
              </div>
            ) : (
              <div className="space-y-3 text-sm">
                <div className="space-y-1.5">
                  <Label htmlFor="token-days">토큰 사용 기간</Label>
                  <Select value={days} onValueChange={setDays}>
                    <SelectTrigger id="token-days" className="w-40">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {DAY_OPTIONS.map((d) => (
                        <SelectItem key={d} value={String(d)}>
                          {d}일
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <p className="text-muted-foreground text-xs">
                  {user.has_token ? '이미 토큰이 있습니다. 새 문자열로 등록하는 순간 기존 토큰은 쓸 수 없게 됩니다. ' : ''}
                  전에 만든 미사용 등록 문자열은 지금 무효가 됩니다.
                </p>
              </div>
            )}

            <DialogFooter>
              {issued ? (
                <>
                  <Button variant="outline" onClick={() => close(false)}>
                    닫기
                  </Button>
                  <Button onClick={copy}>
                    {copied ? <Check /> : <Copy />} {copied ? '복사됨' : '복사'}
                  </Button>
                </>
              ) : (
                <>
                  <Button variant="outline" onClick={() => close(false)}>
                    취소
                  </Button>
                  <Button onClick={issue} disabled={busy}>
                    <KeyRound /> 발급
                  </Button>
                </>
              )}
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
