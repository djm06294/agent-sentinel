/**
 * 사용자 자가 등록 페이지. 관리자 콘솔 메뉴 밖의 독립 화면이다.
 * 사용자가 본인의 ID·이름·부서·사용할 에이전트를 등록하면, 관리자가 접근 정책 화면에서 권한을 부여한다.
 */
import { zodResolver } from '@hookform/resolvers/zod'
import { useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { Controller, useForm } from 'react-hook-form'

import { FieldError } from '@/components/common'
import { MultiSelect } from '@/components/MultiSelect'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, DEPARTMENTS, errorMessage, type AgentUser, type AgentUserInput } from '@/lib/api'
import { keys, useAgents } from '@/lib/queries'
import { userSchema, type UserForm } from '@/lib/schemas'

const empty: UserForm = { id: '', name: '', department: '', agent_ids: [] }

export function RegisterPage() {
  const client = useQueryClient()
  // 비활성 에이전트는 어차피 차단되므로 고를 수 없게 한다
  const agents = (useAgents().data ?? []).filter((a) => a.is_active)
  const [done, setDone] = useState<AgentUser | null>(null)
  const [serverError, setServerError] = useState<string | null>(null)

  const { register, control, handleSubmit, reset, formState } = useForm<UserForm>({
    resolver: zodResolver(userSchema),
    defaultValues: empty,
  })
  const { errors, isSubmitting } = formState

  const submit = handleSubmit(async (values) => {
    setServerError(null)
    try {
      const user = await api.users.create({ ...(values as AgentUserInput), is_active: true })
      await client.invalidateQueries({ queryKey: keys.users })
      setDone(user)
      reset(empty)
    } catch (error) {
      setServerError(errorMessage(error))
    }
  })

  const agentName = (id: string) => agents.find((a) => a.id === id)?.name ?? id

  return (
    <div className="bg-muted/40 flex min-h-svh flex-col">
      <header className="bg-sidebar flex h-14 items-center gap-2 px-6">
        <ShieldCheck className="size-5 text-white" />
        <span className="font-semibold tracking-tight text-white">Agent Sentinel</span>
        <span className="ml-2 text-sm text-white/50">사용자 등록</span>
      </header>

      <main className="flex flex-1 items-start justify-center px-4 py-12">
        <div className="bg-card w-full max-w-md rounded-lg border p-8 shadow-sm">
          {done ? (
            <div className="grid gap-5 text-center">
              <CheckCircle2 className="text-allow mx-auto size-10" />
              <div>
                <h1 className="text-lg font-semibold">등록했습니다</h1>
                <p className="text-muted-foreground mt-1 text-sm">
                  관리자가 접근 정책을 설정하면 에이전트로 업무 DB를 사용할 수 있습니다.
                </p>
              </div>
              <dl className="bg-muted/50 grid grid-cols-[6rem_1fr] gap-y-1.5 rounded-md p-4 text-left text-sm">
                <dt className="text-muted-foreground">사용자 ID</dt>
                <dd className="font-mono">{done.id}</dd>
                <dt className="text-muted-foreground">이름</dt>
                <dd>{done.name}</dd>
                <dt className="text-muted-foreground">부서</dt>
                <dd>{done.department}</dd>
                <dt className="text-muted-foreground">에이전트</dt>
                <dd>{done.agent_ids.map(agentName).join(', ')}</dd>
              </dl>
              <Button variant="outline" onClick={() => setDone(null)}>
                다른 사용자 등록
              </Button>
            </div>
          ) : (
            <>
              <h1 className="text-lg font-semibold">사용자 등록</h1>
              <p className="text-muted-foreground mt-1 mb-6 text-sm">
                AI 에이전트로 업무 DB를 쓰려면 먼저 본인을 등록하세요. 접근 권한은 관리자가 부여합니다.
              </p>
              <form onSubmit={submit} className="grid gap-4" noValidate>
                <div className="grid gap-1.5">
                  <Label htmlFor="id">사용자 ID</Label>
                  <Input id="id" placeholder="kim.juyoung" aria-invalid={!!errors.id} {...register('id')} />
                  {errors.id ? (
                    <FieldError message={errors.id.message} />
                  ) : (
                    <p className="text-muted-foreground text-xs">
                      Gateway 설정의 사용자 ID와 같은 값입니다. 등록 후에는 바꿀 수 없습니다.
                    </p>
                  )}
                </div>

                <div className="grid gap-1.5">
                  <Label htmlFor="name">이름</Label>
                  <Input id="name" placeholder="김주영" aria-invalid={!!errors.name} {...register('name')} />
                  <FieldError message={errors.name?.message} />
                </div>

                <div className="grid gap-1.5">
                  <Label htmlFor="department">부서</Label>
                  <Controller
                    control={control}
                    name="department"
                    render={({ field }) => (
                      <Select value={field.value} onValueChange={field.onChange}>
                        <SelectTrigger id="department" className="w-full" aria-invalid={!!errors.department}>
                          <SelectValue placeholder="선택하세요" />
                        </SelectTrigger>
                        <SelectContent>
                          {DEPARTMENTS.map((d) => (
                            <SelectItem key={d} value={d}>
                              {d}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    )}
                  />
                  <FieldError message={errors.department?.message} />
                </div>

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

                {serverError && <p className="text-deny bg-deny/5 rounded-md px-3 py-2 text-sm">{serverError}</p>}

                <Button type="submit" className="mt-2" disabled={isSubmitting}>
                  {isSubmitting ? '등록 중…' : '등록'}
                </Button>
              </form>
            </>
          )}
        </div>
      </main>
    </div>
  )
}
