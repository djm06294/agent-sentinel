import { Badge } from '@/components/ui/badge'
import { RULES, STATUS_LABEL, type AlertStatus, type RuleId } from '@/lib/alerts'
import { cn } from '@/lib/utils'

export function RuleBadge({ rule }: { rule: RuleId }) {
  return (
    <Badge variant="outline" className="font-normal">
      {RULES[rule].name}
    </Badge>
  )
}

export function StatusBadge({ status }: { status: AlertStatus }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        status === 'open' && 'border-foreground/30 font-semibold',
        status === 'normal' && 'bg-allow/10 text-allow border-allow/30',
        status === 'suspicious' && 'bg-deny/10 text-deny border-deny/30',
      )}
    >
      {STATUS_LABEL[status]}
    </Badge>
  )
}
