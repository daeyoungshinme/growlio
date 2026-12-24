import { queryOptions } from "@tanstack/react-query";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { REFETCH_INTERVAL, STALE_TIME } from "@/constants/queryConfig";
import { fetchAccounts, fetchExchangeRate } from "@/api/assets";
import { fetchDipBuyStatus } from "@/api/dipBuy";
import {
  fetchAlertUnreadCount,
  fetchExchangeRateAlerts,
  fetchRebalancingAlerts,
} from "@/api/alerts";
import {
  fetchDailyChanges,
  fetchPortfolioOverview,
  fetchPortfolioOverviewForAccounts,
  fetchPortfolioOverviewLite,
  fetchPortfolios,
  type DailyChange,
} from "@/api/portfolios";
import { fetchSettings } from "@/api/settings";
import { fetchMarketOutlook, fetchMarketSignal } from "@/api/marketSignals";
import { fetchDCAAnalysis, fetchDividendPlan, fetchFxGain, fetchFxPlan } from "@/api/invest";
import { fetchIsaStatus, fetchTaxSummary } from "@/api/tax";
import { fetchActionItems, fetchDashboard } from "@/api/dashboard";
import { fetchChallenges } from "@/api/challenges";
import { fetchRecentPlanLegs } from "@/api/rebalancingPlan";
import {
  fetchCompositeSignalStatus,
  fetchDriftSummary,
  fetchOverallGoalRecommendation,
} from "@/api/rebalancing";

/*
 * 여러 화면이 같은 키로 조회하는 쿼리의 단일 정의 — 화면마다 queryFn·staleTime을 따로 적으면 진입 화면에 따라
 * 재조회 여부가 달라진다(포트폴리오 13곳 중 6곳이 staleTime 누락으로 전역 SHORT였다, plans/78 B2).
 * queryFn은 화살표로 감싼다 — 모듈 로드 시점에 fetch 함수를 읽지 않아, 일부 export만 목킹한 테스트에서도 import가 깨지지 않는다.
 * 사용: `useQuery(portfoliosQuery)`, 조건부면 `useQuery({ ...portfoliosQuery, enabled })`, 프리페치도 그대로 넘긴다.
 */

/** 홈 대시보드 — 화면과 부팅·로그인 프리페치가 같은 staleTime을 쓰도록(프리페치만 기본값이면 홈 진입 즉시 재조회) */
export const dashboardQuery = queryOptions({
  queryKey: QUERY_KEYS.dashboard,
  queryFn: () => fetchDashboard(),
  staleTime: STALE_TIME.EXCHANGE_RATE, // 5분 — 백엔드 캐시 TTL(5분)과 동기화
});

/** 세금 요약 — 절세 카드(연도·계좌 선택)와 건강보험 위험 카드(올해·전체)가 캐시를 공유한다 */
export const taxSummaryQuery = (year: number, accountId?: string | null) =>
  queryOptions({
    queryKey: QUERY_KEYS.taxSummary(year, accountId),
    queryFn: () => fetchTaxSummary(year, accountId),
    staleTime: STALE_TIME.LONG,
  });

export const portfoliosQuery = queryOptions({
  queryKey: QUERY_KEYS.portfolios,
  queryFn: () => fetchPortfolios(),
  staleTime: STALE_TIME.MEDIUM,
});

/** USD/KRW 환율 — ExchangeRateProvider와 대시보드 프리페치가 같은 staleTime을 쓰도록 (plans/101 C3) */
export const exchangeRateQuery = queryOptions({
  queryKey: QUERY_KEYS.exchangeRate,
  queryFn: () => fetchExchangeRate(),
  staleTime: STALE_TIME.EXCHANGE_RATE,
  refetchInterval: REFETCH_INTERVAL.EXCHANGE_RATE,
});

/** 환율 알림 목록 — 설정 화면과 환전 계획 카드(등록 여부 표시)가 함께 쓴다 */
export const exchangeRateAlertsQuery = queryOptions({
  queryKey: QUERY_KEYS.exchangeRateAlerts,
  queryFn: () => fetchExchangeRateAlerts(),
});

/** 최근 대기 플랜 leg — 리밸런싱 이력 탭과 적립 계획 배너(환전 대기 안내)가 같은 캐시를 쓴다(plans/132 D3) */
export const rebalancingPlansQuery = queryOptions({
  queryKey: QUERY_KEYS.rebalancingPlans,
  queryFn: () => fetchRecentPlanLegs(30),
  staleTime: STALE_TIME.VERY_SHORT,
});

export const settingsQuery = queryOptions({
  queryKey: QUERY_KEYS.settings,
  queryFn: () => fetchSettings(),
  staleTime: STALE_TIME.LONG,
});

export const marketSignalQuery = queryOptions({
  queryKey: QUERY_KEYS.marketSignal,
  queryFn: () => fetchMarketSignal(),
  staleTime: STALE_TIME.MEDIUM,
});

/** 시장 종합 판단 — 진단 탭 배너 헤더·요약 칩이 공유. 서버 입력(매크로·차트)이 캐시라 1시간 */
export const marketOutlookQuery = queryOptions({
  queryKey: QUERY_KEYS.marketOutlook,
  queryFn: () => fetchMarketOutlook(),
  staleTime: STALE_TIME.LONG,
});

/** 홈 "지금 할 일" — 카드·하단 내비 배지·부팅 프리페치가 공유. 백엔드는 결과 캐시가 없는 무거운 집계라 5분 —
 * 관련 변경(sync·포트폴리오·알림·거래·전술 등)은 무효화 헬퍼가 정밀하게 지운다(plans/125 C5) */
export const actionItemsQuery = queryOptions({
  queryKey: QUERY_KEYS.actionItems,
  queryFn: () => fetchActionItems(),
  staleTime: STALE_TIME.FIVE_MINUTES,
});

/** 적립 챌린지 목록 + 진행률 — 홈·계획 탭·하단 내비 배지·부팅 프리페치 공용 */
export const challengesQuery = queryOptions({
  queryKey: QUERY_KEYS.challenges,
  queryFn: () => fetchChallenges(),
  staleTime: STALE_TIME.MEDIUM,
});

export const driftSummaryQuery = queryOptions({
  queryKey: QUERY_KEYS.driftSummary,
  queryFn: () => fetchDriftSummary(),
  staleTime: STALE_TIME.MEDIUM,
});

export const compositeSignalStatusQuery = queryOptions({
  queryKey: QUERY_KEYS.compositeSignalStatus,
  queryFn: () => fetchCompositeSignalStatus(),
  staleTime: STALE_TIME.LONG,
});

// 계좌 목록은 계좌 CRUD·sync 시 명시적으로 무효화되므로 오래 신선하게 둔다 — 화면마다 30초~1시간이 섞여 있어
// 리밸런싱·자산 화면에 들어갈 때마다 거의 매번 재조회됐다.
export const accountsQuery = queryOptions({
  queryKey: QUERY_KEYS.accounts,
  queryFn: () => fetchAccounts(),
  staleTime: STALE_TIME.FIVE_MINUTES,
});

// 자산탭 투자현황(계좌 선택) — null은 전체 계좌(합산 제외 계좌 제외)
export const portfolioOverviewQuery = (accountId: string | null = null) =>
  queryOptions({
    queryKey: QUERY_KEYS.portfolioOverview(accountId),
    queryFn: () => fetchPortfolioOverview(accountId),
    staleTime: STALE_TIME.EXCHANGE_RATE,
  });

// 종목 현황 전일 대비 등락률 — 서버 캐시 15분, 화면은 5분마다 다시 받는다
export const dailyChangesQuery = queryOptions({
  queryKey: QUERY_KEYS.dailyChanges,
  queryFn: () => fetchDailyChanges(),
  staleTime: STALE_TIME.EXCHANGE_RATE,
  select: (d: { items: DailyChange[] }) =>
    Object.fromEntries(d.items.map((c) => [`${c.ticker}-${c.market}`, c.change_pct])),
});

// 편집기 "현재 보유 종목으로 채우기" — 고른 계좌를 한 요청으로(계좌마다 부르면 라우트 한도 10/분에 걸린다,
// plans/161 A). 지정 조회라 합산 제외 계좌도 포함해 분석 대상과 같다
export const portfolioOverviewAccountsQuery = (accountIds: string[]) =>
  queryOptions({
    queryKey: QUERY_KEYS.portfolioOverviewAccounts(accountIds),
    queryFn: () => fetchPortfolioOverviewForAccounts(accountIds),
    staleTime: STALE_TIME.EXCHANGE_RATE,
  });

// 동기화·거래 입력 시 무효화된다 — 대시보드는 여기에 폴링만 덧붙인다
export const portfolioOverviewLiteQuery = queryOptions({
  queryKey: QUERY_KEYS.portfolioOverviewLite,
  queryFn: () => fetchPortfolioOverviewLite(),
  staleTime: STALE_TIME.FIVE_MINUTES,
});

export const rebalancingAlertsQuery = queryOptions({
  queryKey: QUERY_KEYS.rebalancingAlerts,
  queryFn: () => fetchRebalancingAlerts(),
  staleTime: STALE_TIME.MEDIUM,
});

/** 지난 추천(`is_stale`)을 받았으면 서버가 다시 계산을 마칠 때까지 짧게 다시 받는다 — 아니면 끈다(plans/212 B4) */
export function staleRecommendationRefetch(query: {
  state: { data?: { is_stale?: boolean } | undefined };
}): number | false {
  return query.state.data?.is_stale ? REFETCH_INTERVAL.STALE_RECOMMENDATION : false;
}

export const goalRecommendationOverallQuery = queryOptions({
  queryKey: QUERY_KEYS.goalRecommendationOverall,
  queryFn: () => fetchOverallGoalRecommendation(),
  staleTime: STALE_TIME.LONG,
  refetchInterval: staleRecommendationRefetch,
  // 영속 캐시(main.tsx PERSIST_QUERY_KEYS)에 남도록 — 기본 30분 gcTime이면 탭을 한동안 안 열 때
  // 저장본에서 빠져 재방문이 다시 콜드 계산(수십 초)을 기다렸다
  gcTime: STALE_TIME.DAY,
});

export const dcaAnalysisQuery = queryOptions({
  queryKey: QUERY_KEYS.dcaAnalysis,
  queryFn: () => fetchDCAAnalysis(),
  staleTime: STALE_TIME.EXCHANGE_RATE, // 5분 — 백엔드 캐시 TTL과 동기화
});

/** 배당 계획 — 계획 탭 배당 계획 섹션과 자산 탭 연도별 실수령 배당 차트가 공유 */
export const dividendPlanQuery = queryOptions({
  queryKey: QUERY_KEYS.dividendPlan,
  queryFn: () => fetchDividendPlan(),
  staleTime: STALE_TIME.MEDIUM,
});

export const isaStatusQuery = queryOptions({
  queryKey: QUERY_KEYS.isaStatus,
  queryFn: () => fetchIsaStatus(),
  staleTime: STALE_TIME.MEDIUM,
});

/** 달러 환전 계획 카드의 기본 기간(개월) — 카드 첫 탭("3개월")과 페이지 프리페치가 같은 키를 쓰게 */
export const FX_PLAN_DEFAULT_MONTHS = 3;

/** 달러 환전 계획 — 카드와 `InvestPlanPage` 프리페치(lazy 청크 로드와 동시에 출발, plans/127)가 공유 */
export const fxPlanQuery = (months: number, portfolioId: string | null) =>
  queryOptions({
    queryKey: QUERY_KEYS.fxPlan(months, portfolioId),
    queryFn: () => fetchFxPlan(months, portfolioId),
    staleTime: STALE_TIME.FIVE_MINUTES,
  });

/** 환차손익 — 환전 탭(전체)과 투자현황(고른 계좌)이 공유 */
export const fxGainQuery = (accountId: string | null) =>
  queryOptions({
    queryKey: QUERY_KEYS.fxGain(accountId),
    queryFn: () => fetchFxGain(accountId),
    staleTime: STALE_TIME.FIVE_MINUTES,
  });

/** 낙폭 추매 안내 — 지수 낙폭·구간 상태·이번 추매 금액과 종목(plans/147). 시세 조회가 있어 5분 */
export const dipBuyQuery = queryOptions({
  queryKey: QUERY_KEYS.dipBuy,
  queryFn: fetchDipBuyStatus,
  staleTime: STALE_TIME.FIVE_MINUTES,
});

/** 새 알림 수 — 내비 "설정" 점·설정 화면 "알림 수신함" 행이 같은 키로 본다(plans/261 D) */
export const alertUnreadCountQuery = queryOptions({
  queryKey: QUERY_KEYS.alertUnreadCount,
  // 감싸서 부른다 — 이 함수가 없는 테스트 mock도 모듈을 불러올 수 있게(조회할 때만 접근)
  queryFn: () => fetchAlertUnreadCount(),
  staleTime: STALE_TIME.MEDIUM,
});
