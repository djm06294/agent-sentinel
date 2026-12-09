/** 관리 화면 폼 검증 (백엔드 admin_api/schemas.py 규칙과 맞춤) */
import { z } from 'zod'

import { AGENT_KINDS, DEPARTMENTS, labelOf } from '@/lib/api'

const identifier = z
  .string()
  .trim()
  .min(1, 'ID를 입력하세요.')
  .max(128, '128자 이내로 입력하세요.')
  .regex(/^[A-Za-z0-9][A-Za-z0-9_.:/-]*$/, '영문·숫자로 시작하고 영문·숫자·_ . : / - 만 쓸 수 있습니다.')
const name = z.string().trim().min(1, '이름을 입력하세요.').max(100, '100자 이내로 입력하세요.')

// 사용자 등록(자가 등록)과 관리자 수정이 같이 쓴다. 부서는 정해진 목록에서 고른다.
export const userSchema = z.object({
  id: identifier,
  name,
  department: z
    .string()
    .refine((v) => (DEPARTMENTS as readonly string[]).includes(v), '부서를 선택하세요.'),
  agent_ids: z.array(z.string()).min(1, '사용할 에이전트를 하나 이상 고르세요.'),
})
export type UserForm = z.input<typeof userSchema>

// 기존 사용자 로그인: 등록한 사용자 ID·이름·부서를 그대로 입력
export const userLoginSchema = userSchema.pick({ id: true, name: true, department: true })
export type UserLoginForm = z.input<typeof userLoginSchema>

export const adminLoginSchema = z.object({
  username: z.string().trim().min(1, '아이디를 입력하세요.'),
  password: z.string().min(1, '비밀번호를 입력하세요.'),
})
export type AdminLoginForm = z.input<typeof adminLoginSchema>

// 표시 이름을 비우면 고른 에이전트 종류 이름으로 저장
export const agentSchema = z
  .object({
    id: z.string().min(1, '에이전트 종류를 선택하세요.'),
    name: z.string().trim().max(100, '100자 이내로 입력하세요.'),
  })
  .transform((v) => ({ ...v, name: v.name || labelOf(AGENT_KINDS, v.id) }))
export type AgentForm = z.input<typeof agentSchema>

export const serverSchema = z.object({
  id: identifier,
  name,
  db_type: z.string().min(1, 'DB 종류를 선택하세요.'),
  mcp_type: z.string().min(1, '연결 MCP를 선택하세요.'),
  database: identifier,
})
export type ServerForm = z.input<typeof serverSchema>
