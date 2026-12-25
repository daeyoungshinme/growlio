import { apiDelete, apiGet, apiPost, apiPut } from "./client";
import { fetchAllPages } from "./fetchAllPages";

export type TradeSide = "BUY" | "SELL";
export type PeriodType = "month" | "year";

export interface TradeRecord {
  id: string;
  account_id: string | null;
  side: TradeSide;
  ticker: string;
  market: string;
  name: string;
  qty: number;
  /** 항상 KRW — 해외 종목은 USD × 환율로 환산해 전송 */
  price_krw: number;
  /** 달러로 적은 해외 단가 원본(수정 창 표시용) — 원화로 적었거나 옛 기록이면 null */
  price_usd?: number | null;
  fee: number | null;
  trade_date: string;
  notes: string | null;
  created_at: string;
}

export interface TradeCreate {
  account_id: string;
  side: TradeSide;
  ticker: string;
  market: string;
  name?: string;
  qty: number;
  price_krw: number;
  /** 달러로 적은 단가 원본 — 계산은 price_krw만 */
  price_usd?: number;
  fee?: number;
  trade_date: string;
  notes?: string;
}

/** fee·notes·price_usd는 null을 보내면 비운다(키를 빼면 기존 값 유지). price_krw만 보내면 서버가 price_usd를 비운다 */
export type TradeUpdate = Partial<
  Pick<TradeCreate, "side" | "qty" | "price_krw" | "trade_date">
> & {
  price_usd?: number | null;
  fee?: number | null;
  notes?: string | null;
};

/** ESTIMATED: 일별 스냅샷 보유수량·평단 변화로 추정 / MANUAL: 사용자가 기록·확정한 매매 / MIXED: 둘이 섞인 종목 합계 */
export type PurchaseSource = "ESTIMATED" | "MANUAL" | "MIXED";

export interface PeriodPurchaseItem {
  account_id: string;
  account_name: string;
  ticker: string;
  market: string;
  name: string;
  source: PurchaseSource;
  bought_qty: number;
  bought_amount_krw: number;
  avg_buy_price_krw: number;
  held_qty: number;
  held_cost_krw: number;
  current_price_krw: number | null;
  value_krw: number;
  unrealized_pnl_krw: number;
  realized_pnl_krw: number;
  total_pnl_krw: number;
  cost_basis_krw: number;
  return_pct: number | null;
  first_buy_date: string | null;
  partially_sold: boolean;
  price_estimated: boolean;
}

/** 기간 안 매수·매도 한 건 — `trade_id`가 null이면 추정 */
export interface PeriodTrade {
  trade_id: string | null;
  account_id: string;
  account_name: string;
  side: TradeSide;
  source: "ESTIMATED" | "MANUAL";
  trade_date: string;
  ticker: string;
  market: string;
  name: string;
  qty: number;
  price_krw: number;
  /** 추정한 해외 거래의 달러 단가 — 기록·국내는 null */
  price_usd: number | null;
  amount_krw: number;
  fee: number | null;
  notes: string | null;
  /** 매도만 — 매도 직전 평균단가 기준. 단가·평단을 모르면 null */
  realized_pnl_krw: number | null;
  /** 단가를 계산하지 못해 대체한 추정 — 단가를 넣어야 확정된다 */
  price_estimated: boolean;
  /** 추정이 나온 날(확정한 기록도 유지) */
  estimated_on: string | null;
}

export interface PeriodPurchaseSummary {
  start: string;
  end: string;
  items: PeriodPurchaseItem[];
  summary: {
    bought_amount_krw: number;
    held_cost_krw: number;
    value_krw: number;
    realized_pnl_krw: number;
    total_pnl_krw: number;
    return_pct: number | null;
  };
  /** 최근 거래부터 */
  trades: PeriodTrade[];
  sell_summary: {
    sold_amount_krw: number;
    realized_pnl_krw: number | null;
    unknown_pnl_count: number;
  };
  tracking_started: { account_id: string; account_name: string; since: string }[];
}

export const fetchPeriodPurchases = (params: {
  period: PeriodType;
  year: number;
  month?: number;
  account_id?: string;
}) => apiGet<PeriodPurchaseSummary>("/trades/period-summary", { params });

type TradeListParams = { account_id?: string; ticker?: string; market?: string };

export const fetchTrades = (params?: TradeListParams & { skip?: number; limit?: number }) =>
  apiGet<TradeRecord[]>("/trades", { params });

/** 조건에 맞는 매매 기록 전체(페이지를 끝까지 이어 받음) */
export const fetchAllTrades = (params?: TradeListParams) =>
  fetchAllPages((page) => fetchTrades({ ...params, ...page }));

export const createTrade = (data: TradeCreate) => apiPost<TradeRecord>("/trades", data);

export const updateTrade = (id: string, data: TradeUpdate) =>
  apiPut<TradeRecord>(`/trades/${id}`, data);

/** 확정할 추정 — 선택값은 보낸 것만 추정값 대신 저장된다 */
export interface EstimateConfirmItem {
  account_id: string;
  ticker: string;
  market: string;
  side: TradeSide;
  estimated_on: string;
  trade_date?: string;
  qty?: number;
  price_krw?: number;
  /** price_krw와 함께 보낼 때만 저장된다 */
  price_usd?: number;
  /** 매도에서 빼면 서버가 계좌 수수료율 + 거래세로 계산, null이면 비움 */
  fee?: number | null;
  notes?: string;
}

/** 서버 한 요청 상한 */
const CONFIRM_BATCH_SIZE = 100;

/** 추정 매매를 기록으로 저장. 이미 확정됐거나 사라진 추정은 서버가 건너뛴다(`skipped`) */
export async function confirmEstimates(items: EstimateConfirmItem[]) {
  const total = { created: 0, skipped: 0 };
  for (let i = 0; i < items.length; i += CONFIRM_BATCH_SIZE) {
    const res = await apiPost<{ created: number; skipped: number }>("/trades/confirm-estimates", {
      items: items.slice(i, i + CONFIRM_BATCH_SIZE),
    });
    total.created += res.created;
    total.skipped += res.skipped;
  }
  return total;
}

/** 국내 주식 매도의 증권거래세율(만분율, 농특세 포함). `rate_bp`가 null이면 세율표에 없는 과거 거래 */
export const fetchSellTaxRate = (params: { market: string; name: string; trade_date: string }) =>
  apiGet<{ rate_bp: number | null; taxable: boolean }>("/trades/sell-tax-rate", { params });

export const deleteTrade = (id: string) => apiDelete(`/trades/${id}`);
