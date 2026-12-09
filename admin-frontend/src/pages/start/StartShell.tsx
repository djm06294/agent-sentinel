/** 첫 화면·사용자 화면 공통 틀 (관리자 메뉴 없음) */
import { ShieldCheck } from 'lucide-react'
import type { ReactNode } from 'react'
import { Controller, type Control, type FieldValues, type Path } from 'react-hook-form'

import { FieldError } from '@/components/common'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { DEPARTMENTS } from '@/lib/api'

export function StartShell({ subtitle, actions, children }: { subtitle?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="bg-muted/40 flex min-h-svh flex-col">
      <header className="bg-sidebar flex h-14 items-center gap-2 px-6">
        <ShieldCheck className="size-5 text-white" />
        <span className="font-semibold tracking-tight text-white">Agent Sentinel</span>
        {subtitle && <span className="ml-2 text-sm text-white/50">{subtitle}</span>}
        <div className="ml-auto">{actions}</div>
      </header>
      <main className="flex flex-1 items-start justify-center px-4 py-12">{children}</main>
    </div>
  )
}

/** 정해진 부서 목록에서 고르는 칸 (등록·로그인 공용) */
export function DepartmentField<F extends FieldValues>({ control, error }: { control: Control<F>; error?: string }) {
  return (
    <div className="grid gap-1.5">
      <Label htmlFor="department">부서</Label>
      <Controller
        control={control}
        name={'department' as Path<F>}
        render={({ field }) => (
          <Select value={field.value} onValueChange={field.onChange}>
            <SelectTrigger id="department" className="w-full" aria-invalid={!!error}>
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
      <FieldError message={error} />
    </div>
  )
}
