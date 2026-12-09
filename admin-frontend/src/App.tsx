import { Navigate, Route, Routes } from 'react-router'

import { AppLayout } from '@/components/layout/AppLayout'
import { AlertsPage } from '@/pages/alerts/AlertsPage'
import { LogsPage } from '@/pages/behavior-logs/LogsPage'
import { DashboardPage } from '@/pages/dashboard/DashboardPage'
import { PoliciesPage } from '@/pages/policies/PoliciesPage'
import { RegisterPage } from '@/pages/register/RegisterPage'
import { AgentsPage, ServersPage, UsersPage } from '@/pages/ResourcePages'

export default function App() {
  return (
    <Routes>
      {/* 사용자가 스스로 등록하는 화면 (관리자 메뉴 밖) */}
      <Route path="register" element={<RegisterPage />} />
      {/* TODO(F-01): 관리자 로그인(B-01)이 생기면 로그인 화면과 인증 가드 추가 */}
      <Route element={<AppLayout />}>
        <Route index element={<Navigate to="/policies" replace />} />
        <Route path="policies" element={<PoliciesPage />} />
        <Route path="users" element={<UsersPage />} />
        <Route path="agents" element={<AgentsPage />} />
        <Route path="servers" element={<ServersPage />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="logs" element={<LogsPage />} />
        <Route path="alerts" element={<AlertsPage />} />
        <Route path="*" element={<Navigate to="/policies" replace />} />
      </Route>
    </Routes>
  )
}
