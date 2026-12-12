import { apiPost } from "./client";

export interface BacktestRunRequest {
  portfolio_ids: string[];
  start_date: string; // "YYYY-MM-DD"
  end_date: string;
  include_spy: boolean;
  include_real_portfolio: boolean;
  reinvest_dividends: boolean;
}

export interface SeriesData {
  name: string;
  values: (number | null)[]; // null = 해당 날짜 데이터 없음
}

export interface PortfolioMetrics {
  name: string;
  total_return_pct: number;
  cagr_pct: number;
  mdd_pct: number;
  sharpe_ratio: number;
  volatility_pct: number;
  sortino_ratio: number;
}

export interface LateListedSymbol {
  symbol: string;
  first_date: string; // 첫 가격일 — 그 전 구간은 그 종목 비중을 현금(수익 0)으로 계산
}

export interface BacktestResult {
  dates: string[];
  series: SeriesData[];
  metrics: PortfolioMetrics[];
  // 계산 품질 안내 — 옛 캐시 응답엔 없을 수 있다
  late_listed?: LateListedSymbol[];
  missing_symbols?: string[];
  excluded_items?: string[]; // 시세가 없어 비교에서 뺀 부동산 항목
  fx_start_date?: string | null; // 환율 기록이 없어 기간을 잘랐으면 그 시작일
  approximated_symbols?: string[]; // pykrx 종가로 대신 계산 — 배당 재투자 미반영
}

export const runBacktest = (req: BacktestRunRequest) =>
  apiPost<BacktestResult>("/backtest/run", req);
