import { isDomesticMarket, isOverseasMarket } from "@/constants/markets";
import { isTaxDeferredTaxType } from "@/utils/accounts";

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
}

export const orderHoldingKey = (s: OrderStock) => `${s.ticker}-${s.market}`;

/** 실행기가 해외 주문으로 보내는 미국 거래소 코드 — 백엔드 `kis/constants.OVERSEAS_MARKETS`와 같게.
 * `_US` 변형·도쿄·홍콩 등은 실행기가 국내(KRX) 주문으로 보내므로 넣지 않는다(서버 `constants.ORDER_ROUTABLE_MARKETS`와 같게 — 실행기도 SKIPPED) */
const ORDER_US_MARKETS = new Set(["NYSE", "NASDAQ", "AMEX"]);

/** 주문할 수 있는 시장 — 국내·미국 3개 거래소만(검색 결과·보유 종목엔 멕시코·도쿄 등이 섞인다) */
export function isOrderableMarket(market: string): boolean {
  return isDomesticMarket(market) || ORDER_US_MARKETS.has(market.toUpperCase());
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

/** 주문 전 막을 사유 — 없으면 null. 서버도 같은 경우 SKIPPED·거부하지만 화면에서 먼저 알린다 */
export function orderBlockReason(input: {
  side: OrderSide;
  stock: OrderStock | null;
  qty: number;
  heldQty: number;
  orderType: OrderType;
  limitPrice: number | null;
  taxType: string | null | undefined;
}): string | null {
  const { side, stock, qty, heldQty, orderType, limitPrice, taxType } = input;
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
  return null;
}
