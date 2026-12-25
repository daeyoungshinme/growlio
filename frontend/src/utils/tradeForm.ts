import type { PeriodTrade, TradeRecord } from "@/api/trades";
import { isDomesticMarket, isOverseasMarket } from "@/constants/markets";
import { MAX_TRADE_FEE_PCT, type TradeFeeRegion } from "@/utils/tradeFee";

/** 매매 기록 창(`TradeFormModal`)의 순수 규칙 — 창과 테스트가 함께 쓴다 */

/** 목록의 기록 거래 → 수정 대상. 추정(기록 id 없음)은 null */
export function toTradeRecord(t: PeriodTrade | null | undefined): TradeRecord | null {
  if (!t?.trade_id) return null;
  return {
    id: t.trade_id,
    account_id: t.account_id,
    side: t.side,
    ticker: t.ticker,
    market: t.market,
    name: t.name,
    qty: t.qty,
    price_krw: t.price_krw,
    price_usd: t.price_usd,
    fee: t.fee,
    trade_date: t.trade_date,
    notes: t.notes,
    created_at: "",
  };
}

/**
 * 기록을 고칠 때 단가 칸의 처음 값. 해외는 달러로 연다 — 저장된 달러 단가가 있으면 그대로,
 * 없는 옛 기록은 `legacyKrw`(저장된 원화 단가)를 돌려주고 창이 거래일 환율로 나눠 보인다.
 * 옛 기록의 단가를 건드리지 않으면 원화 단가를 그대로 저장한다 — 다시 곱하면 환율 차이만큼 바뀐다.
 */
export function recordEditPrice(r: TradeRecord): { price: string; legacyKrw: number | null } {
  if (!isOverseasTradeMarket(r.market)) return { price: String(r.price_krw), legacyKrw: null };
  if (r.price_usd != null) return { price: String(r.price_usd), legacyKrw: null };
  return { price: "", legacyKrw: r.price_krw };
}

/** 원화 단가 → 달러 단가(소수 넷째 자리). 환율이 없으면 null */
export function krwToUsdPrice(krw: number, rate: number | null | undefined): number | null {
  if (!rate || rate <= 0) return null;
  return Math.round((krw / rate) * 10_000) / 10_000;
}

/** 시장 이름이 출처마다 달라(코스닥 보유분은 "KOSPI", 토스·메리츠 해외는 "US") 국내/해외만 맞춘다 */
export function isSameTradeStock(
  a: { ticker: string; market: string },
  b: { ticker: string; market: string },
): boolean {
  return a.ticker === b.ticker && isDomesticMarket(a.market) === isDomesticMarket(b.market);
}

/** 토스·메리츠 해외 보유분의 시장은 "US"라 `isOverseasMarket`만으로는 원화로 판정된다 */
export function isOverseasTradeMarket(market: string): boolean {
  return isOverseasMarket(market) || market.toUpperCase() === "US";
}

/** 직접 적은 수수료의 처음 값. null이면 요율로 자동 계산 — 기록은 저장된 값을 두고, 추정 매수는 역산 단가에
 * 수수료가 이미 들어 있을 수 있어 비워 둔다 */
export function initialFeeDraft(t: PeriodTrade | null | undefined): string | null {
  if (!t) return null;
  if (t.trade_id) return t.fee != null ? String(t.fee) : "";
  return t.side === "BUY" ? "" : null;
}

/** 창을 열 때 채울 단가 — 추정은 달러 단가가 있으면 달러, 단가를 모르는 추정은 직접 적게 비운다 */
export function initialTradePrice(t: PeriodTrade | null | undefined): string {
  if (!t || t.price_estimated) return "";
  return String(t.price_usd ?? t.price_krw);
}

/** 자동 수수료 = 수수료 + 거래세. 거래세를 모르면(`taxKnown` false) 채우지 않는다 — 수수료만 넣으면 다 계산된
 * 값처럼 보인다. 둘 다 없으면 null(요율도 없을 때 "0원"으로 채우지 않는다) */
export function autoTradeFee(
  commission: number | null,
  sellTax: number | null,
  taxKnown: boolean,
): number | null {
  if (!taxKnown || (commission === null && sellTax === null)) return null;
  return (commission ?? 0) + (sellTax ?? 0);
}

/** 기록 저장에 성공하면 함께 기억할 요율 — 저장 중 계좌를 바꿔도 섞이지 않게 요청에 실어 둔다 */
export interface FeeRateChange {
  accountId: string;
  region: TradeFeeRegion;
  pct: number | null;
}

/** 입력한 요율 문자열 → 숫자(빈 칸은 null). 범위를 벗어나면 오류 문구 */
export function parseFeePct(
  feePct: string,
): { ok: true; pct: number | null } | { ok: false; error: string } {
  const pct = feePct === "" ? null : Number(feePct);
  if (pct !== null && !(pct >= 0 && pct <= MAX_TRADE_FEE_PCT))
    return { ok: false, error: `수수료율은 0~${MAX_TRADE_FEE_PCT}% 사이로 입력해주세요` };
  return { ok: true, pct };
}

/** 요율을 직접 고쳤고 저장된 값과 다를 때만 계좌 요율을 바꾼다 */
export function feeRateChange(input: {
  accountId: string;
  region: TradeFeeRegion | null;
  /** 고친 요율 칸(null이면 안 고침) */
  feePctDraft: string | null;
  pct: number | null;
  savedPct: number | null;
}): FeeRateChange | null {
  const { accountId, region, feePctDraft, pct, savedPct } = input;
  if (!region || feePctDraft === null || pct === savedPct) return null;
  return { accountId, region, pct };
}
