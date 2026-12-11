import { useQuery } from "@tanstack/react-query";
import { useExchangeRate } from "./useExchangeRate";
import { useChallenges } from "./useChallenges";
import { REFETCH_INTERVAL } from "@/constants/queryConfig";
import { isNativePlatform } from "@/utils/platform";
import { accountsQuery, dashboardQuery, marketSignalQuery } from "@/api/queryOptions";

// 네이티브 앱은 포그라운드에 있는 동안만 쓰이고 복귀 시 갱신되므로 주기 폴링을 끈다(PortfolioPage와 동일) —
// 화면을 켜 둔 채 두면 5분마다 대시보드 재계산 요청이 이어졌다
const DASHBOARD_POLL = isNativePlatform() ? false : REFETCH_INTERVAL.DASHBOARD;
// 배당 대기 응답을 다시 받는 횟수 상한 — 서버 데우기가 계속 실패해도 15초 폴링이 끝없이 이어지지 않게
const MAX_DIVIDEND_PENDING_UPDATES = 20;

/** 배당 계산 대기 중이면 짧게 다시 받는다(plans/213 A2) */
export function dashboardRefetchInterval(query: {
  state: { data?: { dividend_pending?: boolean }; dataUpdateCount: number };
}): number | false {
  if (
    query.state.data?.dividend_pending &&
    query.state.dataUpdateCount < MAX_DIVIDEND_PENDING_UPDATES
  )
    return REFETCH_INTERVAL.DIVIDEND_PENDING;
  return DASHBOARD_POLL;
}

export function useDashboardData() {
  const { data, isLoading, error, dataUpdatedAt, refetch } = useQuery({
    ...dashboardQuery,
    refetchInterval: dashboardRefetchInterval,
    refetchOnWindowFocus: false,
  });

  // 주식 평가손익(lite overview)·목표 달성 예상월(적립 분석)은 대시보드 응답에 함께 온다(plans/151 B1)

  const {
    data: accounts = [],
    isLoading: accountsLoading,
    isError: accountsFailed,
  } = useQuery(accountsQuery);

  const {
    data: challenges = [],
    isLoading: challengesLoading,
    isError: challengesError,
  } = useChallenges();

  const exchangeRate = useExchangeRate();

  const { data: marketSignal } = useQuery({
    ...marketSignalQuery,
    refetchOnWindowFocus: false,
  });

  return {
    data,
    isLoading,
    error,
    dataUpdatedAt,
    refetch,
    accounts,
    accountsLoading,
    accountsFailed,
    exchangeRate,
    marketSignal,
    challenges,
    challengesLoading,
    challengesError,
  };
}
