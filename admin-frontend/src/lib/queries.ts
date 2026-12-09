import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { alertsApi, type AlertQuery } from '@/lib/alerts'
import { api, errorMessage } from '@/lib/api'
import { logsApi, type LogQuery } from '@/lib/logs'
import { statsApi } from '@/lib/stats'

export const keys = {
  users: ['agent-users'] as const,
  agents: ['agents'] as const,
  servers: ['servers'] as const,
  policies: ['policies'] as const,
  alerts: ['alerts'] as const,
  logs: ['logs'] as const,
  stats: ['stats'] as const,
  // 부서 목록은 사용자에서 나오므로 사용자 키 아래에 두어 사용자 저장 시 함께 갱신
  departments: ['agent-users', 'departments'] as const,
  businessDatabases: ['business-databases'] as const,
  adminSession: ['admin-session'] as const,
  self: ['self'] as const,
  selfAgents: ['self', 'agents'] as const,
}

/** 탐지 주기(30초)마다 새 알림을 확인한다 */
export const ALERT_REFRESH_MS = 30_000

export const useAlerts = (query: AlertQuery) =>
  useQuery({
    queryKey: [...keys.alerts, 'list', query],
    queryFn: () => alertsApi.list(query),
    refetchInterval: ALERT_REFRESH_MS,
    placeholderData: keepPreviousData,
  })

export const useAlert = (id: string | null) =>
  useQuery({
    queryKey: [...keys.alerts, 'detail', id],
    queryFn: () => alertsApi.get(id!),
    enabled: id !== null,
  })

export const useLogs = (query: LogQuery) =>
  useQuery({
    queryKey: [...keys.logs, 'list', query],
    queryFn: () => logsApi.list(query),
    refetchInterval: ALERT_REFRESH_MS,
    placeholderData: keepPreviousData,
  })

export const useStats = (days: number) =>
  useQuery({
    queryKey: [...keys.stats, days],
    queryFn: () => statsApi.get(days),
    refetchInterval: ALERT_REFRESH_MS,
    placeholderData: keepPreviousData,
  })

export const useUsers = () => useQuery({ queryKey: keys.users, queryFn: api.users.list })
export const useAgents = () => useQuery({ queryKey: keys.agents, queryFn: api.agents.list })
export const useServers = () => useQuery({ queryKey: keys.servers, queryFn: api.servers.list })
export const useDepartments = () => useQuery({ queryKey: keys.departments, queryFn: api.departments })
export const useBusinessDatabases = () =>
  useQuery({ queryKey: keys.businessDatabases, queryFn: api.businessDatabases, staleTime: Infinity })
export const useAdminSession = () =>
  useQuery({ queryKey: keys.adminSession, queryFn: api.admin.session, retry: false, staleTime: 60_000 })
export const usePolicies = () => useQuery({ queryKey: keys.policies, queryFn: api.policies.list })

/** 여러 대상 서버의 테이블 목록을 한꺼번에 (정책 화면의 스키마·테이블 선택) */
export const useServerObjectLists = (serverIds: string[]) =>
  useQueries({
    queries: serverIds.map((id) => ({
      queryKey: [...keys.servers, id, 'objects'] as const,
      queryFn: () => api.servers.objects(id),
      retry: false,
      staleTime: 60_000,
    })),
  })

/** 저장 후 목록 갱신 + 결과 알림을 묶은 mutation */
export function useSave<Args>(key: readonly string[], fn: (args: Args) => Promise<unknown>, success: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      toast.success(success)
      return client.invalidateQueries({ queryKey: key })
    },
    onError: (error) => toast.error(errorMessage(error)),
  })
}
