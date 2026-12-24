import { describe, it, expect } from "vitest";
import {
  acceptedSellQty,
  availableNativeAmount,
  defaultOrderType,
  isOrderableMarket,
  limitPriceDeviationPct,
  limitPriceWarning,
  maxBuyQty,
  orderBlockReason,
  orderConfirmMessage,
  outsideKrxPriceLimit,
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

describe("지정가 확인 (plans/247)", () => {
  const base = {
    side: "SELL" as const,
    stock: { ticker: "003490", name: "대한항공", market: "KOSPI" },
    qty: 70,
    heldQty: 70,
    orderType: "LIMIT" as const,
    taxType: null,
  };

  it("국내 지정가가 어떤 전일 종가로도 가격제한폭 밖이면 막는다 — 0을 하나 더 친 321,000원", () => {
    expect(orderBlockReason({ ...base, limitPrice: 321000, referencePrice: 32100 })).toBe(
      "지정가 321,000원이 현재가 32,100원 기준 가격제한폭(±30%)을 벗어나 증권사가 거부합니다. 자릿수를 확인해주세요.",
    );
    // 0을 하나 빠뜨린 매도
    expect(orderBlockReason({ ...base, limitPrice: 3210, referencePrice: 32100 })).toMatch(
      "가격제한폭",
    );
    // 현재가가 하한가 근처면 +40%도 상한 안일 수 있다 — 막지 않고 경고만
    expect(orderBlockReason({ ...base, limitPrice: 45000, referencePrice: 32100 })).toBeNull();
    expect(orderBlockReason({ ...base, limitPrice: 32100, referencePrice: 32100 })).toBeNull();
  });

  it("경계: 1.3/0.7배까지는 허용, 넘으면 막는다", () => {
    expect(outsideKrxPriceLimit(18571, 10000)).toBe(false);
    expect(outsideKrxPriceLimit(18572, 10000)).toBe(true);
    expect(outsideKrxPriceLimit(5385, 10000)).toBe(false);
    expect(outsideKrxPriceLimit(5384, 10000)).toBe(true);
  });

  it("현재가를 모르면 막지 않고, 해외는 가격제한폭이 없어 막지 않는다", () => {
    expect(orderBlockReason({ ...base, limitPrice: 321000, referencePrice: null })).toBeNull();
    expect(
      orderBlockReason({
        ...base,
        stock: { ticker: "VOO", name: "VOO", market: "NYSE" },
        limitPrice: 6000,
        referencePrice: 600,
      }),
    ).toBeNull();
  });

  it("현재가와 10% 넘게 다르면 경고 문구", () => {
    expect(limitPriceWarning(321000, 32100)).toBe(
      "지정가가 현재가보다 10.0배 높습니다. 금액을 다시 확인해주세요.",
    );
    expect(limitPriceWarning(28000, 32100)).toBe(
      "지정가가 현재가보다 13% 낮습니다. 금액을 다시 확인해주세요.",
    );
    expect(limitPriceWarning(35000, 32100)).toBeNull();
    expect(limitPriceWarning(35000, null)).toBeNull();
    expect(limitPriceDeviationPct(null, 100)).toBeNull();
  });
});

describe("주문가능 금액·접수 매도·확인 문구 (plans/261 C1)", () => {
  const balance = { orderable_krw: 1_030_000, deposit_krw: 2_000_000, deposit_usd: 100 };

  it("국내는 원화 주문가능, 없으면 예수금", () => {
    const args = { overseas: false, krwOverseasOrder: false, usdRate: 1400 };
    expect(availableNativeAmount({ ...args, balance })).toBe(1_030_000);
    expect(availableNativeAmount({ ...args, balance: { ...balance, orderable_krw: null } })).toBe(
      2_000_000,
    );
    expect(availableNativeAmount({ ...args, balance: null })).toBeNull();
  });

  it("해외는 달러 예수금, 원화주문 계좌만 원화 여력을 환율×1.03으로 나눠 더한다", () => {
    expect(
      availableNativeAmount({ balance, overseas: true, krwOverseasOrder: false, usdRate: 1000 }),
    ).toBe(100);
    expect(
      availableNativeAmount({ balance, overseas: true, krwOverseasOrder: true, usdRate: 1000 }),
    ).toBeCloseTo(100 + 1_030_000 / 1030);
    expect(
      availableNativeAmount({
        balance: { ...balance, deposit_usd: null },
        overseas: true,
        krwOverseasOrder: false,
        usdRate: 1000,
      }),
    ).toBeNull();
  });

  it("접수된(SUCCESS) 같은 종목 매도 수량만 더한다", () => {
    const order = (side: string, status: string, ticker: string, quantity: number) => ({
      ticker,
      name: ticker,
      market: "KOSPI",
      side,
      status,
      quantity,
    });
    const results = [
      {
        orders: [
          order("SELL", "SUCCESS", "005930", 3),
          order("SELL", "FAILED", "005930", 5),
          order("BUY", "SUCCESS", "005930", 7),
          order("SELL", "SUCCESS", "000660", 2),
        ],
      },
      { orders: [order("SELL", "SUCCESS", "005930", 1)] },
    ] as unknown as Parameters<typeof acceptedSellQty>[0];
    expect(acceptedSellQty(results, "005930-KOSPI")).toBe(4);
  });

  it("확인 문구 — 실계좌 해외 시장가는 지정가 전환을, 모의는 (모의)를 붙인다", () => {
    const base = {
      accountName: "키움",
      stock: { ticker: "VOO", name: "VOO", market: "NYSE" },
      side: "BUY" as const,
      qty: 2,
      orderType: "MARKET" as const,
      limitPrice: null,
      estimateKrw: 1_400_000,
      overseasUnitPrice: 500,
      priceWarning: null,
    };
    const real = orderConfirmMessage({ ...base, isMock: false, convertedMarket: true });
    expect(real).toContain("시장가(현재가 +2% 지정가)로 매수합니다");
    expect(real).toContain("$1,000");
    expect(real).toContain("되돌릴 수 없습니다");
    const mock = orderConfirmMessage({ ...base, isMock: true, convertedMarket: false });
    expect(mock.startsWith("키움(모의)에서 VOO 2주를 시장가로 매수합니다.")).toBe(true);
    expect(mock).not.toContain("되돌릴 수 없습니다");
  });
});
