import { useQuery } from "@tanstack/react-query";
import { fetchAccountPositions } from "@/api/assets";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";

export interface AccountPosition {
  ticker: string;
  name: string;
  market: string;
  qty: number;
}

/** 로딩·실패를 "보유 없음"과 구분해야 하는 화면용 */
export function useAccountPositionsQuery(accountId: string, enabled: boolean) {
  return useQuery<{ positions: AccountPosition[] }>({
    queryKey: QUERY_KEYS.accountPositions(accountId),
    queryFn: () => fetchAccountPositions<AccountPosition>(accountId),
    enabled: enabled && !!accountId,
    staleTime: STALE_TIME.MEDIUM,
  });
}

export function useAccountPositions(accountId: string, enabled: boolean) {
  const { data } = useAccountPositionsQuery(accountId, enabled);
  return data?.positions ?? [];
}
