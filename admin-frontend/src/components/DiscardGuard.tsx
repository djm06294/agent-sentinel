/**
 * 등록·수정 창 바깥을 누르거나 ESC를 눌렀을 때 바로 닫지 않고 취소할지 묻는다 (입력 내용 보호).
 * 취소·X 버튼은 사용자가 직접 고른 동작이므로 묻지 않고 닫는다.
 */
import { useState } from 'react'

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'

export function useDiscardGuard(close: () => void, editing: boolean) {
  const [asking, setAsking] = useState(false)
  const ask = (event: Event) => {
    event.preventDefault()
    setAsking(true)
  }
  const action = editing ? '수정' : '등록'

  return {
    /** DialogContent에 펼쳐 넣는다 */
    contentProps: { onInteractOutside: ask, onEscapeKeyDown: ask },
    confirm: (
      <AlertDialog open={asking} onOpenChange={setAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{action}을 취소할까요?</AlertDialogTitle>
            <AlertDialogDescription>입력한 내용은 저장되지 않습니다.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>계속 작성</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={close}>
              {action} 취소
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    ),
  }
}
