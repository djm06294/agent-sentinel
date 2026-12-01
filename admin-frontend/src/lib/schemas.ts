/** 관리 화면 폼 검증 (백엔드 admin_api/schemas.py 규칙과 맞춤) */
import { z } from 'zod'

import { AGENT_KINDS, labelOf } from '@/lib/api'

const identifier = z
  .string()
  .trim()
  .min(1, 'ID를 입력하세요.')
  .max(128, '128자 이내로 입력하세요.')
  .regex(/^[A-Za-z0-9][A-Za-z0-9_.:/-]*$/, '영문·숫자로 시작하고 영문·숫자·_ . : / - 만 쓸 수 있습니다.')
const name = z.string().trim().min(1, '이름을 입력하세요.').max(100, '100자 이내로 입력하세요.')

const optional = (max: number) =>
  z
    .string()
    .trim()
    .max(max, `${max}자 이내로 입력하세요.`)
    .transform((v) => v || null)

export const userSchema = z.object({
  id: identifier,
  name,
  email: optional(254).refine((v) => v === null || /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v), '이메일 형식이 올바르지 않습니다.'),
  department: optional(100),
  agent_ids: z.array(z.string()),
})
export type UserForm = z.input<typeof userSchema>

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
