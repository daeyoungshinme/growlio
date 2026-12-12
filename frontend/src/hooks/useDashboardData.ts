import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useExchangeRate } from "./useExchangeRate";
import { useChallenges } from "./useChallenges";
import { REFETCH_INTERVAL } from "@/constants/queryConfig";
import { isNativePlatform } from "@/utils/platform";
import { accountsQuery, dashboardQuery, marketSignalQuery } from "@/api/queryOptions";

// 네이티브 앱은 포그라운드에 있는 동안만 쓰이고 복귀 시 갱신되므로 주기 폴링을 끈다(PortfolioPage와 동일) —
// 화면을 켜 둔 채 두면 5분마다 대시보드 재계산 요청이 이어졌다
const DASHBOARD_POLL = isNativePlatform() ? false : REFETCH_INTERVAL.DASHBOARD;
// 배당 대기 응답을 짧게 다시 받는 시간 상한 — 서버 데우기가 계속 실패해도 15초 폴링이 끝없이 이어지지 않게
const MAX_DIVIDEND_PENDING_MS = 5 * 60_000;

/**
 * 배당 계산 대기 중이면 짧게 다시 받는다(plans/213 A2). 상한은 이번 대기가 시작된 시각부터 잰다 —
 * `dataUpdateCount`는 누적인 데다 persist 캐시에서 복원돼, 오래 쓴 화면에선 첫 대기부터 상한을 넘었다(plans/215 A2).
 */
export function createDashboardRefetchInterval() {
  let pendingSince: number | null = null;
  return (query: { state: { data?: { dividend_pending?: boolean } } }): number | false => {
    if (!query.state.data?.dividend_pending) {
      pendingSince = null;
      return DASHBOARD_POLL;
    }
    pendingSince ??= Date.now();
    return Date.now() - pendingSince < MAX_DIVIDEND_PENDING_MS
      ? REFETCH_INTERVAL.DIVIDEND_PENDING
      : DASHBOARD_POLL;
  };
}

export function useDashboardData() {
  const [refetchInterval] = useState(createDashboardRefetchInterval);
  const { data, isLoading, error, dataUpdatedAt, refetch } = useQuery({
    ...dashboardQuery,
    refetchInterval,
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
