import { zodResolver } from '@hookform/resolvers/zod'
import { useEffect, useState } from 'react'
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
import { ApiError, PERMISSION_LEVELS, type Policy, type PolicyInput, type PermissionLevel } from '@/lib/api'
import { useAgents, useDepartments, useServerObjectLists, useServers, useUsers } from '@/lib/queries'
import { cn } from '@/lib/utils'

// 사용자 칸은 사용자와 부서를 한 드롭다운에서 고르므로 값 앞에 구분자를 붙인다
const USER = 'user:'
const DEPT = 'dept:'

const pick = (all: boolean, values: string[]) => all || values.length > 0

// 백엔드 규칙과 맞춘다 (admin_api/schemas.py: 소문자, 따옴표 없이 쓸 수 있는 이름)
const schemaName = z.string().regex(/^[a-z_][a-z0-9_$]{0,62}$/, '소문자 영문·숫자·_ $ 만 쓸 수 있습니다.')
const tableName = z
  .string()
  .regex(/^[a-z_][a-z0-9_$]{0,62}\.[a-z_][a-z0-9_$]{0,62}$/, '스키마.테이블 형식의 소문자 이름이어야 합니다.')

export const policySchema = z
  .object({
    name: z.string().trim().min(1, '정책 이름을 입력하세요.').max(100, '100자 이내로 입력하세요.'),
    permission_level: z.enum(['NO_ACCESS', 'READ_ONLY', 'READ_WRITE', 'ADMIN']),
    all_users: z.boolean(),
    users: z.array(z.string()),
    all_agents: z.boolean(),
    agent_ids: z.array(z.string()),
    all_servers: z.boolean(),
    server_ids: z.array(z.string()),
    all_schemas: z.boolean(),
    schemas: z.array(schemaName),
    all_tables: z.boolean(),
    tables: z.array(tableName),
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
  .refine((v) => pick(v.all_schemas, v.schemas), { path: ['schemas'], message: '스키마를 고르거나 전체를 선택하세요.' })
  .refine((v) => pick(v.all_tables, v.tables), { path: ['tables'], message: '테이블을 고르거나 전체를 선택하세요.' })
  .refine((v) => v.all_schemas || v.all_tables || v.tables.every((t) => v.schemas.includes(t.split('.')[0])), {
    path: ['tables'],
    message: '고른 스키마 밖의 테이블이 있습니다. 스키마를 먼저 넓히세요.',
  })

export type PolicyForm = z.infer<typeof policySchema>

const only = (values: string[], prefix: string) =>
  values.filter((v) => v.startsWith(prefix)).map((v) => v.slice(prefix.length))

export function toPolicyInput(form: PolicyForm): PolicyInput {
  // 화면 전용 칸(users, schemas, tables)은 보내지 않는다. 백엔드는 모르는 필드를 거절한다
  return {
    name: form.name.trim(),
    permission_level: form.permission_level,
    priority: form.priority,
    is_active: form.is_active,
    all_users: form.all_users,
    user_ids: form.all_users ? [] : only(form.users, USER),
    departments: form.all_users ? [] : only(form.users, DEPT),
    all_agents: form.all_agents,
    agent_ids: form.all_agents ? [] : form.agent_ids,
    all_servers: form.all_servers,
    server_ids: form.all_servers ? [] : form.server_ids,
    all_schemas: form.all_schemas,
    schema_names: form.all_schemas ? [] : form.schemas,
    all_tables: form.all_tables,
    table_names: form.all_tables ? [] : form.tables,
    description: form.description.trim() || null,
  }
}

const emptyForm: PolicyForm = {
  name: '',
  permission_level: 'READ_ONLY',
  all_users: false,
  users: [],
  all_agents: false,
  agent_ids: [],
  all_servers: false,
  server_ids: [],
  all_schemas: true,
  schemas: [],
  all_tables: true,
  tables: [],
  priority: 100,
  is_active: true,
  description: '',
}

function fromPolicy(policy: Policy): PolicyForm {
  return {
    name: policy.name,
    permission_level: policy.permission_level,
    all_users: policy.all_users,
    users: [...policy.user_ids.map((id) => USER + id), ...policy.departments.map((d) => DEPT + d)],
    all_agents: policy.all_agents,
    agent_ids: policy.agent_ids,
    all_servers: policy.all_servers,
    server_ids: policy.server_ids,
    all_schemas: policy.all_schemas,
    schemas: policy.schema_names,
    all_tables: policy.all_tables,
    tables: policy.table_names,
    priority: policy.priority,
    is_active: policy.is_active,
    description: policy.description ?? '',
  }
}

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
  policy: Policy | null // null이면 새 정책
  onSubmit: (input: PolicyInput) => Promise<unknown>
  pending: boolean
}

/** 쉼표로 구분해 직접 입력하는 목록 (테이블 목록을 불러올 수 없을 때) */
function TextListInput({ id, value, onChange, placeholder, invalid }: {
  id: string
  value: string[]
  onChange: (values: string[]) => void
  placeholder: string
  invalid: boolean
}) {
  const [text, setText] = useState(() => value.join(', '))
  return (
    <Input
      id={id}
      aria-invalid={invalid}
      placeholder={placeholder}
      value={text}
      onChange={(e) => {
        setText(e.target.value)
        onChange(e.target.value.split(',').map((v) => v.trim().toLowerCase()).filter(Boolean))
      }}
    />
  )
}

export function PolicyFormDialog({ open, onOpenChange, policy, onSubmit, pending }: Props) {
  const users = useUsers().data ?? []
  const departments = useDepartments().data ?? []
  const agents = useAgents().data ?? []
  const servers = useServers().data ?? []

  const form = useForm<PolicyForm>({ resolver: zodResolver(policySchema), defaultValues: emptyForm })
  const { register, control, handleSubmit, watch, setValue, reset, formState } = form
  const errors = formState.errors
  const guard = useDiscardGuard(() => onOpenChange(false), policy !== null)

  useEffect(() => {
    if (open) reset(policy ? fromPolicy(policy) : emptyForm)
  }, [open, policy, reset])

  // 스키마·테이블 목록은 고른 대상 서버(또는 전체 서버)에서 가져온다
  const scopeServerIds = watch('all_servers') ? servers.map((s) => s.id) : watch('server_ids')
  const objectLists = useServerObjectLists(scopeServerIds)
  const textOnly = objectLists.some((q) => q.error instanceof ApiError && q.error.code === 'objects_unavailable')
  // 목록을 못 가져온 이유(서버가 보낸 메시지). 직접 입력으로 바뀐 까닭을 화면에 보여 준다
  const objectError = objectLists
    .map((q) => q.error)
    .find((e): e is ApiError => e instanceof ApiError && e.code === 'objects_unavailable')
  const objects = objectLists.flatMap((q) => q.data ?? [])
  const schemaValues = watch('schemas')
  const allSchemas = watch('all_schemas')
  const tableOptions: MultiOption[] = [
    ...new Map(
      objects
        .filter((o) => allSchemas || schemaValues.includes(o.schema))
        .map((o): [string, MultiOption] => [`${o.schema}.${o.table}`, { value: `${o.schema}.${o.table}`, label: `${o.schema}.${o.table}` }]),
    ).values(),
  ]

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
    listField: 'users' | 'agent_ids' | 'server_ids' | 'schemas' | 'tables',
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

  // 스키마·테이블 칸. 목록을 불러오지 못하면 쉼표로 직접 입력하게 바꾼다
  const scopeField = (
    label: string,
    allField: 'all_schemas' | 'all_tables',
    listField: 'schemas' | 'tables',
    options: MultiOption[],
    allLabel: string,
    placeholder: string,
  ) =>
    // 목록을 쓸 때는 targetField가 라벨과 오류를 한 번만 그린다. 직접 입력일 때만 여기서 그린다
    textOnly ? (
      <div className="grid gap-1.5">
        <Label htmlFor={listField}>{label}</Label>
        <Controller
          control={control}
          name={listField}
          render={({ field }) => (
            <div className="grid gap-2">
              <TextListInput id={listField} value={field.value} onChange={field.onChange} placeholder={placeholder}
                invalid={!!errors[listField]} />
              <label className="flex items-center gap-2 text-xs">
                <Switch checked={watch(allField)} onCheckedChange={(checked) => setValue(allField, checked, { shouldValidate: formState.isSubmitted })} />
                {allLabel}
              </label>
            </div>
          )}
        />
        <FieldError message={errors[listField]?.message} />
      </div>
    ) : (
      targetField(label, allField, listField, options, allLabel)
    )

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex flex-col gap-4 overflow-hidden sm:max-w-xl" {...guard.contentProps}>
        <DialogHeader className="shrink-0">
          <DialogTitle>{policy ? '접근 정책 수정' : '새 접근 정책'}</DialogTitle>
          <DialogDescription>누가 어떤 에이전트로 어떤 대상 서버의 어떤 테이블에 어느 수준까지 접근할 수 있는지 정합니다.</DialogDescription>
        </DialogHeader>

        {/* 입력 칸만 스크롤된다. 제목과 저장·취소 버튼은 항상 보인다 */}
        <div className="-mx-6 min-h-0 flex-1 overflow-y-auto px-6">
          <form id="policy-form" onSubmit={submit} className="grid gap-5" noValidate>
            <div className="grid gap-1.5">
              <Label htmlFor="name">정책 이름</Label>
              <Input id="name" placeholder="예: 연구개발팀 작업 테이블 조회" {...register('name')} />
              <FieldError message={errors.name?.message} />
            </div>
  
            <div className="grid gap-1.5">
              <Label>권한 수준</Label>
              <Controller
                control={control}
                name="permission_level"
                render={({ field }) => (
                  <div className="grid grid-cols-2 gap-2" role="radiogroup">
                    {PERMISSION_LEVELS.map((level) => {
                      const selected = field.value === level.value
                      const tone = {
                        deny: 'border-deny bg-deny/10 text-deny',
                        neutral: 'border-foreground/40 bg-muted text-foreground',
                        write: 'border-blue-500 bg-blue-500/10 text-blue-700 dark:text-blue-300',
                        admin: 'border-violet-500 bg-violet-500/10 text-violet-700 dark:text-violet-300',
                      }[level.tone]
                      return (
                        <button
                          key={level.value}
                          type="button"
                          role="radio"
                          aria-checked={selected}
                          onClick={() => field.onChange(level.value as PermissionLevel)}
                          className={cn(
                            'grid gap-0.5 rounded-md border px-3 py-2 text-left transition-colors',
                            selected ? tone : 'text-muted-foreground hover:bg-muted',
                          )}
                        >
                          <span className="text-sm font-medium">{level.label} <span className="font-mono text-[11px] opacity-70">{level.value}</span></span>
                          <span className="text-xs leading-snug opacity-80">{level.description}</span>
                        </button>
                      )
                    })}
                  </div>
                )}
              />
              <p className="text-muted-foreground text-xs">권한 변경(GRANT 등)과 COPY는 어떤 수준에서도 차단됩니다.</p>
            </div>
  
            {targetField('사용자 · 부서', 'all_users', 'users', userOptions, '전체 사용자')}
            {targetField('에이전트', 'all_agents', 'agent_ids', agentOptions, '전체 에이전트')}
            {targetField('대상 서버', 'all_servers', 'server_ids', serverOptions, '전체 서버')}
  
            {scopeField('테이블', 'all_tables', 'tables', tableOptions, '전체 테이블', '예: public.tasks, public.expenses')}
            {policy && !policy.all_schemas && (
              <p className="text-muted-foreground -mt-3 text-xs">
                이 정책은 스키마 {policy.schema_names.join(', ')}로 제한되어 있습니다. 스키마 칸을 뺐어도 이 범위는 그대로 유지됩니다.
              </p>
            )}
            {servers.length === 0 && (
              <p className="text-muted-foreground -mt-3 text-xs">
                등록된 대상 서버가 없습니다. 대상 서버 화면에서 먼저 등록하세요. 데이터베이스 이름은 업무 DB 이름과 같아야 합니다.
              </p>
            )}
            {textOnly && objectError && (
              <p className="text-deny -mt-3 text-xs">테이블 목록을 가져오지 못해 직접 입력으로 바뀌었습니다. {objectError.message}</p>
            )}
            {!textOnly && servers.length > 0 && scopeServerIds.length === 0 && (
              <p className="text-muted-foreground -mt-3 text-xs">대상 서버를 고르면 테이블 목록이 나옵니다.</p>
            )}
  
            <div className="grid grid-cols-[9rem_1fr] items-start gap-3">
              <div className="grid gap-1.5">
                <Label htmlFor="priority">우선순위</Label>
                <Input id="priority" type="number" min={0} max={10000} {...register('priority', { valueAsNumber: true })} />
                <FieldError message={errors.priority?.message} />
              </div>
              <p className="text-muted-foreground pt-7 text-xs leading-relaxed">
                여러 정책이 겹치면 숫자가 가장 작은 정책이 정합니다. 같은 숫자면 낮은 권한 수준이 이깁니다.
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
        </div>

        <DialogFooter className="shrink-0">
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
