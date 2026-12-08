import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { placeDirectOrder } from "@/api/orders";
import type { ExecutionOrderItem, ExecutionResult } from "@/api/rebalancing";
import { extractErrorMessage, getHttpStatus } from "@/utils/error";
import { invalidateRebalancingHistoryData } from "@/utils/queryInvalidation";
import { randomId } from "@/utils/platform";
import { triggerHaptic } from "./useHaptic";

export const DIRECT_ORDER_UNCERTAIN_MESSAGE =
  "주문 접수 여부를 확인하지 못했습니다. 리밸런싱 › 이력과 증권사 앱에서 주문 내역을 확인한 뒤 다시 진행해주세요.";

/**
 * 계좌별 직접 주문(plans/208) — 멱등 키 규칙은 리밸런싱 실행(`useRebalancingExecution`)과 같다.
 * - 409: 같은 키가 이미 처리됨 → 접수 불명으로 보고 키를 유지(다시 눌러도 중복 주문 안 됨)
 * - 그 밖의 4xx: 주문이 나가지 않음 → 고쳐서 다시 낼 수 있게 새 키
 * - 5xx·네트워크: 접수 불명 → 키 유지, 이력 갱신
 * 성공하면 다음 주문을 위해 새 키를 쓴다.
 */
export function useDirectOrder(accountId: string) {
  const queryClient = useQueryClient();
  // 창을 연 동안 같은 키 — 응답을 못 받고 다시 눌러도 서버가 같은 주문으로 알아본다
  const [initialKey] = useState(() => randomId());
  const keyRef = useRef(initialKey);
  const [isPending, setIsPending] = useState(false);
  const [results, setResults] = useState<ExecutionResult[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uncertain, setUncertain] = useState(false);

  async function submit(order: ExecutionOrderItem): Promise<void> {
    if (isPending || uncertain) return;
    setIsPending(true);
    setError(null);
    try {
      const res = await placeDirectOrder({
        account_id: accountId,
        order,
        idempotency_key: keyRef.current,
      });
      keyRef.current = randomId();
      setResults(res);
      void triggerHaptic("success");
      await invalidateRebalancingHistoryData(queryClient);
    } catch (e: unknown) {
      void triggerHaptic("error");
      const status = getHttpStatus(e);
      if (status === 409 && /이미 접수된 주문/.test(extractErrorMessage(e, ""))) {
        setUncertain(true);
        setError(extractErrorMessage(e, DIRECT_ORDER_UNCERTAIN_MESSAGE));
      } else if (status !== undefined && status >= 400 && status < 500) {
        // 검증·차단(운영 서버의 키움 주문 409 포함)은 주문이 나가지 않았다 — 새 키로 다시 낼 수 있게
        keyRef.current = randomId();
        setError(extractErrorMessage(e, "주문을 접수하지 못했습니다."));
      } else {
        setUncertain(true);
        setError(DIRECT_ORDER_UNCERTAIN_MESSAGE);
        void invalidateRebalancingHistoryData(queryClient);
      }
    } finally {
      setIsPending(false);
    }
  }

  /** 결과 화면에서 "새 주문" — 이전 결과·오류를 지운다(키는 성공 때 이미 바뀌었다) */
  function reset() {
    setResults(null);
    setError(null);
  }

  return { submit, reset, isPending, results, error, uncertain };
}
