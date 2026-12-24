import { apiGet } from "./client";

/** 연간 투자 결산(plans/261 E) — 월별 값은 그달 마지막 동기화 값이라 추정이다 */
export interface AnnualReportMonth {
  month: string;
  total_krw: number | null;
  net_deposit_krw: number;
  market_gain_krw: number | null;
  dividend_krw: number;
  interest_krw: number;
}

export interface AnnualReport {
  year: number;
  is_partial: boolean;
  start_month: string | null;
  end_month: string | null;
  start_total_krw: number | null;
  end_total_krw: number | null;
  net_deposit_krw: number;
  market_gain_krw: number | null;
  /** 기간 수익률(Modified Dietz, 연환산 아님) */
  return_pct: number | null;
  dividend_krw: number;
  interest_krw: number;
  sold_amount_krw: number;
  realized_pnl_krw: number | null;
  unknown_pnl_count: number;
  best_month: string | null;
  worst_month: string | null;
  months: AnnualReportMonth[];
}

export const fetchAnnualReport = (year: number) =>
  apiGet<AnnualReport>("/reports/annual", { params: { year } });
