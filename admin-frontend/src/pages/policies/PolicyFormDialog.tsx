import { zodResolver } from '@hookform/resolvers/zod'
import { useEffect } from 'react'
import { Controller, useForm, type Path } from 'react-hook-form'
import { z } from 'zod'

import { FieldError } from '@/components/common'
import { useDiscardGuard } from '@/components/DiscardGuard'
import { MultiSelect, type MultiOption } from '@/components/MultiSelect'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import type { Policy, PolicyInput } from '@/lib/api'
import { useAgents, useDepartments, useServers, useUsers } from '@/lib/queries'
import { cn } from '@/lib/utils'

// 사용자 칸은 사용자와 부서를 한 드롭다운에서 고르므로 값 앞에 구분자를 붙인다
export const USER = 'user:'
const DEPT = 'dept:'

const pick = (all: boolean, values: string[]) => all || values.length > 0

export const policySchema = z
  .object({
    name: z.string().trim().min(1, '정책 이름을 입력하세요.').max(100, '100자 이내로 입력하세요.'),
    effect: z.enum(['ALLOW', 'DENY']),
    all_users: z.boolean(),
    users: z.array(z.string()),
    all_agents: z.boolean(),
    agent_ids: z.array(z.string()),
    all_servers: z.boolean(),
    server_ids: z.array(z.string()),
    priority: z
      .number({ invalid_type_error: '숫자를 입력하세요.' })
      .int('정수를 입력하세요.')
      .min(0, '0 이상이어야 합니다.')
      .max(10000, '10000 이하여야 합니다.'),
    is_active: z.boolean(),
    description: z.string().trim().max(500, '500자 이내로 입력하세요.'),
  })
  .refine((v) => pick(v.all_users, v.users), { path: ['users'], message: '사용자·부서를 고르거나 전체를 선택하세요.' })
  .refine((v) => pick(v.all_agents, v.agent_ids), { path: ['agent_ids'], message: '에이전트를 고르거나 전체를 선택하세요.' })
  .refine((v) => pick(v.all_servers, v.server_ids), { path: ['server_ids'], message: '대상 서버를 고르거나 전체를 선택하세요.' })

export type PolicyForm = z.infer<typeof policySchema>

const only = (values: string[], prefix: string) =>
  values.filter((v) => v.startsWith(prefix)).map((v) => v.slice(prefix.length))

export function toPolicyInput(form: PolicyForm): PolicyInput {
  const { users, ...rest } = form
  return {
    ...rest,
    name: form.name.trim(),
    user_ids: form.all_users ? [] : only(users, USER),
    departments: form.all_users ? [] : only(users, DEPT),
    agent_ids: form.all_agents ? [] : form.agent_ids,
    server_ids: form.all_servers ? [] : form.server_ids,
    description: form.description.trim() || null,
  }
}

const emptyForm: PolicyForm = {
  name: '',
  effect: 'ALLOW',
  all_users: false,
  users: [],
  all_agents: false,
  agent_ids: [],
  all_servers: false,
  server_ids: [],
  priority: 100,
  is_active: true,
  description: '',
}

function fromPolicy(policy: Policy): PolicyForm {
  return {
    name: policy.name,
    effect: policy.effect,
    all_users: policy.all_users,
    users: [...policy.user_ids.map((id) => USER + id), ...policy.departments.map((d) => DEPT + d)],
    all_agents: policy.all_agents,
    agent_ids: policy.agent_ids,
    all_servers: policy.all_servers,
    server_ids: policy.server_ids,
    priority: policy.priority,
    is_active: policy.is_active,
    description: policy.description ?? '',
  }
}

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
  policy: Policy | null // null이면 새 정책
  /** 새 정책일 때 미리 채울 값 (예: 등록된 사용자 목록에서 고른 사용자) */
  initial?: Partial<PolicyForm>
  onSubmit: (input: PolicyInput) => Promise<unknown>
  pending: boolean
}

export function PolicyFormDialog({ open, onOpenChange, policy, initial, onSubmit, pending }: Props) {
  const users = useUsers().data ?? []
  const departments = useDepartments().data ?? []
  const agents = useAgents().data ?? []
  const servers = useServers().data ?? []

  const form = useForm<PolicyForm>({ resolver: zodResolver(policySchema), defaultValues: emptyForm })
  const { register, control, handleSubmit, watch, setValue, reset, formState } = form
  const errors = formState.errors
  const guard = useDiscardGuard(() => onOpenChange(false), policy !== null)

  useEffect(() => {
    if (open) reset(policy ? fromPolicy(policy) : { ...emptyForm, ...initial })
  }, [open, policy, initial, reset])

  const userOptions: MultiOption[] = [
    ...users.map((u) => ({ value: USER + u.id, label: u.name, hint: u.id, group: '사용자', inactive: !u.is_active })),
    ...departments.map((d) => ({ value: DEPT + d, label: d, group: '부서' })),
  ]
  const agentOptions: MultiOption[] = agents.map((a) => ({ value: a.id, label: a.name, inactive: !a.is_active }))
  const serverOptions: MultiOption[] = servers.map((s) => ({
    value: s.id,
    label: s.name,
    hint: s.database,
    inactive: !s.is_active,
  }))

  const submit = handleSubmit(async (values) => {
    try {
      await onSubmit(toPolicyInput(values))
      onOpenChange(false)
    } catch {
      // 오류 알림은 mutation에서 띄우고, 입력 내용을 지키기 위해 창은 닫지 않는다
    }
  })

  // "전체" 스위치와 목록을 함께 다루는 다중 선택 칸
  const targetField = (
    label: string,
    allField: Path<PolicyForm>,
    listField: 'users' | 'agent_ids' | 'server_ids',
    options: MultiOption[],
    allLabel: string,
  ) => (
    <div className="grid gap-1.5">
      <Label htmlFor={listField}>{label}</Label>
      <Controller
        control={control}
        name={listField}
        render={({ field }) => (
          <MultiSelect
            id={listField}
            options={options}
            value={field.value}
            onChange={field.onChange}
            allLabel={allLabel}
            all={watch(allField) as boolean}
            onAllChange={(all) => setValue(allField, all as never, { shouldValidate: formState.isSubmitted })}
            invalid={!!errors[listField]}
          />
        )}
      />
      <FieldError message={errors[listField]?.message} />
    </div>
  )

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl" {...guard.contentProps}>
        <DialogHeader>
          <DialogTitle>{policy ? '접근 정책 수정' : '새 접근 정책'}</DialogTitle>
          <DialogDescription>누가 어떤 에이전트로 어떤 대상 서버에 접근할 수 있는지 정합니다.</DialogDescription>
        </DialogHeader>

        <form id="policy-form" onSubmit={submit} className="grid gap-5" noValidate>
          <div className="grid gap-1.5">
            <Label htmlFor="name">정책 이름</Label>
            <Input id="name" placeholder="예: 보안팀 업무 DB 허용" {...register('name')} />
            <FieldError message={errors.name?.message} />
          </div>

          <div className="grid gap-1.5">
            <Label>결과</Label>
            <Controller
              control={control}
              name="effect"
              render={({ field }) => (
                <div className="grid grid-cols-2 gap-2" role="radiogroup">
                  {(['ALLOW', 'DENY'] as const).map((value) => (
                    <button
                      key={value}
                      type="button"
                      role="radio"
                      aria-checked={field.value === value}
                      onClick={() => field.onChange(value)}
                      className={cn(
                        'rounded-md border px-3 py-2 text-sm font-medium transition-colors',
                        field.value === value
                          ? value === 'ALLOW'
                            ? 'border-allow bg-allow/10 text-allow'
                            : 'border-deny bg-deny/10 text-deny'
                          : 'text-muted-foreground hover:bg-muted',
                      )}
                    >
                      {value === 'ALLOW' ? '허용 (ALLOW)' : '차단 (DENY)'}
                    </button>
                  ))}
                </div>
              )}
            />
          </div>

          {targetField('사용자 · 부서', 'all_users', 'users', userOptions, '전체 사용자')}
          {targetField('에이전트', 'all_agents', 'agent_ids', agentOptions, '전체 에이전트')}
          {targetField('대상 서버', 'all_servers', 'server_ids', serverOptions, '전체 서버')}
          {/* TODO(권한 고도화): 동작(조회/추가/수정/삭제)과 스키마·테이블 범위는 SQL 분석을 붙일 때 추가 */}
          <p className="text-muted-foreground -mt-2 text-xs">
            지금은 서버 단위 전체 허용·차단만 지원합니다. 동작·테이블 단위는 준비 중입니다.
          </p>

          <div className="grid grid-cols-[9rem_1fr] items-start gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor="priority">우선순위</Label>
              <Input id="priority" type="number" min={0} max={10000} {...register('priority', { valueAsNumber: true })} />
              <FieldError message={errors.priority?.message} />
            </div>
            <p className="text-muted-foreground pt-7 text-xs leading-relaxed">
              여러 정책이 겹치면 숫자가 가장 작은 정책의 결과를 따릅니다. 같은 숫자에 허용과 차단이 함께 있으면 차단합니다.
            </p>
          </div>

          <div className="grid gap-1.5">
            <Label htmlFor="description">설명 (선택)</Label>
            <Textarea id="description" rows={2} {...register('description')} />
            <FieldError message={errors.description?.message} />
          </div>

          <Controller
            control={control}
            name="is_active"
            render={({ field }) => (
              <label className="flex items-center gap-3 text-sm">
                <Switch checked={field.value} onCheckedChange={field.onChange} />
                정책 사용
              </label>
            )}
          />
        </form>

        <DialogFooter>
          <Button variant="outline" type="button" onClick={() => onOpenChange(false)}>
            취소
          </Button>
          <Button type="submit" form="policy-form" disabled={pending}>
            {pending ? '저장 중…' : policy ? '저장' : '등록'}
          </Button>
        </DialogFooter>
      </DialogContent>
      {guard.confirm}
    </Dialog>
  )
}
