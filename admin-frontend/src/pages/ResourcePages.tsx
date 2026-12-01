import { Mono } from '@/components/common'
import { ResourcePage } from '@/components/ResourcePage'
import { Badge } from '@/components/ui/badge'
import {
  AGENT_KINDS,
  api,
  DB_TYPES,
  labelOf,
  MCP_TYPES,
  type Agent,
  type AgentInput,
  type AgentUser,
  type AgentUserInput,
  type Server,
  type ServerInput,
} from '@/lib/api'
import { keys, useAgents, useDepartments, useServers, useUsers } from '@/lib/queries'
import { agentSchema, serverSchema, userSchema, type AgentForm, type ServerForm, type UserForm } from '@/lib/schemas'
import { formatKst } from '@/lib/utils'

const updatedColumn = {
  header: '수정',
  className: 'text-muted-foreground hidden text-xs tabular-nums xl:table-cell',
  cell: (row: { updated_at: string }) => formatKst(row.updated_at),
}

const ID_HINT = '행동 로그의 ID와 같은 값입니다. 등록 후에는 바꿀 수 없습니다.'

export function UsersPage() {
  const agents = useAgents().data ?? []
  const departments = useDepartments().data ?? []
  const agentName = (id: string) => agents.find((a) => a.id === id)?.name ?? id
  return (
    <ResourcePage<AgentUser, UserForm>
      title="사용자"
      description="AI 에이전트를 사용하는 사람입니다. 비활성화하면 계정 자체를 쓸 수 없어 모든 요청이 차단됩니다."
      noun="사용자"
      query={useUsers()}
      queryKey={keys.users}
      columns={[
        { header: '사용자 ID', cell: (u) => <Mono>{u.id}</Mono> },
        { header: '이름', cell: (u) => u.name, className: 'font-medium' },
        { header: '이메일', cell: (u) => u.email ?? '—', className: 'hidden lg:table-cell' },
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
          // TODO(T-03): 토큰 발급·폐기 API가 생기면 발급 버튼 + 1회 표시
          cell: (u) => <span className="text-muted-foreground text-xs">{u.has_token ? '발급됨' : '발급 준비 중'}</span>,
        },
        updatedColumn,
      ]}
      schema={userSchema}
      defaults={{ id: '', name: '', email: '', department: '', agent_ids: [] }}
      toForm={(u) => ({
        id: u.id,
        name: u.name,
        email: u.email ?? '',
        department: u.department ?? '',
        agent_ids: u.agent_ids,
      })}
      fields={[
        { name: 'id', label: '사용자 ID', placeholder: 'local-user', createOnly: true, hint: ID_HINT },
        { name: 'name', label: '이름', placeholder: '김주영' },
        { name: 'email', label: '이메일 (선택)', placeholder: 'name@example.com' },
        {
          name: 'department',
          label: '부서 (선택)',
          suggestions: departments,
          hint: '정책에서 부서 단위로 고를 때 이 값을 씁니다. 기존 부서와 같은 이름으로 입력하세요.',
        },
        {
          name: 'agent_ids',
          label: '사용 가능한 에이전트',
          type: 'multiselect',
          options: agents.map((a) => ({ value: a.id, label: a.name, inactive: !a.is_active })),
          hint: '여기에 없는 에이전트로 요청하면 정책과 상관없이 차단됩니다.',
        },
      ]}
      create={(v) => api.users.create(v as unknown as AgentUserInput)}
      update={(id, v) => api.users.update(id, v as Partial<AgentUserInput>)}
    />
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
