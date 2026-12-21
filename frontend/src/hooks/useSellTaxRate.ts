import { useQuery } from "@tanstack/react-query";
import { fetchSellTaxRate } from "@/api/trades";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";

export interface SellTaxRate {
  /** off: 거래세 대상 거래가 아님 · unsupported: 세율표에 없는 과거 거래 */
  status: "off" | "loading" | "error" | "unsupported" | "ready";
  /** 만분율(20 = 0.20%, 농특세 포함) — ready일 때만 */
  rateBp: number;
  /** ETF·ETN이면 false */
  taxable: boolean;
  retry: () => void;
}

/** 국내 주식 매도의 증권거래세율. 세율표와 ETF 판별은 서버에만 둔다(plans/237) */
export function useSellTaxRate(
  stock: { market: string; name: string } | null,
  tradeDate: string,
  enabled: boolean,
): SellTaxRate {
  const active = enabled && !!stock && !!tradeDate;
  const market = stock?.market ?? "";
  const name = stock?.name ?? "";
  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: QUERY_KEYS.sellTaxRate(market, name, tradeDate),
    queryFn: () => fetchSellTaxRate({ market, name, trade_date: tradeDate }),
    enabled: active,
    staleTime: STALE_TIME.LONG,
  });
  const base = { rateBp: 0, taxable: false, retry: () => void refetch() };

  if (!active) return { ...base, status: "off" };
  if (!data) return { ...base, status: isError && !isFetching ? "error" : "loading" };
  // 세율을 모르는 옛 거래라도 거래세가 없는 종목이면 계산할 수 있다
  if (data.rate_bp == null) return { ...base, status: data.taxable ? "unsupported" : "ready" };
  return { ...base, status: "ready", rateBp: data.rate_bp, taxable: data.taxable };
}
