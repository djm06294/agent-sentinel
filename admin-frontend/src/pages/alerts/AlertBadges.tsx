import { Badge } from '@/components/ui/badge'
import { STATUS_LABEL, alertName, type Alert, type AlertStatus } from '@/lib/alerts'
import { cn } from '@/lib/utils'

export function RuleBadge({ alert }: { alert: Alert }) {
  return (
    <Badge variant="outline" className="font-normal">
      {alertName(alert)}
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
