import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { placeDirectOrder } from "@/api/orders";
import type { ExecutionOrderItem, ExecutionResult } from "@/api/rebalancing";
import { extractErrorMessage, getErrorCode, getHttpStatus } from "@/utils/error";
import { invalidateRebalancingHistoryData } from "@/utils/queryInvalidation";
import { randomId } from "@/utils/platform";
import { triggerHaptic } from "./useHaptic";

export const DIRECT_ORDER_UNCERTAIN_MESSAGE =
  "주문 접수 여부를 확인하지 못했습니다. 리밸런싱 › 이력과 증권사 앱에서 주문 내역을 확인한 뒤 다시 진행해주세요.";

/** 백엔드 `OrderAlreadyAcceptedError.code` — 같은 멱등 키가 이미 처리됨 */
export const ORDER_ALREADY_ACCEPTED_CODE = "ORDER_ALREADY_ACCEPTED";

interface OrderSession {
  key: string;
  uncertain: boolean;
  error: string | null;
}

/**
 * 계좌별 멱등 키·접수 불명 상태 — 모달은 닫으면 언마운트되므로 훅 상태만 두면 5xx 뒤 닫았다 다시 열 때 새 키로
 * 같은 주문을 또 낼 수 있었다(plans/212 A5). 앱을 다시 열기 전까지(모듈 수명) 유지한다.
 */
const sessions = new Map<string, OrderSession>();

/** 테스트 전용 — 모듈 상태 초기화 */
export function resetDirectOrderSessions() {
  sessions.clear();
}

/**
 * 계좌별 직접 주문(plans/208) — 멱등 키 규칙은 리밸런싱 실행(`useRebalancingExecution`)과 같다.
 * - 409 + `ORDER_ALREADY_ACCEPTED`: 같은 키가 이미 처리됨 → 접수 불명으로 보고 키를 유지(다시 눌러도 중복 주문 안 됨)
 * - 그 밖의 4xx(운영 서버의 키움 차단 409 포함): 주문이 나가지 않음 → 고쳐서 다시 낼 수 있게 새 키
 * - 5xx·네트워크: 접수 불명 → 키 유지, 이력 갱신
 * 성공하면 다음 주문을 위해 새 키를 쓴다. 접수 불명은 사용자가 이력을 확인했다고 누를 때(`acknowledgeUncertain`)만 풀린다.
 */
export function useDirectOrder(accountId: string) {
  const queryClient = useQueryClient();
  const [saved] = useState(() => sessions.get(accountId));
  const [initialKey] = useState(() => saved?.key ?? randomId());
  const keyRef = useRef(initialKey);
  const [isPending, setIsPending] = useState(false);
  const [results, setResults] = useState<ExecutionResult[] | null>(null);
  const [error, setError] = useState<string | null>(saved?.error ?? null);
  const [uncertain, setUncertain] = useState(saved?.uncertain ?? false);

  function markUncertain(message: string) {
    setUncertain(true);
    setError(message);
    sessions.set(accountId, { key: keyRef.current, uncertain: true, error: message });
  }

  function renewKey() {
    keyRef.current = randomId();
    sessions.delete(accountId);
  }

  /** 접수 응답(결과 목록)을 돌려준다 — 실패·접수 불명이면 null */
  async function submit(order: ExecutionOrderItem): Promise<ExecutionResult[] | null> {
    if (isPending || uncertain) return null;
    setIsPending(true);
    setError(null);
    // 응답 전에 창을 닫아도 같은 키로 다시 낼 수 있게 먼저 기록한다
    sessions.set(accountId, { key: keyRef.current, uncertain: false, error: null });
    try {
      const res = await placeDirectOrder({
        account_id: accountId,
        order,
        idempotency_key: keyRef.current,
      });
      renewKey();
      setResults(res);
      void triggerHaptic("success");
      await invalidateRebalancingHistoryData(queryClient);
      return res;
    } catch (e: unknown) {
      void triggerHaptic("error");
      const status = getHttpStatus(e);
      if (status === 409 && getErrorCode(e) === ORDER_ALREADY_ACCEPTED_CODE) {
        markUncertain(extractErrorMessage(e, DIRECT_ORDER_UNCERTAIN_MESSAGE));
      } else if (status !== undefined && status >= 400 && status < 500) {
        renewKey();
        setError(extractErrorMessage(e, "주문을 접수하지 못했습니다."));
      } else {
        markUncertain(DIRECT_ORDER_UNCERTAIN_MESSAGE);
        void invalidateRebalancingHistoryData(queryClient);
      }
      return null;
    } finally {
      setIsPending(false);
    }
  }

  /** 결과 화면에서 "새 주문" — 이전 결과·오류를 지운다(키는 성공 때 이미 바뀌었다) */
  function reset() {
    setResults(null);
    setError(null);
  }

  /** 이력·증권사 앱에서 접수 여부를 확인한 뒤 — 새 키로 다시 주문할 수 있게 한다 */
  function acknowledgeUncertain() {
    renewKey();
    setUncertain(false);
    setError(null);
  }

  return { submit, reset, acknowledgeUncertain, isPending, results, error, uncertain };
}
