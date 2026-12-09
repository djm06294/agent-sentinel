/**
 * 웹사이트 첫 화면. 관리자인지 사용자인지 고른다.
 * - 관리자: 아이디·비밀번호로 로그인 → 관리자 콘솔
 * - 사용자: 처음이면 등록(사용자 ID·이름·부서·사용할 에이전트), 이미 등록했으면 사용자 ID·이름·부서로 로그인 → 사용자 화면(/me)
 */
import { zodResolver } from '@hookform/resolvers/zod'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, KeyRound, UserRound } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Controller, useForm } from 'react-hook-form'
import { useNavigate } from 'react-router'

import { FieldError } from '@/components/common'
import { MultiSelect } from '@/components/MultiSelect'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { api, errorMessage } from '@/lib/api'
import { keys } from '@/lib/queries'
import {
  adminLoginSchema,
  userLoginSchema,
  userSchema,
  type AdminLoginForm,
  type UserForm,
  type UserLoginForm,
} from '@/lib/schemas'
import { cn } from '@/lib/utils'
import { DepartmentField, StartShell } from '@/pages/start/StartShell'

type Role = 'admin' | 'user' | null

export function LandingPage() {
  const [role, setRole] = useState<Role>(null)
  return (
    <StartShell>
      <div className="w-full max-w-md">
        {role === null ? (
          <div className="grid gap-6">
            <div className="text-center">
              <h1 className="text-xl font-semibold tracking-tight">Agent Sentinel</h1>
              <p className="text-muted-foreground mt-1 text-sm">AI 에이전트의 업무 DB 접근을 관리합니다. 어떤 분인가요?</p>
            </div>
            <RoleCard
              icon={<KeyRound className="size-5" />}
              title="관리자"
              description="접근 정책·사용자 승인·행동 로그를 관리합니다."
              onClick={() => setRole('admin')}
            />
            <RoleCard
              icon={<UserRound className="size-5" />}
              title="사용자"
              description="에이전트로 업무 DB를 쓰려면 등록하거나, 등록한 정보로 로그인합니다."
              onClick={() => setRole('user')}
            />
          </div>
        ) : (
          <div className="bg-card rounded-lg border p-8 shadow-sm">
            <button
              type="button"
              onClick={() => setRole(null)}
              className="text-muted-foreground hover:text-foreground mb-4 flex items-center gap-1 text-sm"
            >
              <ArrowLeft className="size-4" /> 처음으로
            </button>
            {role === 'admin' ? <AdminLogin /> : <UserAccess />}
          </div>
        )}
      </div>
    </StartShell>
  )
}

function RoleCard({ icon, title, description, onClick }: { icon: ReactNode; title: string; description: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="bg-card hover:border-primary/60 hover:bg-accent/40 flex items-start gap-4 rounded-lg border p-5 text-left shadow-sm transition-colors"
    >
      <span className="bg-muted text-foreground mt-0.5 rounded-md p-2">{icon}</span>
      <span>
        <span className="block font-semibold">{title}</span>
        <span className="text-muted-foreground mt-0.5 block text-sm">{description}</span>
      </span>
    </button>
  )
}

function FormError({ message }: { message: string | null }) {
  return message ? <p className="text-deny bg-deny/5 rounded-md px-3 py-2 text-sm">{message}</p> : null
}

function AdminLogin() {
  const navigate = useNavigate()
  const client = useQueryClient()
  const [serverError, setServerError] = useState<string | null>(null)
  const { register, handleSubmit, formState } = useForm<AdminLoginForm>({
    resolver: zodResolver(adminLoginSchema),
    defaultValues: { username: '', password: '' },
  })
  const { errors, isSubmitting } = formState

  const submit = handleSubmit(async ({ username, password }) => {
    setServerError(null)
    try {
      await api.admin.login(username.trim(), password)
      await client.invalidateQueries({ queryKey: keys.adminSession })
      navigate('/policies')
    } catch (error) {
      setServerError(errorMessage(error))
    }
  })

  return (
    <>
      <h1 className="text-lg font-semibold">관리자 로그인</h1>
      <p className="text-muted-foreground mt-1 mb-6 text-sm">관리자 콘솔 아이디와 비밀번호를 입력하세요.</p>
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <div className="grid gap-1.5">
          <Label htmlFor="username">아이디</Label>
          <Input id="username" autoComplete="username" aria-invalid={!!errors.username} {...register('username')} />
          <FieldError message={errors.username?.message} />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="password">비밀번호</Label>
          <Input
            id="password"
            type="password"
            autoComplete="current-password"
            aria-invalid={!!errors.password}
            {...register('password')}
          />
          <FieldError message={errors.password?.message} />
        </div>
        <FormError message={serverError} />
        <Button type="submit" className="mt-2" disabled={isSubmitting}>
          {isSubmitting ? '확인 중…' : '로그인'}
        </Button>
      </form>
    </>
  )
}

function UserAccess() {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  return (
    <>
      <h1 className="text-lg font-semibold">사용자</h1>
      <div className="bg-muted mt-4 mb-6 grid grid-cols-2 gap-1 rounded-md p-1" role="tablist">
        {(
          [
            ['login', '로그인'],
            ['register', '처음 등록'],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={mode === value}
            onClick={() => setMode(value)}
            className={cn(
              'rounded px-3 py-1.5 text-sm font-medium transition-colors',
              mode === value ? 'bg-card shadow-sm' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {label}
          </button>
        ))}
      </div>
      {mode === 'login' ? <UserLogin /> : <UserRegister />}
    </>
  )
}

/** 로그인·등록에 성공하면 사용자 정보를 캐시에 넣고 사용자 화면으로 간다 */
function useEnterUserPage() {
  const navigate = useNavigate()
  const client = useQueryClient()
  return (profile: Awaited<ReturnType<typeof api.self.me>>) => {
    client.setQueryData(keys.self, profile)
    navigate('/me')
  }
}

function UserLogin() {
  const enter = useEnterUserPage()
  const [serverError, setServerError] = useState<string | null>(null)
  const { register, control, handleSubmit, formState } = useForm<UserLoginForm>({
    resolver: zodResolver(userLoginSchema),
    defaultValues: { id: '', name: '', department: '' },
  })
  const { errors, isSubmitting } = formState

  const submit = handleSubmit(async (values) => {
    setServerError(null)
    try {
      enter(await api.self.login(values as UserLoginForm))
    } catch (error) {
      setServerError(errorMessage(error))
    }
  })

  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <p className="text-muted-foreground -mt-2 text-sm">등록할 때 입력한 사용자 ID·이름·부서를 그대로 입력하세요.</p>
      <div className="grid gap-1.5">
        <Label htmlFor="id">사용자 ID</Label>
        <Input id="id" autoComplete="username" aria-invalid={!!errors.id} {...register('id')} />
        <FieldError message={errors.id?.message} />
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="name">이름</Label>
        <Input id="name" aria-invalid={!!errors.name} {...register('name')} />
        <FieldError message={errors.name?.message} />
      </div>
      <DepartmentField control={control} error={errors.department?.message} />
      <FormError message={serverError} />
      <Button type="submit" className="mt-2" disabled={isSubmitting}>
        {isSubmitting ? '확인 중…' : '로그인'}
      </Button>
    </form>
  )
}

function UserRegister() {
  const enter = useEnterUserPage()
  const agents = useQuery({ queryKey: keys.selfAgents, queryFn: api.self.agents }).data ?? []
  const [serverError, setServerError] = useState<string | null>(null)
  const { register, control, handleSubmit, formState } = useForm<UserForm>({
    resolver: zodResolver(userSchema),
    defaultValues: { id: '', name: '', department: '', agent_ids: [] },
  })
  const { errors, isSubmitting } = formState

  const submit = handleSubmit(async (values) => {
    setServerError(null)
    try {
      enter(await api.self.register(values as UserForm))
    } catch (error) {
      setServerError(errorMessage(error))
    }
  })

  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <p className="text-muted-foreground -mt-2 text-sm">
        등록하면 관리자가 확인 후 승인하고 접근 정책을 정합니다. 그 뒤부터 에이전트로 업무 DB를 쓸 수 있습니다.
      </p>
      <div className="grid gap-1.5">
        <Label htmlFor="id">사용자 ID</Label>
        <Input id="id" placeholder="kim.juyoung" aria-invalid={!!errors.id} {...register('id')} />
        {errors.id ? (
          <FieldError message={errors.id.message} />
        ) : (
          <p className="text-muted-foreground text-xs">로그인할 때 씁니다. 등록 후에는 바꿀 수 없습니다.</p>
        )}
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="name">이름</Label>
        <Input id="name" placeholder="김주영" aria-invalid={!!errors.name} {...register('name')} />
        <FieldError message={errors.name?.message} />
      </div>
      <DepartmentField control={control} error={errors.department?.message} />
      <div className="grid gap-1.5">
        <Label htmlFor="agent_ids">사용할 에이전트</Label>
        <Controller
          control={control}
          name="agent_ids"
          render={({ field }) => (
            <MultiSelect
              id="agent_ids"
              options={agents.map((a) => ({ value: a.id, label: a.name }))}
              value={field.value}
              onChange={field.onChange}
              placeholder={agents.length ? '선택하세요' : '선택할 에이전트가 없습니다'}
              invalid={!!errors.agent_ids}
            />
          )}
        />
        <FieldError message={errors.agent_ids?.message} />
      </div>
      <FormError message={serverError} />
      <Button type="submit" className="mt-2" disabled={isSubmitting}>
        {isSubmitting ? '등록 중…' : '등록'}
      </Button>
    </form>
  )
}
