import { apiGet, apiPost } from "./client";
import type { AssetClass, GoalRiskTolerance } from "./settings";
import type { AccountTaxType } from "./assets";
import type { MarketRiskLevel } from "./marketSignals";

export interface RebalancingItem {
  ticker: string;
  name: string;
  market: string;
  target_weight_pct: number;
  current_weight_pct: number;
  weight_diff_pct: number;
  current_value_krw: number;
  target_value_krw: number;
  diff_krw: number;
  shares_to_trade: number | null;
  current_price_krw: number | null;
  current_qty?: number | null;
  target_qty?: number | null;
  dividend_yield?: number | null;
  annual_dividend_current_krw?: number;
  annual_dividend_target_krw?: number;
  annual_dividend_diff_krw?: number;
  return_10y_pct?: number | null;
  cagr_10y_pct?: number | null;
  actual_years_10y?: number | null;
  // 지수 그룹 항목(plans/74) — 그룹 행은 shares_to_trade가 null이고 종목별 매매는 members에 있다.
  // ticker/market은 대표 매수 종목. 멤버 행의 group_role은 PRIMARY | MEMBER | DOMESTIC_ALT
  group_key?: string | null;
  group_label?: string | null;
  group_role?: string | null;
  /** 그룹 멤버 행의 레버리지 배수(노출 = 평가액 × 배수) */
  leverage?: number | null;
  members?: RebalancingItem[];
  /** 프론트 전용 — 수동 실행에서 ISA·연금 계좌용 국내 대체 종목으로 바꾼 행이면 원래 대표 종목 티커(plans/79 E) */
  substitute_for?: string;
}

export interface TickerAccountInfo {
  account_id: string;
  account_name: string;
  asset_type: string;
  quantity: number;
  value_krw: number;
  is_mock_mode: boolean;
}

export interface TaxImpactItem {
  ticker: string;
  name: string;
  market: string;
  is_overseas: boolean;
  sell_qty: number;
  estimated_realized_gain_krw: number;
  excluded_reason?: string | null;
  is_tax_deferred: boolean;
}

export interface DiagnosisContext {
  generated_at: string;
  market_level: "GREEN" | "YELLOW" | "RED" | null;
  market_note: string | null;
  risk_available: boolean;
  annualized_volatility_pct: number | null;
  beta_sp500: number | null;
  risk_note: string | null;
  composite_signal_triggered: boolean;
  composite_signal_reason: string | null;
  estimated_sell_realized_gain_krw: number;
  estimated_overseas_tax_krw: number;
  estimated_fee_krw: number;
  tax_notes: string[];
  tax_detail_items: TaxImpactItem[];
  goal_annual_return_pct: number | null;
  goal_annual_dividend_krw: number | null;
}

export interface RebalancingAnalysis {
  portfolio_id: string;
  portfolio_name: string;
  base_type: string;
  base_value_krw: number;
  items: RebalancingItem[];
  analyzed_at: string;
  current_portfolio_annual_dividend: number;
  target_portfolio_annual_dividend: number;
  target_weighted_cagr_10y_pct?: number | null;
  current_weighted_cagr_10y_pct?: number | null;
  ticker_account_map: Record<string, TickerAccountInfo[]>;
  available_cash_krw?: number;
  diagnosis_context?: DiagnosisContext | null;
}

export const analyzePortfolio = (
  id: string,
  accountIds?: string[],
  /** 실시간 잔고 재분석 — 조회한 계좌의 원화 예수금 변화분(실시간 − 동기화, plans/175 B) */
  depositKrwDelta?: number,
) => {
  const params = new URLSearchParams();
  if (accountIds?.length) {
    for (const aid of accountIds) params.append("account_ids", aid);
  }
  if (depositKrwDelta !== undefined) {
    params.append("deposit_krw_delta", String(Math.round(depositKrwDelta)));
  }
  return apiGet<RebalancingAnalysis>(`/rebalancing/portfolios/${id}/analyze`, {
    params: params.size > 0 ? params : undefined,
  });
};

// ── 리밸런싱 실행 ─────────────────────────────────────────────

export interface ExecutionOrderItem {
  ticker: string;
  name: string;
  market: string;
  side: "BUY" | "SELL";
  quantity: number;
  account_id?: string | null;
  order_type: "MARKET" | "LIMIT";
  limit_price?: number | null; // 국내=KRW, 해외=USD
  /** 주문 시점 참고 시세(시장 통화) — 결과·이력 가격 표시용, 브로커 주문에는 쓰이지 않는다 */
  reference_price?: number | null;
}

export interface ExecutionRequest {
  account_id?: string | null;
  orders: ExecutionOrderItem[];
  strategy?: "FULL" | "BUY_ONLY" | "TWO_PHASE";
  /** 확인 화면 1회당 하나 — 응답을 못 받았을 때 주문이 두 번 나가지 않게 서버가 선점한다 */
  idempotency_key?: string;
}

export interface OrderResult {
  ticker: string;
  name: string;
  market: string;
  side: "BUY" | "SELL";
  quantity: number;
  status: "SUCCESS" | "FAILED" | "SKIPPED";
  order_no: string | null;
  error_msg: string | null;
  order_type?: string;
  price?: number | null;
  /** 저장된 주문 결과 id — 미체결 취소 대상 지정용 (이력 저장 실패 시 없음) */
  result_id?: string | null;
  cancel_status?: "CANCELED" | "CANCEL_FAILED" | null;
  cancel_message?: string | null;
  /** 서버 판정: 접수된 당일 주문 등 취소 요청이 가능한 주문. 체결 여부는 증권사 응답으로만 확정된다 */
  cancelable?: boolean;
  /** 키움 해외 매수의 예상 결제 통화 — KRW면 원화주문으로 달러 부족분을 원화로 냈다(응답 전용, 이력엔 없음) */
  settlement_currency?: "USD" | "KRW" | null;
}

export interface OrderCancelResponse {
  result_id: string;
  cancel_status: "CANCELED" | "CANCEL_FAILED";
  /** 실패 사유 원문(이력의 cancel_message와 같은 형태) — 성공이면 null */
  cancel_message: string | null;
  /** 토스트용 안내 문장 */
  message: string;
}

/** 실행된 주문의 미체결 수량 취소 — 이미 체결된 수량은 취소되지 않는다 */
export const cancelExecutionOrder = (resultId: string): Promise<OrderCancelResponse> =>
  apiPost<OrderCancelResponse>(`/rebalancing/history/results/${resultId}/cancel`);

export interface ExecutionResult {
  account_id: string;
  account_name: string;
  is_mock: boolean;
  orders: OrderResult[];
  success_count: number;
  fail_count: number;
  executed_at: string;
}

export const executeRebalancing = (
  portfolioId: string,
  body: ExecutionRequest,
): Promise<ExecutionResult[]> =>
  apiPost<ExecutionResult[]>(`/rebalancing/portfolios/${portfolioId}/execute`, body);

// ── KIS 실시간 잔고 조회 ──────────────────────────────────────

export interface KisBalancePosition {
  ticker: string;
  name: string;
  market: string;
  quantity: number;
  avg_price: number;
  current_price: number;
  value_krw: number;
}

export interface KisBalanceResponse {
  account_id: string;
  account_name: string;
  is_mock: boolean;
  positions: KisBalancePosition[];
  deposit_krw: number;
  orderable_krw: number | null;
  /** false면 해외 잔고 조회 실패로 positions에 해외 보유분이 빠져 있다 */
  overseas_known?: boolean;
  /** 달러 예수금(원화 환산 전). null = 해외 조회 실패·미지원 */
  deposit_usd?: number | null;
  error?: string | null;
}

export const fetchBrokerBalance = (accountId: string): Promise<KisBalanceResponse> =>
  apiGet<KisBalanceResponse>(`/rebalancing/broker-balance/${accountId}`);

export const fetchAllBrokerBalances = (): Promise<KisBalanceResponse[]> =>
  apiGet<KisBalanceResponse[]>(`/rebalancing/broker-balance-all`);

// ── 지금 계획 생성 (대기 플랜 생성 + 이메일 발송, AUTO와 동일 파이프라인) ──────────

export interface ExecutionPlanOverride {
  account_id?: string | null;
  strategy?: "FULL" | "BUY_ONLY" | "TWO_PHASE";
  order_type?: "MARKET" | "LIMIT";
}

export interface ExecutionPlanResult {
  status:
    | "PLAN_GENERATED"
    | "NO_DRIFT"
    | "ALREADY_PENDING"
    | "MARKET_BLOCKED"
    | "TAX_BLOCKED"
    | "DAILY_CAP_BLOCKED"
    | "GENERATION_IN_PROGRESS"
    | "USD_RATE_UNAVAILABLE";
  message: string;
  email_sent: boolean;
  plan_id: string | null;
  buy_count: number;
  sell_count: number;
}

/** 즉시 체결이 아니라 AUTO와 동일하게 대기 플랜을 생성한다(매수는 대기 후 자동 실행, 매도는 이메일 승인). */
export const createRebalancingExecutionPlan = (
  portfolioId: string,
  override?: ExecutionPlanOverride,
  /** PER_ACCOUNT 스코프 포트폴리오는 어느 계좌 전용 알림 행을 실행할지 지정해야 한다. */
  scopeAccountId?: string,
): Promise<ExecutionPlanResult> =>
  apiPost<ExecutionPlanResult>(`/rebalancing/portfolios/${portfolioId}/quick-execute`, override, {
    params: scopeAccountId ? { account_id: scopeAccountId } : undefined,
  });

// ── 실행 이력 ──────────────────────────────────────────────

export type ExecutionTrigger = "MANUAL" | "AUTO" | "DIRECT";

/** 직접 주문 행 한 줄 요약(plans/212 D2) */
export interface DirectOrderLine {
  ticker: string | null;
  name: string | null;
  action: "BUY" | "SELL" | "SKIPPED" | string;
  quantity: number | null;
}

export interface RebalancingExecutionSummary {
  id: string;
  portfolio_id: string | null;
  /** DIRECT = 자산탭 계좌별 직접 주문(plans/208, 포트폴리오 없음) */
  triggered_by: "MANUAL" | "AUTO" | "DIRECT";
  strategy: "FULL" | "BUY_ONLY" | "TWO_PHASE";
  total_success: number;
  total_fail: number;
  total_skipped: number;
  executed_at: string;
  /** DIRECT 행만 — 옛 서버 응답엔 없다 */
  direct_order?: DirectOrderLine | null;
}

export interface RebalancingExecutionDetail extends RebalancingExecutionSummary {
  results: ExecutionResult[] | null;
}

export const fetchRebalancingHistory = (
  limit = 20,
  skip = 0,
  triggeredBy?: ExecutionTrigger,
): Promise<RebalancingExecutionSummary[]> =>
  apiGet<RebalancingExecutionSummary[]>(`/rebalancing/history`, {
    params: triggeredBy ? { limit, skip, triggered_by: triggeredBy } : { limit, skip },
  });

export const fetchRebalancingExecutionDetail = (id: string): Promise<RebalancingExecutionDetail> =>
  apiGet<RebalancingExecutionDetail>(`/rebalancing/history/${id}`);

// ── 드리프트 요약 (대시보드용 경량 조회) ────────────────────────

export interface PortfolioDriftSummary {
  portfolio_id: string;
  portfolio_name: string;
  needs_rebalancing: boolean;
  threshold_pct: number;
  /** 상대 이탈 기준(목표 대비 %) — null이면 끔(plans/136) */
  relative_threshold_pct?: number | null;
  max_drift_pct: number;
  drifted_items_count: number;
  has_composite_signal?: boolean;
  composite_reason?: string | null;
  has_alert_configured?: boolean;
  // ── 시점 판단(plans/136) — 구버전 응답엔 없음 ──
  timing?: RebalancingTiming | null;
  timing_reason?: string | null;
  /** 주문이 한 건이라도 성공한 마지막 리밸런싱(ISO) */
  last_rebalanced_at?: string | null;
  /** 스케줄 알림의 다음 실행·발송일(YYYY-MM-DD, KST) */
  next_scheduled_date?: string | null;
  schedule_type?: string | null;
  /** 판정이 기댄 보유·예수금의 마지막 동기화 시각(ISO, 범위 계좌 중 최신) — 수기 계좌만이면 null(plans/190) */
  basis_synced_at?: string | null;
  estimated_trade_krw?: number;
  estimated_cost_krw?: number;
  estimated_overseas_gain_krw?: number;
}

/** 진단 행 시점 판정 — 백엔드 `timing_verdict.decide_timing` */
export type RebalancingTiming = "NOW" | "SPLIT" | "HOLD" | "WATCH" | "OK";

export const fetchDriftSummary = (): Promise<PortfolioDriftSummary[]> =>
  apiGet<PortfolioDriftSummary[]>(`/rebalancing/drift-summary`);

// ── 복합신호(시장/리스크) 상태 (진단탭 상단 배너 전용, 유저 단위) ────────────

export interface CompositeSignalStatus {
  enabled: boolean;
  triggered: boolean;
  reason: string | null;
}

export const fetchCompositeSignalStatus = (): Promise<CompositeSignalStatus> =>
  apiGet<CompositeSignalStatus>(`/rebalancing/composite-signal`);

// ── 목표 역산 추천 (로드맵 A 3단계) ──────────────────────────────

export interface GoalRecommendationItem {
  ticker: string;
  name: string;
  market: string;
  weight: number;
  /** 실시간 조회된 종목별 배당수익률(%) — 배당 목표 제약은 포트폴리오 전체 가중평균에만 걸리므로,
   * 저배당 종목도 분산 목적으로 포함될 수 있다. 조회 실패/데이터 없음이면 null. */
  dividend_yield_pct: number | null;
}

/** 등록된 후보만으로 배당 목표를 달성할 수 없을 때 제안되는 미등록 고배당 후보 — 아직
 * 저장되지 않았으며, 사용자가 "후보에 추가" 버튼으로 승인해야만 저장된다. */
export interface SuggestedGoalCandidate {
  ticker: string;
  name: string;
  market: string;
  asset_class: AssetClass;
  dividend_yield_pct: number | null;
}

/** 배당 목표 대비 판정 상태 — "unreachable"(등록후보로 달성 불가) | "improvable"(달성했지만
 * 더 나은 후보 존재) | "optimal"(달성했고 더 나은 후보 없음) | null(배당목표 미설정). */
export type DividendGoalStatus = "unreachable" | "improvable" | "optimal" | null;

export interface GoalRecommendation {
  generated_at: string;
  /** 1시간 캐시가 끝나 지난 결과를 주고 서버가 다시 계산 중 — 구버전 서버는 없음 */
  is_stale?: boolean;
  is_configured: boolean;
  required_return_pct: number | null;
  required_dividend_yield_pct: number | null;
  recommended_items: GoalRecommendationItem[];
  expected_return_pct: number | null;
  expected_dividend_yield_pct: number | null;
  expected_volatility_pct: number | null;
  note: string | null;
  cagr_lookback_years: number;
  risk_tolerance: GoalRiskTolerance;
  max_weight_pct: number;
  market_signal_level: MarketRiskLevel | null;
  age_bracket?: string | null;
  includes_cash_equivalent?: boolean;
  suggested_candidates: SuggestedGoalCandidate[];
  dividend_goal_status?: DividendGoalStatus;
}

export const fetchOverallGoalRecommendation = (): Promise<GoalRecommendation> =>
  apiGet<GoalRecommendation>(`/rebalancing/goal-recommendation`);

// ── 후보 ETF 중복·총보수 비교 — 정보 제공 전용(후보 목록·추천 비중 불변) ──────

/** 국내는 Naver, 해외는 yfinance 기준. 모든 값은 참고용이며 조회 실패 시 null. */
export interface EtfProfile {
  ticker: string;
  market: string;
  /** 연 총보수(%) — 예: 0.0068 = 0.0068% */
  ter_pct: number | null;
  base_index: string | null;
  issuer: string | null;
  tracking_error_pct: number | null;
}

export interface OverlapMember {
  ticker: string;
  name: string;
  market: string;
  held: boolean;
  candidate: boolean;
  ter_pct: number | null;
  base_index: string | null;
}

/** SAME_INDEX: 같은 지수 추종 / HIGH_CORR: 최근 1년 주간 수익률 상관 0.97 이상(사실상 같은 움직임) */
export type OverlapReason = "SAME_INDEX" | "HIGH_CORR";

export interface OverlapGroup {
  reasons: OverlapReason[];
  max_correlation: number | null;
  members: OverlapMember[];
  cheapest_ticker: string | null;
  cheapest_market: string | null;
  /** 그룹 내 최고-최저 총보수 차이(%p) */
  ter_gap_pct: number | null;
}

export interface CandidateOverlap {
  groups: OverlapGroup[];
  profiles: EtfProfile[];
  /** false면 시세 조회 실패로 "움직임 유사" 판정을 못 함(같은 지수 판정만) */
  price_data_available: boolean;
}

export interface OverlapCandidateInput {
  ticker: string;
  name: string;
  market: string;
  asset_class?: AssetClass;
}

/** `candidates` 생략 시 저장된 후보 목록 기준. 후보 관리 모달은 저장 전 편집 중 목록을 보낸다. */
export const analyzeCandidateOverlap = (
  candidates?: OverlapCandidateInput[],
): Promise<CandidateOverlap> =>
  apiPost<CandidateOverlap>(
    `/rebalancing/candidates/overlap`,
    candidates
      ? {
          candidates: candidates.map(({ ticker, name, market, asset_class }) => ({
            ticker,
            name,
            market,
            asset_class,
          })),
        }
      : {},
  );

// ── 투자기간별(단기/중기/장기) 추천 — 목표 역산이 아닌 리스크 성향 재배분 ──────

/** 단일 소스는 @/constants/assets — 포트폴리오 편집기의 CASH_EQUIVALENT 항목과 동일 식별자를 공유한다. */
export { CASH_EQUIVALENT_TICKER } from "@/constants/assets";

export interface HorizonGoalRecommendation {
  investment_horizon: "SHORT_TERM" | "MID_TERM" | "LONG_TERM";
  tax_type: AccountTaxType;
  base_krw: number;
  account_count: number;
  recommended_items: GoalRecommendationItem[];
  required_dividend_yield_pct: number | null;
  expected_return_pct: number | null;
  expected_dividend_yield_pct: number | null;
  expected_volatility_pct: number | null;
  risk_tolerance: GoalRiskTolerance;
  max_weight_pct: number;
  includes_cash_equivalent: boolean;
  market_signal_level: MarketRiskLevel | null;
  note: string | null;
  suggested_candidates: SuggestedGoalCandidate[];
  dividend_goal_status?: DividendGoalStatus;
}

export interface HorizonRecommendationResponse {
  generated_at: string;
  is_stale?: boolean;
  recommendations: HorizonGoalRecommendation[];
}

export const fetchHorizonGoalRecommendations = (): Promise<HorizonRecommendationResponse> =>
  apiGet<HorizonRecommendationResponse>(`/rebalancing/goal-recommendation/by-horizon`);

// ── 연령대별 추천 — 목표 역산이 아닌 나이 구간별 리스크 성향 + 주식비중 상/하한 재배분 ──

export const fetchAgeGoalRecommendation = (): Promise<GoalRecommendation> =>
  apiGet<GoalRecommendation>(`/rebalancing/goal-recommendation/by-age`);

// ── 적용 전 비교 미리보기 — 포트폴리오의 현재 목표 비중에 대한 기대수익률/배당수익률/변동성 ──────

export interface PortfolioExpectedMetrics {
  expected_return_pct: number | null;
  expected_dividend_yield_pct: number | null;
  expected_volatility_pct: number | null;
}

export const fetchPortfolioExpectedMetrics = (
  portfolioId: string,
): Promise<PortfolioExpectedMetrics> =>
  apiGet<PortfolioExpectedMetrics>(`/rebalancing/portfolios/${portfolioId}/expected-metrics`);
