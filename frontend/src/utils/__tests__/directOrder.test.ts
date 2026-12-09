import { describe, it, expect } from "vitest";
import {
  defaultOrderType,
  isOrderableMarket,
  maxBuyQty,
  orderBlockReason,
  parseLimitPrice,
} from "@/components/assets/order/directOrder";
import { isTaxDeferredTaxType, usesMockTrading } from "@/utils/accounts";

const STOCK = { ticker: "005930", name: "삼성전자", market: "KOSPI" };
const base = {
  side: "BUY" as const,
  stock: STOCK,
  qty: 1,
  heldQty: 0,
  orderType: "MARKET" as const,
  limitPrice: null,
  taxType: "GENERAL",
};

describe("directOrder 규칙 (plans/208)", () => {
  it("국내·미국 시장만 주문할 수 있다", () => {
    expect(isOrderableMarket("KOSPI")).toBe(true);
    expect(isOrderableMarket("NASDAQ")).toBe(true);
    expect(isOrderableMarket("MEX")).toBe(false);
    expect(isOrderableMarket("TOKYO")).toBe(false);
    // 실행기가 국내(KRX) 주문으로 보내는 시장 — 서버 ORDER_ROUTABLE_MARKETS와 같게(plans/209·210)
    expect(isOrderableMarket("TSE")).toBe(false);
    expect(isOrderableMarket("HKEX")).toBe(false);
    expect(isOrderableMarket("NASDAQ_US")).toBe(false);
    expect(isOrderableMarket("US")).toBe(false);
    expect(isOrderableMarket("amex")).toBe(true);
  });

  it("주문할 수 없는 시장 종목은 차단 사유를 낸다", () => {
    const tse = { ticker: "7203", name: "Toyota", market: "TSE" };
    expect(orderBlockReason({ ...base, stock: tse })).toMatch("국내·미국");
  });

  it("해외는 지정가, 국내는 시장가가 기본", () => {
    expect(defaultOrderType("NYSE")).toBe("LIMIT");
    expect(defaultOrderType("KOSDAQ")).toBe("MARKET");
  });

  it("지정가는 국내 원 정수·해외 센트로 맞추고 잘못된 값은 null", () => {
    expect(parseLimitPrice("70100.6", "KOSPI")).toBe(70101);
    expect(parseLimitPrice("200.456", "NASDAQ")).toBe(200.46);
    expect(parseLimitPrice("0", "KOSPI")).toBeNull();
    expect(parseLimitPrice("", "KOSPI")).toBeNull();
    expect(parseLimitPrice("abc", "KOSPI")).toBeNull();
  });

  it("주문 전 차단 사유", () => {
    expect(orderBlockReason(base)).toBeNull();
    expect(orderBlockReason({ ...base, stock: null })).toMatch("종목");
    expect(orderBlockReason({ ...base, qty: 0 })).toMatch("1주 이상");
    expect(orderBlockReason({ ...base, qty: 1.5 })).toMatch("정수");
    expect(orderBlockReason({ ...base, side: "SELL" })).toMatch("보유하지 않은");
    expect(orderBlockReason({ ...base, side: "SELL", heldQty: 2, qty: 3 })).toMatch("보유 수량");
    expect(orderBlockReason({ ...base, side: "SELL", heldQty: 3, qty: 3 })).toBeNull();
    expect(orderBlockReason({ ...base, orderType: "LIMIT" })).toMatch("지정가");
  });

  it("절세 계좌는 해외 매수만 막고 국내 매수·해외 매도는 허용", () => {
    const aapl = { ticker: "AAPL", name: "Apple", market: "NASDAQ" };
    expect(orderBlockReason({ ...base, stock: aapl, taxType: "IRP" })).toMatch("ISA·연금");
    expect(orderBlockReason({ ...base, taxType: "ISA" })).toBeNull();
    expect(
      orderBlockReason({ ...base, stock: aapl, side: "SELL", heldQty: 1, taxType: "ISA" }),
    ).toBeNull();
  });

  it("실계좌 해외 시장가는 현재가가 있어야 낸다 — 서버가 현재가 ±2% 지정가로 바꾼다(plans/212)", () => {
    const aapl = { ticker: "AAPL", name: "Apple", market: "NASDAQ" };
    const real = { ...base, stock: aapl, isMock: false };
    expect(orderBlockReason({ ...real, referencePrice: null })).toMatch("현재가를 몰라");
    expect(orderBlockReason({ ...real, referencePrice: 200 })).toBeNull();
    expect(orderBlockReason({ ...real, isMock: true, referencePrice: null })).toBeNull();
    expect(
      orderBlockReason({ ...real, orderType: "LIMIT", limitPrice: 200, referencePrice: null }),
    ).toBeNull();
    // 국내 시장가는 가격 없이도 증권사 시장가로 나간다
    expect(orderBlockReason({ ...base, isMock: false, referencePrice: null })).toBeNull();
  });
});

describe("계좌 판정 유틸", () => {
  it("usesMockTrading — 모의투자가 있는 증권사만", () => {
    expect(usesMockTrading({ is_mock_mode: true, asset_type: "STOCK_KIS" })).toBe(true);
    expect(usesMockTrading({ is_mock_mode: true, asset_type: "STOCK_KIWOOM" })).toBe(true);
    expect(usesMockTrading({ is_mock_mode: true, asset_type: "STOCK_MERITZ" })).toBe(false);
    expect(usesMockTrading({ is_mock_mode: false, asset_type: "STOCK_KIS" })).toBe(false);
  });

  it("isTaxDeferredTaxType", () => {
    expect(isTaxDeferredTaxType("ISA")).toBe(true);
    expect(isTaxDeferredTaxType("PENSION_SAVINGS")).toBe(true);
    expect(isTaxDeferredTaxType("IRP")).toBe(true);
    expect(isTaxDeferredTaxType("GENERAL")).toBe(false);
    expect(isTaxDeferredTaxType(undefined)).toBe(false);
  });
});

describe("maxBuyQty (plans/212 D1)", () => {
  it("지정가는 그 가격 그대로 나눈다", () => {
    expect(maxBuyQty(1_000_000, 70_000, "LIMIT")).toBe(14);
    expect(maxBuyQty(700_000, 70_000, "LIMIT")).toBe(10);
  });

  it("시장가는 2% 여유를 두고 나눈다", () => {
    expect(maxBuyQty(700_000, 70_000, "MARKET")).toBe(9);
  });

  it("금액·가격을 모르거나 0 이하면 null", () => {
    expect(maxBuyQty(null, 100, "LIMIT")).toBeNull();
    expect(maxBuyQty(1000, null, "LIMIT")).toBeNull();
    expect(maxBuyQty(0, 100, "LIMIT")).toBeNull();
  });

  it("한 주도 못 사면 0", () => {
    expect(maxBuyQty(50, 100, "LIMIT")).toBe(0);
  });
});
