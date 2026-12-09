import {
  BellRing,
  Bot,
  LayoutDashboard,
  LogOut,
  ScrollText,
  Server,
  ShieldCheck,
  Users,
  type LucideIcon,
} from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { Navigate, NavLink, Outlet, useNavigate } from 'react-router'

import { api } from '@/lib/api'
import { useAdminSession } from '@/lib/queries'
import { cn } from '@/lib/utils'

interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  ready?: boolean
}

const groups: { title: string; items: NavItem[] }[] = [
  {
    title: '모니터링',
    items: [
      { to: '/dashboard', label: '대시보드', icon: LayoutDashboard, ready: true },
      { to: '/logs', label: '행동 로그', icon: ScrollText, ready: true },
      { to: '/alerts', label: '이상 알림', icon: BellRing, ready: true },
    ],
  },
  {
    title: '접근 통제',
    items: [
      { to: '/policies', label: '접근 정책', icon: ShieldCheck, ready: true },
      { to: '/users', label: '등록된 사용자', icon: Users, ready: true },
      { to: '/agents', label: '에이전트', icon: Bot, ready: true },
      { to: '/servers', label: '대상 서버', icon: Server, ready: true },
    ],
  },
]

export function AppLayout() {
  const session = useAdminSession()
  const navigate = useNavigate()
  const client = useQueryClient()

  // 관리자 로그인 확인 (데모 서버에서는 Caddy도 관리 API 앞에서 같은 쿠키를 확인한다)
  if (session.isLoading) return <p className="text-muted-foreground p-8 text-sm">확인 중…</p>
  if (!session.data) return <Navigate to="/" replace />

  const logout = async () => {
    await api.admin.logout().catch(() => undefined)
    client.clear()
    navigate('/')
  }

  return (
    <div className="flex min-h-svh">
      <aside className="bg-sidebar text-sidebar-foreground flex w-60 shrink-0 flex-col">
        <div className="border-sidebar-border flex h-14 items-center gap-2 border-b px-5">
          <ShieldCheck className="size-5 text-white" />
          <span className="font-semibold tracking-tight text-white">Agent Sentinel</span>
        </div>
        <nav className="flex-1 space-y-6 px-3 py-5">
          {groups.map((group) => (
            <div key={group.title}>
              <p className="mb-2 px-2 text-xs font-medium tracking-wide text-white/40">{group.title}</p>
              <ul className="space-y-0.5">
                {group.items.map(({ to, label, icon: Icon, ready }) => (
                  <li key={to}>
                    <NavLink
                      to={to}
                      className={({ isActive }) =>
                        cn(
                          'flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm transition-colors',
                          'hover:bg-sidebar-accent hover:text-sidebar-accent-foreground',
                          isActive && 'bg-sidebar-accent text-sidebar-accent-foreground font-medium',
                        )
                      }
                    >
                      <Icon className="size-4" />
                      <span className="flex-1">{label}</span>
                      {!ready && <span className="text-[10px] text-white/35">준비 중</span>}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <div className="border-sidebar-border flex items-center gap-2 border-t px-5 py-3 text-xs text-white/50">
          <span className="flex-1 truncate">
            {session.data.user}
            {session.data.dev && ' (개발 모드)'}
          </span>
          <button type="button" onClick={logout} className="flex items-center gap-1 hover:text-white">
            <LogOut className="size-3.5" /> 로그아웃
          </button>
        </div>
      </aside>
      <main className="min-w-0 flex-1">
        <Outlet />
      </main>
    </div>
  )
}
