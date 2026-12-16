import { apiGet } from "./client";
import type { ActionPriority } from "@/utils/actionPriority";

export interface DashboardAllocationItem {
  type: string;
  amount_krw: number;
  pct: number;
}

export interface DashboardData {
  total_assets_krw: number;
  /** 부동산 제외 — 목표 진행률의 분자. 옛 persist 캐시에는 없을 수 있다 */
  investable_assets_krw?: number | null;
  asset_allocation: DashboardAllocationItem[];
  goal_amount: number | null;
  goal_achievement_pct: number | null;
  stock_return_pct: number;
  annual_return_pct: number | null;
  annual_deposit_goal: number | null;
  annual_deposit_current: number;
  deposit_achievement_pct: number | null;
  estimated_annual_dividends: number | null;
  cumulative_return_pct: number | null;
  xirr_pct: number | null;
  goal_annual_return_pct: number | null;
  return_goal_gap_pct: number | null;
  retirement_target_year: number | null;
  annual_dividend_goal: number | null;
  dividend_goal_achievement_pct: number | null;
  /** 홈 히어로 주식 평가손익 — 자산 탭 overview와 같은 기준. 주식이 없으면 null, 옛 persist 캐시엔 없다(plans/151 B1) */
  stock_pnl?: DashboardStockPnl | null;
  /** 자산 목표 달성 예상월 "YYYY-MM"(실적 기준 우선) — 목표·적립 설정이 없으면 null */
  goal_expected_month?: string | null;
  /** 환차손익 합계(plans/228) — 평균 환전 환율을 모르거나 실환율이 없으면 null, 옛 persist 캐시엔 없다 */
  fx_gain?: { total_gain_krw: number; gain_pct: number } | null;
  /** 최근 스냅샷일과 직전 스냅샷의 차이(기록된 입출금 제외). 비교할 스냅샷이 없으면 null, 옛 persist 캐시엔 없다 */
  daily_change_krw?: number | null;
  daily_change_pct?: number | null;
  /** 비교 기준(직전 스냅샷일) "YYYY-MM-DD" */
  daily_change_base_date?: string | null;
  /** 콜드 서버가 배당 추정을 기다리지 않고 먼저 응답했다 — 배당 값은 비어 있고 서버가 계산 중(plans/213 A2) */
  dividend_pending?: boolean;
}

export interface DashboardStockPnl {
  total_stock_krw: number;
  unrealized_pnl_krw: number;
  return_pct: number;
}

export const fetchDashboard = () => apiGet<DashboardData>("/dashboard");

export type ActionItemKind =
  | "TACTICAL"
  | "REBALANCE"
  | "DCA_SHORTFALL"
  | "DCA_FX_WAITING"
  | "DIP_BUY"
  | "FX_PLAN"
  | "TAX_WARNING"
  | "TAX_ACTION"
  | "CHALLENGE"
  | "PARTIAL_FAILURE"
  | "RECOMMENDATION_DRIFT"
  | "AUTOMATION_PAUSED";

/** 홈 "지금 할 일" 1행 — 백엔드 `action_items_service`가 우선순위·마감 순으로 최대 5건 반환 */
export interface ActionItem {
  id: string;
  kind: ActionItemKind;
  priority: ActionPriority;
  title: string;
  detail: string;
  cta_label: string;
  link: string;
  deadline: string | null;
  /** 여러 대상을 한 행으로 묶었을 때 대상 수(리밸런싱 묶음 행) — 내비 배지 개수 */
  count?: number | null;
}

/** 이탈 포트폴리오 2개 이상을 묶은 REBALANCE 행의 id — 백엔드 `action_items_service.REBALANCE_GROUP_ID`와 같은 값.
 * 이 행은 링크 대신 drift-summary로 포트폴리오 목록을 펼친다(docs/plans/73). */
export const REBALANCE_GROUP_ID = "rebalance:all";

export const fetchActionItems = () => apiGet<ActionItem[]>("/dashboard/action-items");
