import { Badge } from '@/components/ui/badge'
import { LOG_STATUS_LABEL, type LogStatus } from '@/lib/logs'
import { cn } from '@/lib/utils'

export function LogStatusBadge({ status }: { status: LogStatus }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        status === 'success' && 'bg-allow/10 text-allow border-allow/30',
        status === 'failure' && 'border-foreground/30',
        status === 'denied' && 'bg-deny/10 text-deny border-deny/30',
      )}
    >
      {LOG_STATUS_LABEL[status]}
    </Badge>
  )
}
