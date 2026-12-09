/**
 * 여러 개를 고르는 드롭다운. allLabel을 주면 맨 위에 "전체" 항목이 생긴다.
 * 전체가 켜진 상태에서 개별 항목을 고르면 전체는 꺼지고 그 항목만 고른 상태가 된다.
 * 항목에 group을 주면 그룹별로 나눠 보여준다 (예: 사용자 / 부서).
 */
import { CheckIcon, ChevronDownIcon } from 'lucide-react'
import { DropdownMenu } from 'radix-ui'

import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

export interface MultiOption {
  value: string
  label: string
  hint?: string
  group?: string
  inactive?: boolean
}

interface Props {
  id?: string
  options: MultiOption[]
  value: string[]
  onChange: (value: string[]) => void
  allLabel?: string
  all?: boolean
  onAllChange?: (all: boolean) => void
  placeholder?: string
  invalid?: boolean
}

export function MultiSelect({ id, options, value, onChange, allLabel, all = false, onAllChange, placeholder, invalid }: Props) {
  const labelOf = (v: string) => options.find((o) => o.value === v)?.label ?? v
  const toggle = (v: string) => onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v])
  // 전체가 켜져 있으면 전체를 끄고, 고른 항목만 남긴다
  const pick = (v: string) => {
    if (all) {
      onAllChange?.(false)
      onChange([v])
    } else {
      toggle(v)
    }
  }
  const groups = [...new Set(options.map((o) => o.group ?? ''))]

  return (
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger
        id={id}
        aria-invalid={invalid}
        className={cn(
          'border-input dark:bg-input/30 flex min-h-9 w-full items-center gap-1.5 rounded-md border bg-transparent px-3 py-1.5 text-left text-sm shadow-xs outline-none',
          'focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px]',
          'aria-invalid:border-destructive aria-invalid:ring-destructive/20',
        )}
      >
        <span className="flex flex-1 flex-wrap gap-1">
          {all ? (
            <Badge variant="secondary">{allLabel}</Badge>
          ) : value.length ? (
            value.map((v) => (
              <Badge key={v} variant="outline">
                {labelOf(v)}
              </Badge>
            ))
          ) : (
            <span className="text-muted-foreground">{options.length ? (placeholder ?? '선택하세요') : '선택할 항목이 없습니다'}</span>
          )}
        </span>
        <ChevronDownIcon className="size-4 opacity-50" />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="start"
          sideOffset={4}
          className="bg-popover text-popover-foreground z-50 max-h-72 min-w-(--radix-dropdown-menu-trigger-width) overflow-y-auto rounded-md border p-1 shadow-md"
        >
          {allLabel && onAllChange && (
            <>
              <Item checked={all} onSelect={() => onAllChange(!all)} label={allLabel} />
              <DropdownMenu.Separator className="bg-border -mx-1 my-1 h-px" />
            </>
          )}
          {groups.map((group) => (
            <DropdownMenu.Group key={group}>
              {group && <DropdownMenu.Label className="text-muted-foreground px-2 py-1 text-xs">{group}</DropdownMenu.Label>}
              {options
                .filter((o) => (o.group ?? '') === group)
                .map((o) => (
                  <Item
                    key={o.value}
                    checked={!all && value.includes(o.value)}
                    onSelect={() => pick(o.value)}
                    label={o.label}
                    hint={o.hint}
                    inactive={o.inactive}
                  />
                ))}
            </DropdownMenu.Group>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  )
}

function Item(p: { checked: boolean; onSelect: () => void; label: string; hint?: string; inactive?: boolean }) {
  return (
    <DropdownMenu.CheckboxItem
      checked={p.checked}
      // 여러 개를 연달아 고를 수 있도록 선택해도 닫지 않는다
      onSelect={(e) => {
        e.preventDefault()
        p.onSelect()
      }}
      className="focus:bg-accent relative flex cursor-default items-center gap-2 rounded-sm py-1.5 pr-2 pl-8 text-sm outline-none select-none data-disabled:opacity-50"
    >
      <span className="absolute left-2 flex size-4 items-center justify-center">
        <DropdownMenu.ItemIndicator>
          <CheckIcon className="size-4" />
        </DropdownMenu.ItemIndicator>
      </span>
      {p.label}
      {p.hint && <span className="text-muted-foreground font-mono text-xs">{p.hint}</span>}
      {p.inactive && <span className="text-muted-foreground text-xs">(비활성)</span>}
    </DropdownMenu.CheckboxItem>
  )
}
