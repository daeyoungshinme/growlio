// 포트폴리오 포지션 (API: /portfolio/overview → all_positions)
export interface PortfolioPosition {
  ticker: string;
  name: string;
  market: string;
  qty: number;
  avg_price: number;
  /** 해외 종목 달러 평단가 — 국내·달러로 입력하지 않은 수기 종목은 null */
  avg_price_usd?: number | null;
  current_price: number;
  value_krw: number;
  invested_krw: number;
  pnl: number;
  pnl_pct: number;
  currency: string;
  account_id: string;
  account_name: string;
  weight_in_stock: number;
}

// 티커별 집계 포지션 (PortfolioPage, PortfolioSummaryCard)
export interface AggregatedPosition {
  ticker: string;
  name: string;
  market: string;
  currency: string;
  total_qty: number;
  weighted_avg_price: number;
  current_price: number;
  total_value_krw: number;
  total_invested_krw: number;
  total_pnl: number;
  pnl_pct: number;
  weight_in_stock: number;
}

// 자산 배분 항목 (asset_type_allocation, stock_allocation)
export interface AllocationItem {
  type?: string;
  ticker?: string;
  name: string;
  market?: string | null; // stock_allocation 전용 — "기타 N종목"은 null
  etc_count?: number; // stock_allocation "기타" 행 전용 — 합쳐진 종목 수
  label?: string;
  account_name?: string;
  amount_krw?: number;
  value_krw?: number;
  pct: number;
}

// 계좌별 행 (Overview.accounts)
export interface AccountRow {
  id: string;
  name: string;
  asset_type: string;
  asset_type_label: string;
  data_source: string;
  institution: string | null;
  amount_krw: number;
  invested_krw: number;
  unrealized_pnl: number;
  position_count: number;
  positions: PortfolioPosition[];
  tax_type?: string;
  investment_horizon?: string | null;
  /** false면 총자산에서 빠지는 계좌 — 전체 보기의 합계·보유종목에서도 빠진다(plans/144 A2) */
  include_in_total?: boolean;
  /** 부동산만 — 담보대출 차감 전 시세(`amount_krw`는 순액) */
  market_value_krw?: number;
}

// 포트폴리오 전체 overview (API: /portfolio/overview)
export interface PortfolioOverview {
  total_assets_krw: number;
  total_stock_krw: number;
  total_non_stock_krw: number;
  total_invested_krw: number;
  unrealized_pnl_krw: number;
  stock_return_pct: number;
  domestic_stock_krw?: number;
  foreign_stock_krw?: number;
  asset_type_allocation: AllocationItem[];
  stock_allocation: AllocationItem[];
  all_positions: PortfolioPosition[];
  accounts: AccountRow[];
}

// 추종 지수별 비중 (API: /portfolio/index-exposure)
export type IndexExposureKind = "INDEX" | "LEVERAGED" | "OTHER_ETF" | "STOCK";

export interface IndexExposureMember {
  ticker: string;
  name: string;
  market: string;
  listing: "DOMESTIC" | "OVERSEAS";
  value_krw: number;
  hedged: boolean;
  pct_of_stock: number;
  region?: ExposureRegion | null;
}

export interface IndexExposureGroup {
  key: string;
  label: string;
  kind: IndexExposureKind;
  value_krw: number;
  pct_of_stock: number;
  pct_of_etf: number | null;
  has_hedged: boolean;
  domestic_krw: number;
  overseas_krw: number;
  members: IndexExposureMember[];
}

/** 실제 투자지역 — 국내상장 미국 ETF는 OVERSEAS. 판별 불가면 null. */
export type ExposureRegion = "DOMESTIC" | "OVERSEAS";

export interface RegionExposure {
  domestic_krw: number;
  overseas_krw: number;
  unknown_krw: number;
}

export interface IndexExposure {
  total_stock_krw: number;
  total_etf_krw: number;
  groups: IndexExposureGroup[];
  region_exposure: RegionExposure;
  profiles_complete: boolean;
}

// 종목별 배당 수익률 (API: /dividends/positions)
export interface DividendYield {
  ticker: string;
  market: string;
  dividend_yield: number;
  dps: number;
  ex_dividend_date: string | null;
  estimated_annual_krw: number;
  estimated_monthly_krw: number;
  dividend_months: number[];
  investment_yield: number;
}

// 배당금 티커별 요약 (API: /dividends/by-ticker)
export interface DividendByTicker {
  ticker: string | null;
  name: string;
  market: string | null;
  received_krw: number;
  estimated_annual_krw: number;
  estimated_monthly_krw: number;
  dividend_yield: number;
  dps: number;
  dividend_months: number[];
  investment_yield: number;
  currency: string;
  estimated_monthly_usd: number | null;
}
