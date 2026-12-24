export const QUERY_KEYS = {
  dashboard: ["dashboard"] as const,
  // portfolioOverviewBase: invalidateQueries 프리픽스 매칭용 — 계좌 필터(전체/개별) 전 변형 포함
  portfolioOverviewBase: ["portfolio-overview"] as const,
  portfolioOverview: (accountId?: string | null) =>
    ["portfolio-overview", accountId ?? "all"] as const,
  portfolioOverviewLite: ["portfolio-overview", "lite"] as const,
  // 보유 종목 등락률 — overview 프리픽스 밖에 둔다: 아래에 두면 외부 시세(Yahoo) 조회 내내 상단 로딩바(overview
  // 프리픽스)가 떠 있었다. 보유 변경 무효화는 queryInvalidation의 HOLDINGS_QUERY_KEYS가 명시적으로 탄다(plans/213 C4)
  dailyChanges: ["daily-changes"] as const,
  // 여러 계좌 지정 조회 — id는 정렬해 넣는다(조합 순서와 무관하게 같은 키)
  portfolioOverviewAccounts: (accountIds: string[]) =>
    ["portfolio-overview", "accounts", ...[...accountIds].sort()] as const,
  // indexExposureBase: 무효화 프리픽스 전용 — 계좌 필터(전체/개별) 전 변형 포함
  indexExposureBase: ["index-exposure"] as const,
  indexExposure: (accountId?: string | null) => ["index-exposure", accountId ?? "all"] as const,
  // 포트폴리오 편집기 "지수로 묶기" 제안 — indexExposureBase 하위라 sync·계좌 CUD 무효화를 공유
  indexGroupSuggestions: (accountIds: string[] | null) =>
    ["index-exposure", "group-suggestions", accountIds?.slice().sort().join(",") ?? "all"] as const,
  portfolios: ["portfolios"] as const,
  accounts: ["accounts"] as const,
  accountPositions: (accountId: string) => ["account-positions", accountId] as const,
  /** 무효화 프리픽스 전용 — 계좌별 보유 종목 목록 전부 */
  accountPositionsBase: ["account-positions"] as const,
  transactions: (accountId: string) => ["transactions", accountId] as const,
  /** 무효화 프리픽스 전용 — 연도별(`allTransactions`)·합계(`transactionSummary`)·계좌별(`transactions(id)`)을 함께 지운다 */
  transactionsBase: ["transactions"] as const,
  allTransactions: (year: number) => ["transactions", "all", year] as const,
  /** 계좌·유형별 거래 합계 — transactionsBase 프리픽스로 함께 무효화된다 */
  transactionSummary: ["transactions", "summary"] as const,
  /** 홈 최근 입출금 3건(plans/158 D3) — transactionsBase 프리픽스로 함께 무효화된다 */
  recentTransactions: ["transactions", "recent"] as const,
  // 연간 결산(plans/261 E) — 서버 캐시도 5분이라 무효화하지 않고 staleTime으로만 새로 받는다
  annualReport: (year: number) => ["annual-report", year] as const,
  // 기간별 매수(계좌관리 › 기간별 매수). periodPurchasesBase는 무효화 프리픽스 전용
  periodPurchasesBase: ["period-purchases"] as const,
  periodPurchases: (
    period: "month" | "year",
    year: number,
    month: number | null,
    accountId?: string | null,
  ) => ["period-purchases", period, year, month ?? 0, accountId ?? "all"] as const,
  trades: ["trades"] as const,
  tradesFor: (accountId: string, ticker: string, market: string) =>
    ["trades", accountId, ticker, market] as const,
  dividendByTickerBase: ["dividend-by-ticker"] as const,
  dividendByTicker: (accountId?: string | null) =>
    ["dividend-by-ticker", accountId ?? "all"] as const,
  dividendSummaryBase: ["dividend-summary"] as const,
  dividendSummary: (accountId?: string | null) => ["dividend-summary", accountId ?? "all"] as const,
  dividendPositionsBase: ["dividend-positions"] as const,
  dividendPositions: (accountId?: string | null) =>
    ["dividend-positions", accountId ?? "all"] as const,
  dcaAnalysis: ["dca-analysis"] as const,
  dividendPlan: ["dividend-plan"] as const,
  /** 환차손익 — fxGainBase는 무효화 프리픽스 전용 */
  fxGainBase: ["fx-gain"] as const,
  fxGain: (accountId: string | null) => ["fx-gain", accountId] as const,
  /** 달러 환전 계획 — fxPlanBase는 무효화 프리픽스 전용(월 적립액 변경 시) */
  fxPlanBase: ["fx-plan"] as const,
  fxPlan: (months: number, portfolioId: string | null) =>
    ["fx-plan", months, portfolioId ?? "auto"] as const,
  /** 추가 환전 항목(여행 등, plans/123) */
  fxExtraNeeds: ["fx-extra-needs"] as const,
  /** 낙폭 추매 안내(plans/147) */
  dipBuy: ["dip-buy"] as const,
  challenges: ["challenges"] as const,
  settings: ["settings"] as const,
  /** 서버 자동 점검 중단 구간(plans/158 A) — 사용자 무관 전역 값 */
  automationHealth: ["automation-health"] as const,
  /** 계좌별 직접 주문 화면(plans/208) — 국내·미국 장 열림 여부, 주문 종목 현재가 */
  marketStatus: ["market-status"] as const,
  orderStockPrice: (ticker: string, market: string, accountId: string) =>
    ["order-stock-price", ticker, market, accountId] as const,
  /** 직접 주문 매수의 주문가능 금액(증권사 실시간 잔고) — 주문·갱신 뒤 모달이 직접 다시 받는다 */
  orderBrokerBalance: (accountId: string) => ["order-broker-balance", accountId] as const,
  exchangeRate: ["exchange-rate"] as const,
  sellTaxRate: (market: string, name: string, date: string) =>
    ["sell-tax-rate", market, name, date] as const,
  usdKrwOn: (date: string) => ["usd-krw-on", date] as const,
  exchangeRateAlerts: ["exchange-rate-alerts"] as const,
  stockPriceAlerts: ["stock-price-alerts"] as const,
  rebalancingAlerts: ["rebalancing-alerts"] as const,
  rebalancingAlertBase: ["rebalancing-alert"] as const,
  rebalancingAlert: (portfolioId: string) => ["rebalancing-alert", portfolioId] as const,
  rebalancingAlertsByAccount: (portfolioId: string) =>
    ["rebalancing-alert", portfolioId, "accounts"] as const,
  rebalancingAlertByAccount: (portfolioId: string, accountId: string) =>
    ["rebalancing-alert", portfolioId, "accounts", accountId] as const,
  rebalancingHistory: ["rebalancing-history"] as const,
  /** 실행 이력 무한 목록 — 값 형태가 달라 키를 분리하고, `rebalancingHistory` 프리픽스로 함께 무효화된다 */
  rebalancingHistoryPages: ["rebalancing-history", "pages"] as const,
  /** 유형 필터별 실행 이력 — 무효화는 `rebalancingHistory` 프리픽스로 */
  rebalancingHistoryPagesFor: (trigger: string) =>
    ["rebalancing-history", "pages", trigger] as const,
  /** 실행 1건 상세 — `rebalancingHistory` 프리픽스로 함께 무효화된다 */
  rebalancingExecutionDetail: (executionId: string) =>
    ["rebalancing-history", executionId] as const,
  rebalancingPlans: ["rebalancing-plans"] as const,
  rebalancingPlanPreview: (token: string) => ["rebalancing-plan-preview", token] as const,
  taxSummaryBase: ["tax-summary"] as const,
  taxSummary: (year: number, accountId?: string | null) =>
    ["tax-summary", year, accountId ?? "all"] as const,
  overseasPositionsTaxBase: ["overseas-positions-tax"] as const,
  overseasPositionsTax: (accountId?: string | null) =>
    ["overseas-positions-tax", accountId ?? "all"] as const,
  overseasRealizedBase: ["overseas-realized"] as const,
  overseasRealized: (year: number, accountId?: string | null) =>
    ["overseas-realized", year, accountId ?? "all"] as const,
  isaStatus: ["isa-status"] as const,
  pensionContributionBase: ["pension-contribution"] as const,
  pensionContribution: (year: number) => ["pension-contribution", year] as const,
  taxActionPlan: ["tax-action-plan"] as const,
  allocationHistoryBase: ["allocation-history"] as const,
  allocationHistory: (months: number, accountId?: string | null) =>
    ["allocation-history", months, accountId ?? "all"] as const,
  /** useInfiniteQuery 전용 — 예전 단일 조회 캐시(배열)와 데이터 모양이 달라 키를 분리한다(plans/90 B1) */
  alertHistoryPages: ["alert-history", "pages"] as const,
  /** 새 알림 수(수신함 배지, plans/261 D) */
  alertUnreadCount: ["alert-history", "unread-count"] as const,
  /** 유형 필터별 발송 이력 — 무효화는 `alertHistoryPages` 프리픽스로 */
  alertHistoryPagesFor: (alertType: string | null) =>
    ["alert-history", "pages", alertType ?? "ALL"] as const,
  insights: ["insights"] as const,
  monthlyOptimization: ["monthly-optimization"] as const,
  /** 유저 단위(전체 보유) 리스크 지표 — 포트폴리오별 조회는 없다 */
  portfolioRisk: ["portfolio-risk"] as const,
  marketSignal: ["market-signal"] as const,
  marketOutlook: ["market-outlook"] as const,
  rebalancingStrategy: (portfolioId: string) => ["rebalancing-strategy", portfolioId] as const,
  rebalancingStrategyBase: ["rebalancing-strategy"] as const,
  driftSummary: ["drift-summary"] as const,
  actionItems: ["action-items"] as const,
  compositeSignalStatus: ["composite-signal-status"] as const,
  goalRecommendationBase: ["goal-recommendation"] as const,
  goalRecommendationOverall: ["goal-recommendation", "overall"] as const,
  goalRecommendationByHorizon: ["goal-recommendation", "by-horizon"] as const,
  goalRecommendationByAge: ["goal-recommendation", "by-age"] as const,
  /** goalRecommendationBase 하위 — 후보 저장 시 `invalidateGoalRecommendationData`로 함께 갱신된다.
   * `signature`는 편집 중 목록의 식별자("saved"면 저장된 목록 기준). */
  candidateOverlap: (signature: string) =>
    ["goal-recommendation", "candidate-overlap", signature] as const,
  // portfolioExpectedMetricsBase: 무효화 프리픽스 전용 — 포트폴리오별 변형 전체
  portfolioExpectedMetricsBase: ["portfolio-expected-metrics"] as const,
  portfolioExpectedMetrics: (portfolioId: string) =>
    ["portfolio-expected-metrics", portfolioId] as const,
  goalFeasibility: (
    goalAmount: number,
    targetYear: number,
    monthlyDepositAmount: number,
    initialAmount: number,
  ) => ["goal-feasibility", goalAmount, targetYear, monthlyDepositAmount, initialAmount] as const,
  inflationSummary: ["inflation-summary"] as const,
  /** QQQ/SPY 전술 배분 국면·제안 비중(포트폴리오별) */
  tacticalStatus: (portfolioId: string) => ["tactical-status", portfolioId] as const,
  /** 무효화 프리픽스 전용 */
  tacticalStatusBase: ["tactical-status"] as const,
  /** 전술 배분을 켠 포트폴리오 목록 — tacticalStatusBase 하위라 켜기·끄기 무효화를 공유 */
  tacticalStrategies: ["tactical-status", "list"] as const,
  /** 포트폴리오 무관 시장 입력(매크로 확정 등급 + 차트 지표) — 진단 탭 시장 상황 카드, 전술 설정과 무관 */
  tacticalMarket: ["tactical-market"] as const,
  /** 전술 배분 규칙 백테스트(포트폴리오별 비중표 × 기간) */
  tacticalBacktest: (portfolioId: string, years: number) =>
    ["tactical-backtest", portfolioId, years] as const,
  /** 무효화 프리픽스 전용 */
  tacticalBacktestBase: ["tactical-backtest"] as const,
} as const;
