import type { AssetAccount } from "@/api/assets";
import { isDomesticMarket } from "@/constants/markets";

/** 서버 `TradeFeeRateUpdate`와 같은 범위(%) */
export const MAX_TRADE_FEE_PCT = 5;

export type TradeFeeRegion = "DOMESTIC" | "OVERSEAS";

export const tradeFeeRegion = (market: string): TradeFeeRegion =>
  isDomesticMarket(market) ? "DOMESTIC" : "OVERSEAS";

/** 계좌에 저장된 수수료율(%) — 없으면 null */
export function savedTradeFeePct(
  account: AssetAccount | undefined,
  region: TradeFeeRegion,
): number | null {
  const pct =
    region === "DOMESTIC" ? account?.trade_fee_pct_domestic : account?.trade_fee_pct_overseas;
  return pct ?? null;
}

/** 수수료(원) = 수량 × 원화 단가 × 요율(%). 백엔드 `period_purchase_service.calc_trade_fee`와 같은 식·반올림 */
export function calcTradeFee(qty: number, priceKrw: number, pct: number | null): number | null {
  if (pct == null || !(pct >= 0) || !(qty > 0) || !(priceKrw > 0)) return null;
  return Math.floor((qty * priceKrw * pct) / 100 + 0.5);
}

/** 증권거래세(원, 원 미만 버림). 백엔드 `securities_transaction_tax.calc_sell_tax`와 같은 식 */
export function calcSellTax(qty: number, priceKrw: number, rateBp: number): number | null {
  if (!(qty > 0) || !(priceKrw > 0)) return null;
  return Math.floor((qty * priceKrw * rateBp) / 10_000);
}

/** 실제로 빠진 금액에서 거래세를 뺀 나머지의 요율(%, 소수 6자리). 나올 수 없는 요율이면 null */
export function feePctFromTotal(total: number, tax: number, amount: number): number | null {
  if (!(amount > 0) || !(total >= tax)) return null;
  const pct = Math.round(((total - tax) / amount) * 100 * 1e6) / 1e6;
  return pct <= MAX_TRADE_FEE_PCT ? pct : null;
}
