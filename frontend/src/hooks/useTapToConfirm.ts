import { useCallback, useState } from "react";
import { TAP_TO_CONFIRM_WINDOW_MS } from "@/constants/timers";
import { useLatestRef } from "@/hooks/useLatestRef";
import { useTimeout } from "@/hooks/useTimeout";

/**
 * "한 번 더 누르면 실행" 2단계 확인 — 첫 탭은 확인 상태로 바꾸고 `windowMs` 안의 두 번째 탭에서 `onConfirm`.
 * 시간이 지나면 확인 상태가 풀린다. 반환값은 `[확인 대기 중, 탭 핸들러]`.
 * 되돌릴 수 없는 금융 동작(실주문·기록 삭제)은 이것 대신 `ConfirmModal`(무엇이 일어나는지 문구 포함)을 쓴다.
 */
export function useTapToConfirm(
  onConfirm: () => void,
  windowMs: number = TAP_TO_CONFIRM_WINDOW_MS,
): [boolean, () => void] {
  const [armed, setArmed] = useState(false);
  const scheduleTimeout = useTimeout();
  const onConfirmRef = useLatestRef(onConfirm);

  const handleTap = useCallback(() => {
    if (!armed) {
      setArmed(true);
      scheduleTimeout(() => setArmed(false), windowMs);
      return;
    }
    onConfirmRef.current();
  }, [armed, onConfirmRef, scheduleTimeout, windowMs]);

  return [armed, handleTap];
}
