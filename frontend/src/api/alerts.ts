import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from "./client";
import { getHttpStatus } from "@/utils/error";

export interface ExchangeRateAlert {
  id: string;
  target_rate: number;
  direction: "BELOW" | "ABOVE";
  is_active: boolean;
  max_trigger_count: number;
  trigger_count: number;
  triggered_at: string | null;
  created_at: string;
  /** 출처(plans/121) — FX_PLAN = 달러 환전 계획 구간. 옛 persist 캐시엔 없을 수 있어 생략은 MANUAL로 본다 */
  source?: "MANUAL" | "FX_PLAN";
  /** FX_PLAN 구간 환전 금액(달러) */
  planned_usd?: number | null;
  portfolio_id?: string | null;
  /** 추가 환전 항목(여행 등, plans/123)의 구간 알림이면 그 항목 — 이름은 목록 조회에만 실린다 */
  fx_need_id?: string | null;
  fx_need_name?: string | null;
}

export const isFxPlanAlert = (alert: ExchangeRateAlert) => alert.source === "FX_PLAN";

export const fetchExchangeRateAlerts = () => apiGet<ExchangeRateAlert[]>("/alerts/exchange-rate");

export const createExchangeRateAlert = (
  target_rate: number,
  direction: "BELOW" | "ABOVE",
  max_trigger_count: number = 1,
) =>
  apiPost<ExchangeRateAlert>("/alerts/exchange-rate", {
    target_rate,
    direction,
    max_trigger_count,
  });

export const reactivateExchangeRateAlert = (id: string) =>
  apiPatch<ExchangeRateAlert>(`/alerts/exchange-rate/${id}/reactivate`);

export const deleteExchangeRateAlert = (id: string) => apiDelete(`/alerts/exchange-rate/${id}`);

// ── 리밸런싱 알림 ──────────────────────────────────────────────────────────

export type ScheduleType = "DAILY" | "WEEKLY" | "MONTHLY" | "QUARTERLY" | "SEMIANNUAL" | "ANNUAL";
/** TACTICAL: 같은 포트폴리오 전술 배분이 방어 국면이면 자동매수 보류(plans/71) */
export type MarketConditionMode = "DISABLED" | "CAUTIOUS" | "STRICT" | "TACTICAL";
export type TriggerCondition = "DRIFT_ONLY" | "SCHEDULE_ONLY" | "BOTH";
export type TaxImpactGateMode = "DISABLED" | "ENABLED";

export type DcaAllocationMode = "TARGET" | "GAP_FIRST";

export interface RebalancingAlert {
  id: string;
  portfolio_id: string;
  is_active: boolean;
  threshold_pct: number;
  /** 상대 이탈 기준(목표 대비 %, plans/136) — null이면 끔. 판정은 `utils/portfolio.isDriftingItem` */
  relative_threshold_pct?: number | null;
  schedule_type: ScheduleType;
  schedule_day_of_week: number | null;
  schedule_day_of_month: number | null;
  trigger_condition: TriggerCondition;
  mode: "NOTIFY" | "AUTO";
  strategy: "FULL" | "BUY_ONLY" | "TWO_PHASE";
  account_id: string | null;
  order_type: "MARKET" | "LIMIT";
  market_condition_mode: MarketConditionMode;
  auto_execution_time: string | null;
  notify_time: string;
  buy_wait_minutes: number;
  tax_impact_gate_mode: TaxImpactGateMode;
  max_tax_impact_krw: number | null;
  /** 정기 적립 정액(원, plans/120) — 있으면 매회 이 금액만 목표 비중대로 나눠 매수. 없으면 예수금 전체로 비중 채우기 */
  dca_amount_krw?: number | null;
  /** 정액 분할 방식(plans/145) — GAP_FIRST면 목표에 모자란 종목부터 채운다 */
  dca_allocation_mode?: DcaAllocationMode;
  /** 허용 범위 경계까지만 거래(plans/145) — 목표까지 다 맞추지 않는다 */
  trade_to_band?: boolean;
  /** 최소 거래 금액(원, plans/145) — 이보다 작은 주문은 건너뛴다 */
  min_trade_krw?: number | null;
  last_triggered_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface RebalancingAlertUpsert {
  portfolio_id: string;
  threshold_pct: number;
  relative_threshold_pct?: number | null;
  schedule_type: ScheduleType;
  schedule_day_of_week: number | null;
  schedule_day_of_month: number | null;
  trigger_condition: TriggerCondition;
  mode: "NOTIFY" | "AUTO";
  strategy: "FULL" | "BUY_ONLY" | "TWO_PHASE";
  account_id: string | null;
  order_type: "MARKET" | "LIMIT";
  market_condition_mode: MarketConditionMode;
  auto_execution_time: string | null;
  notify_time: string;
  buy_wait_minutes: number;
  tax_impact_gate_mode: TaxImpactGateMode;
  max_tax_impact_krw: number | null;
  dca_amount_krw?: number | null;
  dca_allocation_mode?: DcaAllocationMode;
  trade_to_band?: boolean;
  min_trade_krw?: number | null;
}

export const fetchRebalancingAlerts = () => apiGet<RebalancingAlert[]>("/alerts/rebalancing");

export const fetchRebalancingAlert = (portfolioId: string): Promise<RebalancingAlert | null> =>
  apiGet<RebalancingAlert>(`/alerts/rebalancing/${portfolioId}`).catch((e) => {
    if (getHttpStatus(e) === 404) return null;
    throw e;
  });

export const upsertRebalancingAlert = (
  portfolioId: string,
  body: Omit<RebalancingAlertUpsert, "portfolio_id">,
) =>
  apiPut<RebalancingAlert>(`/alerts/rebalancing/${portfolioId}`, {
    portfolio_id: portfolioId,
    ...body,
  });

export const deleteRebalancingAlert = (portfolioId: string) =>
  apiDelete(`/alerts/rebalancing/${portfolioId}`);

export interface TestAlertResult {
  email_sent: boolean;
  push_sent: boolean;
  message: string;
}

export const sendTestRebalancingAlert = (portfolioId: string) =>
  apiPost<TestAlertResult>(`/alerts/rebalancing/${portfolioId}/test`, {});

export type AlertScope = "AGGREGATE" | "PER_ACCOUNT";

export const updateAlertScope = (portfolioId: string, alertScope: AlertScope) =>
  apiPut<void>(`/alerts/rebalancing/${portfolioId}/scope`, { alert_scope: alertScope });

// ── 계좌별 독립 리밸런싱 알림 (PER_ACCOUNT 스코프) ─────────────────────────

export const fetchAccountRebalancingAlerts = (portfolioId: string) =>
  apiGet<RebalancingAlert[]>(`/alerts/rebalancing/${portfolioId}/accounts`);

export const fetchAccountRebalancingAlert = (portfolioId: string, accountId: string) =>
  fetchAccountRebalancingAlerts(portfolioId).then(
    (alerts) => alerts.find((a) => a.account_id === accountId) ?? null,
  );

export const upsertAccountRebalancingAlert = (
  portfolioId: string,
  accountId: string,
  body: Omit<RebalancingAlertUpsert, "portfolio_id">,
) =>
  apiPut<RebalancingAlert>(`/alerts/rebalancing/${portfolioId}/accounts/${accountId}`, {
    portfolio_id: portfolioId,
    ...body,
  });

export const deleteAccountRebalancingAlert = (portfolioId: string, accountId: string) =>
  apiDelete(`/alerts/rebalancing/${portfolioId}/accounts/${accountId}`);

export const sendTestAccountRebalancingAlert = (portfolioId: string, accountId: string) =>
  apiPost<TestAlertResult>(`/alerts/rebalancing/${portfolioId}/accounts/${accountId}/test`, {});

// ── 주가 목표 알림 ──────────────────────────────────────────────────────────

export interface StockPriceAlert {
  id: string;
  ticker: string;
  market: string;
  name: string;
  target_price: number;
  /** target_price 통화 — 미국 종목 새 알림은 USD(현지 시세와 비교), 국내·옛 해외 알림은 KRW(plans/189) */
  currency?: "KRW" | "USD";
  direction: "BELOW" | "ABOVE";
  is_active: boolean;
  max_trigger_count: number;
  trigger_count: number;
  triggered_at: string | null;
  created_at: string;
  /** 해외 종목 원화 알림인데 목표가가 1,000원 미만 — 달러 숫자를 원화로 저장한 옛 알림이라 판정에서 빠진다(plans/119 A3) */
  needs_reentry: boolean;
}

export const fetchStockPriceAlerts = () => apiGet<StockPriceAlert[]>("/alerts/stock-price");

export const createStockPriceAlert = (body: {
  ticker: string;
  market: string;
  name: string;
  target_price: number;
  currency?: "KRW" | "USD";
  direction: "BELOW" | "ABOVE";
  max_trigger_count?: number;
}) => apiPost<StockPriceAlert>("/alerts/stock-price", body);

export const reactivateStockPriceAlert = (id: string) =>
  apiPatch<StockPriceAlert>(`/alerts/stock-price/${id}/reactivate`);

export const deleteStockPriceAlert = (id: string) => apiDelete(`/alerts/stock-price/${id}`);

export interface AlertHistoryItem {
  id: string;
  // 백엔드가 GOAL_*·MONTHLY_REPORT·CHALLENGE_* 등도 기록하므로 넓게 받는다 (NotificationSettingsPage의 라벨 맵이 매핑)
  alert_type: string;
  message: string;
  created_at: string;
  /** 수신함(plans/261 D) — 누를 때 열 화면 재료(푸시 data 그대로). 옛 행은 null — `alert_type`으로 대신 해석 */
  push_type?: string | null;
  push_data?: Record<string, string> | null;
  /** 마지막으로 수신함을 연 뒤에 온 알림 */
  unread?: boolean;
}

export const fetchAlertHistory = (params?: {
  skip?: number;
  limit?: number;
  alert_type?: string;
}) => apiGet<AlertHistoryItem[]>("/alerts/history", { params });

/** 새 알림 수(배지용, 최대 100) */
export const fetchAlertUnreadCount = () =>
  apiGet<{ count: number }>("/alerts/unread-count").then((r) => r.count);

/** 수신함을 열었다 — 지금까지 온 알림을 확인한 것으로 */
export const markAlertsSeen = () => apiPost<{ seen_at: string }>("/alerts/seen");
