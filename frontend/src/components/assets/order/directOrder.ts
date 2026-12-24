import type { ExecutionResult } from "@/api/rebalancing";
import { isDomesticMarket, isOverseasMarket } from "@/constants/markets";
import { isTaxDeferredTaxType } from "@/utils/accounts";
import { fmtKrw, fmtKrwPrice, fmtNativePrice, fmtUsdPrice } from "@/utils/format";

/** 계좌별 직접 주문(plans/208) 화면의 순수 규칙 — 모달과 테스트가 함께 쓴다 */

export type OrderSide = "BUY" | "SELL";
export type OrderType = "MARKET" | "LIMIT";

export interface OrderStock {
  ticker: string;
  name: string;
  market: string;
}

/** 이 계좌의 보유 종목 — 매도 수량 상한·"전량" 버튼에 쓴다 */
export interface OrderHolding extends OrderStock {
  qty: number;
  /** 원화 평단가 */
  avgPrice?: number;
  /** 해외 종목의 달러 평단가 */
  avgPriceUsd?: number | null;
}

export const orderHoldingKey = (s: OrderStock) => `${s.ticker}-${s.market}`;

/** 평단가 표시 — 해외는 현재가·지정가와 비교되게 달러로, 달러 값이 없으면 원화로. 모르면 null */
export function avgPriceLabel(holding: OrderHolding | undefined): string | null {
  if (!holding) return null;
  if (isOverseasMarket(holding.market) && holding.avgPriceUsd)
    return fmtUsdPrice(holding.avgPriceUsd);
  return holding.avgPrice ? fmtKrwPrice(holding.avgPrice) : null;
}

/** 실행기가 해외 주문으로 보내는 미국 거래소 코드 — 백엔드 `kis/constants.OVERSEAS_MARKETS`와 같게.
 * `_US` 변형·도쿄·홍콩 등은 실행기가 국내(KRX) 주문으로 보내므로 넣지 않는다(서버 `constants.ORDER_ROUTABLE_MARKETS`와 같게 — 실행기도 SKIPPED) */
const ORDER_US_MARKETS = new Set(["NYSE", "NASDAQ", "AMEX"]);

/** 주문할 수 있는 시장 — 국내·미국 3개 거래소만(검색 결과·보유 종목엔 멕시코·도쿄 등이 섞인다) */
export function isOrderableMarket(market: string): boolean {
  return isDomesticMarket(market) || ORDER_US_MARKETS.has(market.toUpperCase());
}

/** 실계좌 해외 시장가는 서버가 현재가 ± 이 비율의 지정가로 바꿔 보낸다 — 백엔드 `_order_executor_common`과 같게 */
export const OVERSEAS_MARKET_LIMIT_BUFFER_PCT = 2;

/** 시장가 매수 "최대"는 이 비율만큼 여유를 둔다 — 체결가가 현재가보다 높을 수 있고(실계좌 해외는 +2% 지정가) 수수료도 있다 */
export const MARKET_BUY_MAX_BUFFER_PCT = 2;

/** 주문가능 금액(시장 통화)으로 살 수 있는 최대 정수 수량. 금액·가격을 모르면 null */
export function maxBuyQty(
  available: number | null | undefined,
  unitPrice: number | null,
  orderType: OrderType,
): number | null {
  if (available == null || unitPrice == null || unitPrice <= 0 || available <= 0) return null;
  const perShare =
    orderType === "MARKET" ? unitPrice * (1 + MARKET_BUY_MAX_BUFFER_PCT / 100) : unitPrice;
  return Math.max(0, Math.floor(available / perShare + 1e-9));
}

/** 해외는 지정가가 기본 — KIS 해외 시장가는 실계좌에서 불안정하다(`kis/order.py`) */
export function defaultOrderType(market: string): OrderType {
  return isOverseasMarket(market) ? "LIMIT" : "MARKET";
}

/** 지정가 입력값 → 주문 가격. 국내는 원 정수, 해외는 달러 센트 단위. 0 이하·숫자 아님은 null */
export function parseLimitPrice(raw: string, market: string): number | null {
  const n = Number(raw);
  if (!raw.trim() || !Number.isFinite(n) || n <= 0) return null;
  return isOverseasMarket(market) ? Math.round(n * 100) / 100 : Math.round(n);
}

/** KRX 가격제한폭(전일 종가 ±30%) */
const KRX_PRICE_LIMIT = 0.3;
/** 지정가가 현재가와 이 비율 넘게 다르면 경고한다(자릿수 실수 — 2026-12 321,000원/32,100원 사례, plans/247) */
export const LIMIT_PRICE_WARN_PCT = 10;

/** 지정가가 현재가에서 몇 % 떨어졌는지(부호 포함). 둘 중 하나라도 모르면 null */
export function limitPriceDeviationPct(
  limitPrice: number | null,
  referencePrice: number | null | undefined,
): number | null {
  if (limitPrice == null || referencePrice == null || referencePrice <= 0) return null;
  return (limitPrice / referencePrice - 1) * 100;
}

/** 국내 지정가가 어떤 전일 종가로도 가격제한폭 밖인지 — 현재가는 전일 종가의 0.7~1.3배 안이라
 * 지정가가 현재가의 1.3/0.7배를 넘거나 0.7/1.3배 미만이면 증권사가 반드시 거부한다(상장 첫날 등 예외는 드물다) */
export function outsideKrxPriceLimit(
  limitPrice: number | null,
  referencePrice: number | null | undefined,
): boolean {
  if (limitPrice == null || referencePrice == null || referencePrice <= 0) return false;
  const ratio = limitPrice / referencePrice;
  return (
    ratio > (1 + KRX_PRICE_LIMIT) / (1 - KRX_PRICE_LIMIT) ||
    ratio < (1 - KRX_PRICE_LIMIT) / (1 + KRX_PRICE_LIMIT)
  );
}

/** 지정가 경고 문구 — 현재가와 `LIMIT_PRICE_WARN_PCT` 넘게 다를 때만 */
export function limitPriceWarning(
  limitPrice: number | null,
  referencePrice: number | null | undefined,
): string | null {
  const pct = limitPriceDeviationPct(limitPrice, referencePrice);
  if (pct == null || Math.abs(pct) <= LIMIT_PRICE_WARN_PCT) return null;
  const amount =
    Math.abs(pct) >= 100 ? `${(1 + pct / 100).toFixed(1)}배` : `${Math.abs(pct).toFixed(0)}%`;
  return `지정가가 현재가보다 ${amount} ${pct > 0 ? "높습니다" : "낮습니다"}. 금액을 다시 확인해주세요.`;
}

/** 주문 전 막을 사유 — 없으면 null. 서버도 같은 경우 SKIPPED·거부하지만 화면에서 먼저 알린다 */
export function orderBlockReason(input: {
  side: OrderSide;
  stock: OrderStock | null;
  qty: number;
  heldQty: number;
  orderType: OrderType;
  limitPrice: number | null;
  taxType: string | null | undefined;
  /** 시장 통화 현재가 — 실계좌 해외 시장가는 이 값으로 지정가를 만든다(없으면 서버가 SKIPPED). 국내 지정가 가격제한폭 검사에도 쓴다 */
  referencePrice?: number | null;
  /** 모의 여부 — 명시적으로 false일 때만 실계좌 규칙을 적용한다 */
  isMock?: boolean;
}): string | null {
  const { side, stock, qty, heldQty, orderType, limitPrice, taxType, referencePrice, isMock } =
    input;
  if (!stock) return "종목을 선택해주세요.";
  if (!isOrderableMarket(stock.market))
    return "국내·미국(NYSE·NASDAQ·AMEX) 상장 종목만 앱에서 주문할 수 있습니다.";
  if (!Number.isInteger(qty) || qty < 1) return "수량은 1주 이상 정수로 입력해주세요.";
  if (side === "SELL" && heldQty <= 0) return "이 계좌에 보유하지 않은 종목은 매도할 수 없습니다.";
  if (side === "SELL" && qty > heldQty)
    return `보유 수량(${heldQty.toLocaleString("ko-KR")}주)보다 많이 매도할 수 없습니다.`;
  if (side === "BUY" && isOverseasMarket(stock.market) && isTaxDeferredTaxType(taxType))
    return "ISA·연금 계좌는 해외 상장 종목을 살 수 없습니다.";
  if (orderType === "LIMIT" && limitPrice === null) return "지정가를 입력해주세요.";
  if (
    orderType === "LIMIT" &&
    !isOverseasMarket(stock.market) &&
    outsideKrxPriceLimit(limitPrice, referencePrice)
  )
    return `지정가 ${fmtKrwPrice(limitPrice ?? 0)}이 현재가 ${fmtKrwPrice(referencePrice ?? 0)} 기준 가격제한폭(±30%)을 벗어나 증권사가 거부합니다. 자릿수를 확인해주세요.`;
  if (
    orderType === "MARKET" &&
    isMock === false &&
    isOverseasMarket(stock.market) &&
    (referencePrice == null || referencePrice <= 0)
  )
    return "현재가를 몰라 해외 시장가로 주문할 수 없습니다. 지정가로 주문해주세요.";
  return null;
}

/** 키움 원화주문 계좌가 원화 여력을 달러로 칠 때 남기는 여유 — 서버 `usd_buying_power`와 같게 */
export const KRW_ORDER_FX_BUFFER = 1.03;

/** 주문가능 금액(시장 통화) — 국내는 원화 주문가능(없으면 예수금), 해외는 달러 예수금.
 * 키움 원화주문 계좌는 원화로 해외를 사므로 원화 여력을 환율(+3% 여유)로 나눠 더한다. 잔고를 모르면 null */
export function availableNativeAmount(input: {
  balance: {
    orderable_krw: number | null;
    deposit_krw: number;
    deposit_usd?: number | null;
  } | null;
  overseas: boolean;
  krwOverseasOrder: boolean | null | undefined;
  usdRate: number | null | undefined;
}): number | null {
  const { balance, overseas, krwOverseasOrder, usdRate } = input;
  if (!balance) return null;
  const krwOrderable = balance.orderable_krw ?? balance.deposit_krw;
  if (!overseas) return krwOrderable;
  if (krwOverseasOrder && usdRate && krwOrderable != null)
    return (balance.deposit_usd ?? 0) + krwOrderable / (usdRate * KRW_ORDER_FX_BUFFER);
  return balance.deposit_usd ?? null;
}

/** 이번 응답에서 접수된 매도 수량 — 동기화 전까지 보유 수량에서 뺀다(같은 수량을 다시 내면 서버가 SKIPPED) */
export function acceptedSellQty(results: ExecutionResult[], key: string): number {
  return results
    .flatMap((r) => r.orders)
    .filter((o) => o.side === "SELL" && o.status === "SUCCESS" && orderHoldingKey(o) === key)
    .reduce((sum, o) => sum + o.quantity, 0);
}

/** 실주문 확인 창 문구 — 계좌·종목·수량·가격 방식·예상 금액·경고·실계좌 안내 */
export function orderConfirmMessage(input: {
  accountName: string;
  isMock: boolean;
  stock: OrderStock;
  side: OrderSide;
  qty: number;
  orderType: OrderType;
  limitPrice: number | null;
  /** 실계좌 해외 시장가 — 서버가 현재가 ±2% 지정가로 바꿔 보낸다 */
  convertedMarket: boolean;
  estimateKrw: number | null;
  /** 해외 주문의 달러 단가(예상 금액 옆 달러 표기용) */
  overseasUnitPrice: number | null;
  priceWarning: string | null;
}): string {
  const { accountName, isMock, stock, side, qty, orderType, limitPrice, convertedMarket } = input;
  const sideLabel = side === "BUY" ? "매수" : "매도";
  const priceText =
    orderType === "LIMIT" && limitPrice != null
      ? `지정가 ${fmtNativePrice(limitPrice, stock.market)}`
      : convertedMarket
        ? `시장가(현재가 ${side === "BUY" ? "+" : "−"}${OVERSEAS_MARKET_LIMIT_BUFFER_PCT}% 지정가)`
        : "시장가";
  const estimateText =
    input.estimateKrw != null
      ? ` 예상 금액은 약 ${fmtKrw(input.estimateKrw)}${
          input.overseasUnitPrice != null ? `(${fmtUsdPrice(input.overseasUnitPrice * qty)})` : ""
        }입니다.`
      : "";
  return `${accountName}${isMock ? "(모의)" : ""}에서 ${stock.name} ${qty.toLocaleString("ko-KR")}주를 ${priceText}로 ${sideLabel}합니다.${estimateText}${
    input.priceWarning ? ` ${input.priceWarning}` : ""
  }${isMock ? "" : " 실제 계좌 주문이며 체결되면 되돌릴 수 없습니다."}`;
}
