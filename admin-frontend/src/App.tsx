import { Navigate, Route, Routes } from 'react-router'

import { AppLayout } from '@/components/layout/AppLayout'
import { AlertsPage } from '@/pages/alerts/AlertsPage'
import { LogsPage } from '@/pages/behavior-logs/LogsPage'
import { DashboardPage } from '@/pages/dashboard/DashboardPage'
import { PoliciesPage } from '@/pages/policies/PoliciesPage'
import { AgentsPage, ServersPage, UsersPage } from '@/pages/ResourcePages'
import { LandingPage } from '@/pages/start/LandingPage'
import { UserHomePage } from '@/pages/start/UserHomePage'

export default function App() {
  return (
    <Routes>
      {/* 첫 화면: 관리자/사용자 선택 → 관리자 로그인 또는 사용자 등록·로그인 */}
      <Route index element={<LandingPage />} />
      <Route path="me" element={<UserHomePage />} />
      <Route path="register" element={<Navigate to="/" replace />} />
      {/* 관리자 콘솔: AppLayout이 관리자 로그인을 확인하고, 안 되어 있으면 첫 화면으로 보낸다 */}
      <Route element={<AppLayout />}>
        <Route path="policies" element={<PoliciesPage />} />
        <Route path="users" element={<UsersPage />} />
        <Route path="agents" element={<AgentsPage />} />
        <Route path="servers" element={<ServersPage />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="logs" element={<LogsPage />} />
        <Route path="alerts" element={<AlertsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
