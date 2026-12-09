import { describe, expect, it } from 'vitest'

import { policySchema, toPolicyInput, type PolicyForm } from '@/pages/policies/PolicyFormDialog'
import { adminLoginSchema, agentSchema, serverSchema, userLoginSchema, userSchema } from '@/lib/schemas'

const policy: PolicyForm = {
  name: ' 보안팀 업무 DB 허용 ',
  permission_level: 'READ_ONLY',
  all_users: false,
  users: ['user:local-user', 'dept:보안팀'],
  all_agents: true,
  agent_ids: [],
  all_servers: false,
  server_ids: ['biz-pg'],
  all_schemas: true,
  schemas: [],
  all_tables: true,
  tables: [],
  priority: 100,
  is_active: true,
  description: '  ',
}

describe('정책 폼', () => {
  it('사용자와 부서를 나눠 보내고 빈 설명은 null로 보낸다', () => {
    const input = toPolicyInput(policySchema.parse(policy))
    expect(input).toMatchObject({
      name: '보안팀 업무 DB 허용',
      user_ids: ['local-user'],
      departments: ['보안팀'],
      all_agents: true,
      agent_ids: [],
      server_ids: ['biz-pg'],
      description: null,
    })
    expect(input).not.toHaveProperty('users')
  })

  it('전체를 고르면 남아 있던 목록은 비워서 보낸다', () => {
    const input = toPolicyInput(policySchema.parse({ ...policy, all_users: true, all_servers: true }))
    expect(input).toMatchObject({ user_ids: [], departments: [], server_ids: [] })
  })

  it('전체가 아니면서 아무것도 고르지 않으면 거부한다', () => {
    const result = policySchema.safeParse({ ...policy, users: [], all_agents: false, server_ids: [] })
    expect(result.success).toBe(false)
    expect(result.error?.issues.map((i) => i.path[0]).sort()).toEqual(['agent_ids', 'server_ids', 'users'])
  })

  it('권한 수준과 스키마·테이블 범위를 백엔드 이름으로 보낸다', () => {
    const input = toPolicyInput(policySchema.parse({
      ...policy, permission_level: 'READ_WRITE', all_schemas: false, schemas: ['public'],
      all_tables: false, tables: ['public.tasks'],
    }))
    expect(input).toMatchObject({ permission_level: 'READ_WRITE', schema_names: ['public'], table_names: ['public.tasks'],
      all_schemas: false, all_tables: false })
    expect(input).not.toHaveProperty('schemas')
    expect(input).not.toHaveProperty('tables')
    expect(input).not.toHaveProperty('effect')
  })

  it('스키마·테이블 범위: 고르지 않으면 거부하고, 고른 스키마 밖의 테이블도 거부한다', () => {
    expect(policySchema.safeParse({ ...policy, all_schemas: false, schemas: [] }).success).toBe(false)
    expect(policySchema.safeParse({ ...policy, all_tables: false, tables: [] }).success).toBe(false)
    const outside = policySchema.safeParse({ ...policy, all_schemas: false, schemas: ['public'],
      all_tables: false, tables: ['sales.orders'] })
    expect(outside.success).toBe(false)
    expect(outside.error?.issues[0]?.path).toEqual(['tables'])
  })

  it('스키마·테이블 이름은 소문자 규칙을 따른다', () => {
    expect(policySchema.safeParse({ ...policy, all_tables: false, tables: ['Public.Tasks'] }).success).toBe(false)
    expect(policySchema.safeParse({ ...policy, all_tables: false, tables: ['public.tasks'] }).success).toBe(true)
  })

  it('우선순위 범위를 검사한다', () => {
    expect(policySchema.safeParse({ ...policy, priority: 10001 }).success).toBe(false)
    expect(policySchema.safeParse({ ...policy, priority: Number.NaN }).success).toBe(false)
  })
})

describe('관리 폼', () => {
  const user = { id: 'local-user', name: '김주영', department: '연구개발팀', agent_ids: ['claude_code'] }

  it('사용자 ID는 백엔드와 같은 식별자 규칙을 쓴다', () => {
    expect(userSchema.safeParse(user).success).toBe(true)
    expect(userSchema.safeParse({ ...user, id: '-bad' }).success).toBe(false)
    expect(userSchema.safeParse({ ...user, id: 'has space' }).success).toBe(false)
  })

  it('부서는 정해진 목록에서, 에이전트는 하나 이상 골라야 한다', () => {
    expect(userSchema.safeParse({ ...user, department: '' }).success).toBe(false)
    expect(userSchema.safeParse({ ...user, department: '보안팀' }).success).toBe(false)
    expect(userSchema.safeParse({ ...user, agent_ids: [] }).success).toBe(false)
    // 이메일은 받지 않는다
    expect(userSchema.parse({ ...user, email: 'a@example.com' })).not.toHaveProperty('email')
  })

  it('에이전트 표시 이름을 비우면 종류 이름으로 저장한다', () => {
    expect(agentSchema.parse({ id: 'cursor', name: '  ' }).name).toBe('Cursor')
    expect(agentSchema.parse({ id: 'claude_code', name: '' }).name).toBe('Claude Code')
    expect(agentSchema.parse({ id: 'cursor', name: '팀 Cursor' }).name).toBe('팀 Cursor')
    expect(agentSchema.safeParse({ id: '', name: '' }).success).toBe(false)
  })

  it('서버는 DB 종류와 연결 MCP를 골라야 한다', () => {
    const server = { id: 's', name: 'n', db_type: 'POSTGRESQL', mcp_type: 'DBHUB', database: 'mydb' }
    expect(serverSchema.safeParse(server).success).toBe(true)
    expect(serverSchema.safeParse({ ...server, db_type: '' }).success).toBe(false)
    expect(serverSchema.safeParse({ ...server, database: 'bad db' }).success).toBe(false)
  })
})

describe('첫 화면 로그인 폼', () => {
  it('사용자 로그인은 ID·이름·부서만 받고 부서는 목록에서 고른다', () => {
    const login = { id: 'kim.juyoung', name: ' 김주영 ', department: '품질관리팀' }
    expect(userLoginSchema.parse(login)).toEqual({ ...login, name: '김주영' })
    expect(userLoginSchema.safeParse({ ...login, department: '' }).success).toBe(false)
    expect(userLoginSchema.parse({ ...login, agent_ids: ['x'] })).not.toHaveProperty('agent_ids')
  })

  it('관리자 로그인은 아이디·비밀번호가 모두 있어야 한다', () => {
    expect(adminLoginSchema.safeParse({ username: 'admin', password: 'pw' }).success).toBe(true)
    expect(adminLoginSchema.safeParse({ username: ' ', password: 'pw' }).success).toBe(false)
    expect(adminLoginSchema.safeParse({ username: 'admin', password: '' }).success).toBe(false)
  })
})
