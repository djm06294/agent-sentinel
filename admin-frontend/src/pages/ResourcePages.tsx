import { useQueryClient } from '@tanstack/react-query'
import { ExternalLink, KeyRound } from 'lucide-react'
import { useState } from 'react'

import { Mono } from '@/components/common'
import { ResourcePage } from '@/components/ResourcePage'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  AGENT_KINDS,
  api,
  DB_TYPES,
  DEPARTMENTS,
  labelOf,
  MCP_TYPES,
  type Agent,
  type AgentInput,
  type AgentUser,
  type AgentUserInput,
  type Server,
  type ServerInput,
} from '@/lib/api'
import { keys, useAgents, usePolicies, useServers, useUsers } from '@/lib/queries'
import { agentSchema, serverSchema, userSchema, type AgentForm, type ServerForm, type UserForm } from '@/lib/schemas'
import { formatKst, formatKstDate, parseUtc } from '@/lib/utils'
import { EnrollmentDialog } from '@/pages/users/EnrollmentDialog'

const updatedColumn = {
  header: '수정',
  className: 'text-muted-foreground hidden text-xs tabular-nums xl:table-cell',
  cell: (row: { updated_at: string }) => formatKst(row.updated_at),
}

export function UsersPage() {
  const client = useQueryClient()
  const agents = useAgents().data ?? []
  const policies = usePolicies().data ?? []
  const agentName = (id: string) => agents.find((a) => a.id === id)?.name ?? id
  const policiesOf = (id: string) => policies.filter((p) => p.user_ids.includes(id))
  const [enrolling, setEnrolling] = useState<AgentUser | null>(null)
  return (
    <>
    <ResourcePage<AgentUser, UserForm>
      title="등록된 사용자"
      description="사용자가 등록 페이지에서 스스로 등록한 목록입니다. 접근 권한은 접근 정책에서 부여하며, 비활성화하면 모든 요청이 차단됩니다."
      noun="사용자"
      query={useUsers()}
      queryKey={keys.users}
      actions={
        <Button variant="outline" asChild>
          <a href="/register" target="_blank" rel="noreferrer">
            <ExternalLink /> 사용자 등록 페이지
          </a>
        </Button>
      }
      columns={[
        { header: '사용자 ID', cell: (u) => <Mono>{u.id}</Mono> },
        { header: '이름', cell: (u) => u.name, className: 'font-medium' },
        { header: '부서', cell: (u) => u.department ?? '—' },
        {
          header: '사용 에이전트',
          cell: (u) =>
            u.agent_ids.length ? (
              <span className="flex flex-wrap gap-1">
                {u.agent_ids.map((id) => (
                  <Badge key={id} variant="outline">
                    {agentName(id)}
                  </Badge>
                ))}
              </span>
            ) : (
              <span className="text-muted-foreground text-xs">없음 (모두 차단)</span>
            ),
        },
        {
          header: '접속 토큰',
          cell: (u) => (
            <div className="flex items-center gap-2">
              <TokenStatus user={u} />
              <Button
                variant="outline"
                size="sm"
                className="h-7 px-2 text-xs"
                disabled={!u.is_active}
                title={u.is_active ? undefined : '비활성 사용자는 등록할 수 없습니다'}
                onClick={() => setEnrolling(u)}
              >
                <KeyRound /> 등록 문자열
              </Button>
            </div>
          ),
        },
        { ...updatedColumn, header: '등록·수정' },
      ]}
      schema={userSchema}
      defaults={{ id: '', name: '', department: '', agent_ids: [] }}
      toForm={(u) => ({ id: u.id, name: u.name, department: u.department ?? '', agent_ids: u.agent_ids })}
      fields={[
        { name: 'name', label: '이름' },
        { name: 'department', label: '부서', type: 'select', options: DEPARTMENTS.map((d) => ({ value: d, label: d })) },
        {
          name: 'agent_ids',
          label: '사용 가능한 에이전트',
          type: 'multiselect',
          options: agents.map((a) => ({ value: a.id, label: a.name, inactive: !a.is_active })),
          hint: '여기에 없는 에이전트로 요청하면 정책과 상관없이 차단됩니다.',
        },
      ]}
      update={(id, v) => api.users.update(id, v as Partial<AgentUserInput>)}
      remove={{
        run: async (u) => {
          await api.users.remove(u.id)
          await client.invalidateQueries({ queryKey: keys.policies })
        },
        describe: (u) => {
          const linked = policiesOf(u.id)
          return (
            <>
              <p>
                「{u.name}」(<span className="font-mono">{u.id}</span>) 사용자를 삭제합니다. 되돌릴 수 없으며, 발급된 토큰도
                함께 사라집니다. 잠시 막으려면 삭제 대신 사용 스위치를 끄세요.
              </p>
              {linked.length > 0 && (
                <p className="mt-2">
                  이 사용자를 직접 고른 정책 {linked.length}개({linked.map((p) => p.name).join(', ')})에서도 빠집니다.
                </p>
              )}
            </>
          )
        },
      }}
    />
    <EnrollmentDialog user={enrolling} onClose={() => setEnrolling(null)} />
    </>
  )
}

/** 토큰 상태: 없음 / 만료됨 / 만료일 */
function TokenStatus({ user }: { user: AgentUser }) {
  if (!user.has_token) return <span className="text-muted-foreground text-xs">없음</span>
  const expires = user.token_expires_at
  if (expires && parseUtc(expires).getTime() <= Date.now())
    return <span className="text-deny text-xs font-medium">만료됨</span>
  return (
    <span className="text-xs" title={expires ? `만료 ${formatKst(expires)}` : undefined}>
      발급됨{expires && <span className="text-muted-foreground"> · {formatKstDate(expires)}까지</span>}
    </span>
  )
}

export function AgentsPage() {
  const registered = new Set((useAgents().data ?? []).map((a) => a.id))
  return (
    <ResourcePage<Agent, AgentForm>
      title="에이전트"
      description="지원하는 AI 에이전트 종류입니다. 비활성화하면 Gateway를 거치는 그 종류의 요청이 모두 차단됩니다."
      noun="에이전트"
      query={useAgents()}
      queryKey={keys.agents}
      columns={[
        { header: '종류', cell: (a) => <Badge variant="outline">{labelOf(AGENT_KINDS, a.id)}</Badge> },
        { header: '표시 이름', cell: (a) => a.name, className: 'font-medium' },
        { header: '에이전트 ID', cell: (a) => <Mono>{a.id}</Mono> },
        updatedColumn,
      ]}
      schema={agentSchema}
      defaults={{ id: '', name: '' }}
      toForm={(a) => ({ id: a.id, name: a.name })}
      fields={[
        {
          name: 'id',
          label: '에이전트 종류',
          type: 'select',
          createOnly: true,
          options: AGENT_KINDS.filter((k) => !registered.has(k.value)).map((k) => ({ ...k })),
          hint: '종류마다 한 번만 등록합니다. 행동 로그의 agent_id와 같은 값입니다.',
        },
        {
          name: 'name',
          label: '표시 이름 (선택)',
          placeholder: (v) => (v.id ? labelOf(AGENT_KINDS, v.id as string) : '종류를 먼저 선택하세요'),
          hint: '비워 두면 에이전트 종류 이름으로 저장됩니다.',
        },
      ]}
      create={(v) => api.agents.create(v as unknown as AgentInput)}
      update={(id, v) => api.agents.update(id, v as Partial<AgentInput>)}
    />
  )
}

export function ServersPage() {
  return (
    <ResourcePage<Server, ServerForm>
      title="대상 서버"
      description="접근 정책에서 고를 데이터베이스와 그 DB에 연결하는 MCP입니다. 접속 주소·비밀번호는 Gateway 설정에 둡니다."
      noun="대상 서버"
      query={useServers()}
      queryKey={keys.servers}
      columns={[
        { header: '서버 ID', cell: (s) => <Mono>{s.id}</Mono> },
        { header: '이름', cell: (s) => s.name, className: 'font-medium' },
        { header: 'DB 종류', cell: (s) => labelOf(DB_TYPES, s.db_type) },
        { header: '연결 MCP', cell: (s) => <Badge variant="outline">{labelOf(MCP_TYPES, s.mcp_type)}</Badge> },
        { header: '데이터베이스', cell: (s) => <Mono>{s.database}</Mono> },
        updatedColumn,
      ]}
      schema={serverSchema}
      defaults={{ id: '', name: '', db_type: 'POSTGRESQL', mcp_type: 'DBHUB', database: '' }}
      toForm={(s) => ({ id: s.id, name: s.name, db_type: s.db_type, mcp_type: s.mcp_type, database: s.database })}
      fields={[
        { name: 'id', label: '서버 ID', placeholder: 'biz-pg', createOnly: true, hint: '등록 후에는 바꿀 수 없습니다.' },
        { name: 'name', label: '이름', placeholder: '업무 PostgreSQL' },
        { name: 'db_type', label: 'DB 종류', type: 'select', options: DB_TYPES.map((o) => ({ ...o })) },
        { name: 'mcp_type', label: '연결 MCP', type: 'select', options: MCP_TYPES.map((o) => ({ ...o })) },
        {
          name: 'database',
          label: '데이터베이스 이름',
          placeholder: 'mydb',
          hint: 'Gateway가 정책 확인 때 보내는 database 이름과 같아야 합니다.',
        },
      ]}
      create={(v) => api.servers.create(v as unknown as ServerInput)}
      update={(id, v) => api.servers.update(id, v as Partial<ServerInput>)}
    />
  )
}
