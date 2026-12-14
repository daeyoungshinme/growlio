import { apiDelete, apiGet, apiPost, apiPut } from "./client";

export type AssetClass = "EQUITY" | "BOND" | "CASH";

export type IndexRegion = "DOMESTIC" | "OVERSEAS";

export interface GoalCandidateTicker {
  ticker: string;
  name: string;
  market: string;
  asset_class?: AssetClass;
  index_region?: IndexRegion | null;
}

export type GoalRiskTolerance = "CONSERVATIVE" | "BALANCED" | "AGGRESSIVE";

export type AgeGroup = "TWENTIES" | "THIRTIES" | "FORTIES" | "FIFTIES" | "SIXTIES_PLUS";

/** 연금 세액공제율 분기 — 총급여 5,500만원 이하 16.5% / 초과 13.2% (금액은 저장하지 않음) */
export type IncomeBracket = "UNDER_55M" | "OVER_55M";

export interface GoalRecommendationOptions {
  risk_tolerance: GoalRiskTolerance;
  max_weight_pct: number;
  cagr_lookback_years: number;
  short_term_equity_floor_pct: number;
  age_group: AgeGroup | null;
  bond_ceiling_pct: number | null;
  cash_ceiling_pct: number | null;
}

export interface SettingsData {
  has_kis: boolean;
  has_dart: boolean;
  goal_amount: number | null;
  goal_annual_return_pct: number | null;
  annual_deposit_goal: number | null;
  monthly_deposit_amount: number | null;
  retirement_target_year: number | null;
  user_email: string;
  notification_email: string | null;
  annual_dividend_goal: number | null;
  fcm_token_stored: boolean;
  composite_signal_alerts_enabled: boolean;
  market_signal_daily_digest_enabled: boolean;
  year_end_tax_reminder_enabled: boolean;
  goal_achievement_alerts_enabled: boolean;
  monthly_report_enabled: boolean;
  recommendation_drift_alert_enabled: boolean;
  challenge_reminders_enabled: boolean;
  goal_candidate_tickers: GoalCandidateTicker[];
  goal_risk_tolerance: GoalRiskTolerance;
  goal_max_weight_pct: number;
  goal_cagr_lookback_years: number;
  goal_short_term_equity_floor_pct: number;
  goal_bond_ceiling_pct: number | null;
  goal_cash_ceiling_pct: number | null;
  age_group: AgeGroup | null;
  birth_year: number | null;
  income_bracket: IncomeBracket | null;
  auto_rebalancing_max_order_value_krw: number;
  auto_rebalancing_daily_value_cap_krw: number | null;
  // 은퇴 생활비 계획(plans/224) — 금액은 현재 가치 월액, null이면 `constants/retirementPlan.ts` 기본값
  retirement_monthly_expense_krw?: number | null;
  retirement_inflation_pct?: number | null;
  retirement_post_return_pct?: number | null;
  retirement_end_age?: number | null;
  retirement_pension_monthly_krw?: number | null;
  retirement_pension_start_age?: number | null;
  /** 위 금액들을 입력한 날(서버가 기록) — 그 뒤 오른 물가는 `toTodayPrice`로 반영해 쓴다 */
  retirement_expense_set_on?: string | null;
  retirement_pension_set_on?: string | null;
}

export const fetchSettings = (): Promise<SettingsData> => apiGet<SettingsData>("/settings");

/** 서버 자동 점검(스케줄러)이 멈춰 있던 구간 — 조회 창 이전 부분은 잘라 낸 값 */
export interface SchedulerOutage {
  start: string;
  end: string;
  minutes: number;
  /** 마지막 하트비트 이후 아직 기록이 없는 구간(깨어난 직후 첫 기록 전) */
  ongoing: boolean;
}

/** GET /settings/automation-health — 무료 서버 슬립으로 자동 실행·알림이 멈춘 시간(plans/158 A) */
export interface AutomationHealth {
  last_heartbeat_at: string | null;
  window_days: number;
  outage_count: number;
  outage_minutes: number;
  /** 최근 것부터 최대 5건 */
  outages: SchedulerOutage[];
  /** false면 로컬 등 비운영 서버의 기록. 배포 전 서버·저장된 옛 응답에는 없다(운영으로 본다) */
  is_production?: boolean;
}

export const fetchAutomationHealth = (): Promise<AutomationHealth> =>
  apiGet<AutomationHealth>("/settings/automation-health");

/** 목표 설정 부분 갱신 — 보낸 필드만 바뀐다(배당 계획 화면은 annual_dividend_goal만 보냄). */
export interface GoalSettingsPayload {
  monthly_deposit_amount?: number | null;
  goal_annual_return_pct?: number | null;
  goal_amount?: number | null;
  goal_start_date?: string | null;
  goal_initial_amount?: number | null;
  annual_deposit_goal?: number | null;
  retirement_target_year?: number | null;
  annual_dividend_goal?: number | null;
  birth_year?: number | null;
  retirement_monthly_expense_krw?: number | null;
  retirement_inflation_pct?: number | null;
  retirement_post_return_pct?: number | null;
  retirement_end_age?: number | null;
  retirement_pension_monthly_krw?: number | null;
  retirement_pension_start_age?: number | null;
}

export const updateGoalSettings = (payload: GoalSettingsPayload) =>
  apiPut("/settings/goal", payload);

export const saveDartApiKey = (api_key: string) => apiPut("/settings/dart", { api_key });

export const deleteDartApiKey = () => apiDelete("/settings/dart");

export const updateNotificationEmail = (notification_email: string | null) =>
  apiPut("/settings/notification-email", { notification_email });

export const sendTestEmail = () => apiPost("/settings/test-email");

export const registerPushToken = (fcm_token: string | null) =>
  apiPut("/settings/push-token", { fcm_token });

export const updateCompositeSignalAlerts = (enabled: boolean) =>
  apiPut("/settings/composite-signal-alerts", { enabled });

export const updateMarketSignalDigest = (enabled: boolean) =>
  apiPut("/settings/market-signal-digest", { enabled });

/** AUTO 리밸런싱 하루 합산 거래대금 상한(KRW). null이면 무제한. */
export const updateAutoRebalancingDailyCap = (daily_value_cap_krw: number | null) =>
  apiPut("/settings/auto-rebalancing-daily-cap", { daily_value_cap_krw });

export const updateIncomeBracket = (income_bracket: IncomeBracket | null) =>
  apiPut("/settings/income-bracket", { income_bracket });

export const updateYearEndTaxReminder = (enabled: boolean) =>
  apiPut("/settings/year-end-tax-reminder", { enabled });

export const updateGoalAchievementAlerts = (enabled: boolean) =>
  apiPut("/settings/goal-achievement-alerts", { enabled });

export const updateMonthlyReportAlerts = (enabled: boolean) =>
  apiPut("/settings/monthly-report-alerts", { enabled });

export const updateRecommendationDriftAlert = (enabled: boolean) =>
  apiPut("/settings/recommendation-drift-alert", { enabled });

export const updateChallengeReminders = (enabled: boolean) =>
  apiPut("/settings/challenge-reminders", { enabled });

export const updateGoalCandidateTickers = (tickers: GoalCandidateTicker[]) =>
  apiPut("/settings/goal-candidate-tickers", { tickers });

export const updateGoalRecommendationOptions = (payload: GoalRecommendationOptions) =>
  apiPut("/settings/goal-recommendation-options", payload);
