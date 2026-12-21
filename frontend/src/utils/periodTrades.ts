import type { EstimateConfirmItem, PeriodPurchaseItem, PeriodTrade } from "@/api/trades";
import { isDomesticMarket } from "@/constants/markets";

/** 목록 렌더 키 — 추정은 id가 없다 */
export function tradeKey(t: PeriodTrade): string {
  return t.trade_id ?? `${t.account_id}-${t.ticker}-${t.market}-${t.side}-${t.trade_date}`;
}

/** 추정값 그대로 확정하는 요청 */
export function toConfirmItem(t: PeriodTrade): EstimateConfirmItem {
  return {
    account_id: t.account_id,
    ticker: t.ticker,
    market: t.market,
    side: t.side,
    estimated_on: t.estimated_on ?? t.trade_date,
  };
}

/** 한 번에 확정할 수 있는 추정 — 단가를 모르는 건 하나씩 고쳐 확정해야 한다 */
export function confirmableTrades(trades: PeriodTrade[]): PeriodTrade[] {
  return trades.filter((t) => !t.trade_id && !t.price_estimated);
}

/** 종목 카드에 딸린 매수 — 기록의 시장은 검색에서 와 보유 종목의 시장(코스닥도 "KOSPI", 토스 해외 "US")과 달라
 * 국내/해외만 맞춘다(백엔드 `position_key_aligner`와 같은 규칙) */
export function buysOfItem(trades: PeriodTrade[], item: PeriodPurchaseItem): PeriodTrade[] {
  return trades.filter(
    (t) =>
      t.side === "BUY" &&
      t.account_id === item.account_id &&
      t.ticker === item.ticker &&
      isDomesticMarket(t.market) === isDomesticMarket(item.market),
  );
}
