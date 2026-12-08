import { apiGet, apiPost } from "./client";
import type { ExecutionOrderItem, ExecutionResult } from "./rebalancing";

// ── 계좌별 직접 주문 (plans/208) ─────────────────────────────

export interface DirectOrderRequest {
  account_id: string;
  /** 주문 하나 — 서버가 `account_id`를 본문 계좌로 덮어쓴다 */
  order: ExecutionOrderItem;
  /** 확인 1회당 하나 — 응답을 못 받고 다시 눌러도 같은 주문이 두 번 나가지 않게 서버가 선점한다 */
  idempotency_key: string;
}

/** 계좌 하나에서 종목 하나를 즉시 매수/매도한다(실주문). 결과·이력 형태는 리밸런싱 실행과 같다. */
export const placeDirectOrder = (body: DirectOrderRequest): Promise<ExecutionResult[]> =>
  apiPost<ExecutionResult[]>("/orders/direct", body);

export interface MarketStatus {
  kr_open: boolean;
  us_open: boolean;
}

/** 국내·미국 정규장이 지금 열려 있는지(휴장일 포함) — 장 밖 주문 경고 표시용, 주문을 막지는 않는다 */
export const fetchMarketStatus = (): Promise<MarketStatus> =>
  apiGet<MarketStatus>("/orders/market-status");
