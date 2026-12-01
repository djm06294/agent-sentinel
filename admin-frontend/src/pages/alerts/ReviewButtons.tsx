import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { alertsApi, type Alert, type AlertStatus } from '@/lib/alerts'
import { errorMessage } from '@/lib/api'
import { keys } from '@/lib/queries'

const SAVED: Record<AlertStatus, string> = {
  normal: '정상으로 판정했습니다. 다음 날부터 평소 행동에 반영됩니다.',
  suspicious: '이상으로 판정했습니다. 차단이 필요하면 사용자·에이전트를 비활성화하세요.',
  open: '판정을 취소했습니다.',
}

/** 미판정이면 정상·이상 버튼, 판정했으면 판정 취소 버튼 */
export function ReviewButtons({ alert, size = 'sm' }: { alert: Alert; size?: 'sm' | 'xs' }) {
  const client = useQueryClient()
  const review = useMutation({
    mutationFn: (status: AlertStatus) => alertsApi.review(alert.alert_id, status),
    onSuccess: (_, status) => {
      toast.success(SAVED[status])
      return client.invalidateQueries({ queryKey: keys.alerts })
    },
    onError: (error) => toast.error(errorMessage(error)),
  })

  if (alert.status !== 'open') {
    return (
      <Button variant="ghost" size={size} disabled={review.isPending} onClick={() => review.mutate('open')}>
        판정 취소
      </Button>
    )
  }
  return (
    <div className="flex gap-1.5">
      <Button variant="outline" size={size} disabled={review.isPending} onClick={() => review.mutate('normal')}>
        정상
      </Button>
      <Button
        variant="outline"
        size={size}
        disabled={review.isPending}
        className="text-deny border-deny/40 hover:bg-deny/10 hover:text-deny"
        onClick={() => review.mutate('suspicious')}
      >
        이상
      </Button>
    </div>
  )
}
