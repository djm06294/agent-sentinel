/**
 * 사용자 화면 (/me). 본인 정보, 승인·정책 진행 상태, 토큰 상태, 에이전트에서 토큰 쓰는 방법.
 * 토큰 값은 서버에 해시로만 저장되어 다시 보여 줄 수 없다. 상태(발급 여부·만료일)만 보인다.
 */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Circle, Clock, LogOut } from 'lucide-react'
import type { ReactNode } from 'react'
import { Navigate, useNavigate } from 'react-router'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { api, ApiError, errorMessage, type SelfProfile } from '@/lib/api'
import { keys } from '@/lib/queries'
import { cn, formatKst } from '@/lib/utils'
import { StartShell } from '@/pages/start/StartShell'

export function UserHomePage() {
  const navigate = useNavigate()
  const client = useQueryClient()
  // 승인·정책·토큰 상태가 바뀌었는지 가끔 다시 확인한다
  const me = useQuery({ queryKey: keys.self, queryFn: api.self.me, retry: false, refetchInterval: 60_000 })

  if (me.error instanceof ApiError && me.error.code === 'not_authenticated') return <Navigate to="/" replace />

  const logout = async () => {
    await api.self.logout().catch(() => undefined)
    client.removeQueries({ queryKey: keys.self })
    navigate('/')
  }

  return (
    <StartShell
      subtitle="사용자"
      actions={
        <Button variant="ghost" size="sm" className="text-white/80 hover:bg-white/10 hover:text-white" onClick={logout}>
          <LogOut /> 로그아웃
        </Button>
      }
    >
      <div className="grid w-full max-w-2xl gap-5">
        {me.isLoading && <p className="text-muted-foreground text-center text-sm">불러오는 중…</p>}
        {me.error && <p className="text-deny text-center text-sm">{errorMessage(me.error)}</p>}
        {me.data && <Profile me={me.data} />}
      </div>
    </StartShell>
  )
}

function Card({ title, children, className }: { title: string; children: ReactNode; className?: string }) {
  return (
    <section className={cn('bg-card rounded-lg border p-6 shadow-sm', className)}>
      <h2 className="mb-4 font-semibold">{title}</h2>
      {children}
    </section>
  )
}

function Profile({ me }: { me: SelfProfile }) {
  const ready = me.is_active && me.is_approved && me.has_policy
  return (
    <>
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{me.name}님</h1>
        <p className="text-muted-foreground mt-1 text-sm">
          {ready ? '에이전트로 업무 DB를 쓸 수 있습니다. 아래 안내대로 토큰을 등록하세요.' : '아직 업무 DB를 쓸 수 없습니다. 진행 상태를 확인하세요.'}
        </p>
      </div>

      <Card title="진행 상태">
        {!me.is_active ? (
          <p className="text-deny text-sm">관리자가 이 사용자를 비활성화했습니다. 모든 접근이 차단됩니다. 관리자에게 문의하세요.</p>
        ) : (
          <ol className="grid gap-3">
            <Step done title="등록" description="사용자 정보를 등록했습니다." />
            <Step
              done={me.is_approved}
              title="관리자 승인"
              description={me.is_approved ? '관리자가 승인했습니다.' : '관리자가 등록 정보를 확인하고 있습니다.'}
            />
            <Step
              done={me.is_approved && me.has_policy}
              title="접근 정책 설정"
              description={
                me.has_policy ? '접근할 수 있는 정책이 설정되었습니다.' : '관리자가 접근할 수 있는 DB·권한을 정하면 완료됩니다.'
              }
            />
          </ol>
        )}
      </Card>

      <div className="grid gap-5 sm:grid-cols-2">
        <Card title="내 정보">
          <dl className="grid grid-cols-[6rem_1fr] gap-y-2 text-sm">
            <dt className="text-muted-foreground">사용자 ID</dt>
            <dd className="font-mono">{me.id}</dd>
            <dt className="text-muted-foreground">이름</dt>
            <dd>{me.name}</dd>
            <dt className="text-muted-foreground">부서</dt>
            <dd>{me.department ?? '—'}</dd>
            <dt className="text-muted-foreground">에이전트</dt>
            <dd className="flex flex-wrap gap-1">
              {me.agents.length ? me.agents.map((a) => <Badge key={a.id} variant="outline">{a.name}</Badge>) : '—'}
            </dd>
          </dl>
        </Card>

        <Card title="내 토큰">
          <TokenSummary me={me} />
        </Card>
      </div>

      <Card title="에이전트에서 토큰 쓰는 방법">
        <ol className="text-muted-foreground grid list-decimal gap-3 pl-5 text-sm leading-relaxed">
          <li>
            <span className="text-foreground">PC에 Agent Sentinel Gateway를 설치하고 에이전트에 연결합니다.</span> 설치 방법은 관리자가
            안내합니다. 에이전트는 Gateway를 거쳐서만 업무 DB에 접근합니다.
          </li>
          <li>
            <span className="text-foreground">관리자에게 등록 문자열을 받습니다.</span> <code className="font-mono">ENR-</code>로 시작하는
            한 줄이며, <strong>받은 뒤 10분 안에 한 번만</strong> 쓸 수 있습니다.
          </li>
          <li>
            <span className="text-foreground">에이전트에게 등록을 부탁합니다.</span> 예: “이 등록 문자열로 Agent Sentinel에 등록해 줘:
            ENR-…”. 에이전트가 <code className="font-mono">sentinel_enroll</code> 도구로 토큰을 받아 이 PC에만 저장합니다
            (<code className="font-mono">~/.agent-sentinel/token.json</code>). 토큰 값은 대화에 나오지 않습니다.
          </li>
          <li>
            <span className="text-foreground">확인합니다.</span> 에이전트에게 “Agent Sentinel 토큰 상태 알려 줘”라고 하면{' '}
            <code className="font-mono">sentinel_token_status</code> 도구가 누구의 토큰인지, 언제까지인지 알려 줍니다.
          </li>
        </ol>
        <ul className="bg-muted/50 text-muted-foreground mt-4 grid gap-1.5 rounded-md p-4 text-xs leading-relaxed">
          <li>· 토큰은 비밀번호와 같습니다. 토큰 파일을 다른 사람에게 주거나 저장소에 올리지 마세요.</li>
          <li>· 다른 PC에서 다시 등록하면 이전 토큰은 바로 쓸 수 없게 됩니다.</li>
          <li>· 토큰이 만료되면 관리자에게 새 등록 문자열을 받아 같은 방법으로 다시 등록하세요.</li>
          <li>· 에이전트의 모든 DB 요청은 접근 정책으로 검사되고 행동 로그로 남습니다.</li>
        </ul>
      </Card>
    </>
  )
}

function Step({ done, title, description }: { done: boolean; title: string; description: string }) {
  const Icon = done ? CheckCircle2 : title === '관리자 승인' ? Clock : Circle
  return (
    <li className="flex items-start gap-3">
      <Icon className={cn('mt-0.5 size-5 shrink-0', done ? 'text-allow' : 'text-muted-foreground')} />
      <div>
        <p className={cn('text-sm font-medium', !done && 'text-muted-foreground')}>{title}</p>
        <p className="text-muted-foreground text-xs">{description}</p>
      </div>
    </li>
  )
}

function TokenSummary({ me }: { me: SelfProfile }) {
  const { token } = me
  const status =
    token.status === 'active' ? (
      <Badge variant="outline" className="border-allow/40 text-allow">
        사용 중
      </Badge>
    ) : token.status === 'expired' ? (
      <Badge variant="outline" className="border-deny/40 text-deny">
        만료됨
      </Badge>
    ) : (
      <Badge variant="outline">발급 전</Badge>
    )
  return (
    <div className="grid gap-3 text-sm">
      <dl className="grid grid-cols-[6rem_1fr] items-center gap-y-2">
        <dt className="text-muted-foreground">상태</dt>
        <dd>{status}</dd>
        <dt className="text-muted-foreground">만료</dt>
        <dd className="tabular-nums">{token.expires_at ? formatKst(token.expires_at) : '—'}</dd>
      </dl>
      <p className="text-muted-foreground text-xs leading-relaxed">
        {token.status === 'none'
          ? me.is_approved
            ? '관리자에게 등록 문자열을 받아 에이전트로 등록하면 토큰이 발급됩니다.'
            : '관리자가 승인한 뒤 등록 문자열을 받을 수 있습니다.'
          : '토큰 값은 보안을 위해 서버에 저장하지 않아 여기서 다시 볼 수 없습니다. 토큰은 등록한 PC에만 있습니다.'}
      </p>
    </div>
  )
}
