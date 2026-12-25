import { describe, it, expect } from "vitest";
import type { PeriodTrade, TradeRecord } from "@/api/trades";
import {
  autoTradeFee,
  feeRateChange,
  initialFeeDraft,
  initialTradePrice,
  isOverseasTradeMarket,
  isSameTradeStock,
  parseFeePct,
  toTradeRecord,
  krwToUsdPrice,
  recordEditPrice,
} from "@/utils/tradeForm";
import { MAX_TRADE_FEE_PCT } from "@/utils/tradeFee";

function trade(over: Partial<PeriodTrade> = {}): PeriodTrade {
  return {
    trade_id: null,
    account_id: "a1",
    side: "BUY",
    ticker: "VOO",
    market: "NYSE",
    name: "VOO",
    qty: 2,
    price_krw: 700_000,
    price_usd: 500,
    price_estimated: false,
    fee: null,
    trade_date: "2026-12-01",
    notes: null,
    ...over,
  } as PeriodTrade;
}

describe("tradeForm (plans/261 C2)", () => {
  it("기록 거래만 수정 대상으로 바꾼다", () => {
    expect(toTradeRecord(trade())).toBeNull();
    expect(toTradeRecord(null)).toBeNull();
    expect(toTradeRecord(trade({ trade_id: "t1", fee: 300 }))).toMatchObject({
      id: "t1",
      account_id: "a1",
      price_krw: 700_000,
      fee: 300,
      created_at: "",
    });
  });

  it("같은 종목은 국내/해외만 맞춘다(코스닥 보유분 KOSPI, 토스 해외 US)", () => {
    expect(
      isSameTradeStock(
        { ticker: "247540", market: "KOSPI" },
        { ticker: "247540", market: "KOSDAQ" },
      ),
    ).toBe(true);
    expect(
      isSameTradeStock({ ticker: "VOO", market: "US" }, { ticker: "VOO", market: "NYSE" }),
    ).toBe(true);
    expect(
      isSameTradeStock({ ticker: "VOO", market: "KOSPI" }, { ticker: "VOO", market: "NYSE" }),
    ).toBe(false);
  });

  it("토스·메리츠 해외 US도 해외로 본다", () => {
    expect(isOverseasTradeMarket("US")).toBe(true);
    expect(isOverseasTradeMarket("NASDAQ")).toBe(true);
    expect(isOverseasTradeMarket("KOSPI")).toBe(false);
  });

  it("처음 수수료 — 기록은 저장값, 추정 매수는 비움, 추정 매도는 자동", () => {
    expect(initialFeeDraft(null)).toBeNull();
    expect(initialFeeDraft(trade({ trade_id: "t1", fee: 120 }))).toBe("120");
    expect(initialFeeDraft(trade({ trade_id: "t1", fee: null }))).toBe("");
    expect(initialFeeDraft(trade({ side: "BUY" }))).toBe("");
    expect(initialFeeDraft(trade({ side: "SELL" }))).toBeNull();
  });

  it("처음 단가 — 달러가 있으면 달러, 단가를 모르는 추정은 비움", () => {
    expect(initialTradePrice(trade())).toBe("500");
    expect(initialTradePrice(trade({ price_usd: null }))).toBe("700000");
    expect(initialTradePrice(trade({ price_estimated: true }))).toBe("");
  });

  it("자동 수수료 — 거래세를 모르거나 둘 다 없으면 채우지 않는다", () => {
    expect(autoTradeFee(150, 2_000, true)).toBe(2_150);
    expect(autoTradeFee(null, 2_000, true)).toBe(2_000);
    expect(autoTradeFee(150, null, true)).toBe(150);
    expect(autoTradeFee(null, null, true)).toBeNull();
    expect(autoTradeFee(150, null, false)).toBeNull();
  });

  it("요율 입력 검사", () => {
    expect(parseFeePct("")).toEqual({ ok: true, pct: null });
    expect(parseFeePct("0.015")).toEqual({ ok: true, pct: 0.015 });
    expect(parseFeePct("-1").ok).toBe(false);
    expect(parseFeePct(String(MAX_TRADE_FEE_PCT + 1)).ok).toBe(false);
    expect(parseFeePct("abc").ok).toBe(false);
  });

  it("요율은 직접 고쳤고 저장값과 다를 때만 저장한다", () => {
    const base = { accountId: "a1", region: "DOMESTIC" as const, savedPct: 0.015 };
    expect(feeRateChange({ ...base, feePctDraft: null, pct: 0.015 })).toBeNull();
    expect(feeRateChange({ ...base, feePctDraft: "0.015", pct: 0.015 })).toBeNull();
    expect(feeRateChange({ ...base, region: null, feePctDraft: "0.02", pct: 0.02 })).toBeNull();
    expect(feeRateChange({ ...base, feePctDraft: "0.02", pct: 0.02 })).toEqual({
      accountId: "a1",
      region: "DOMESTIC",
      pct: 0.02,
    });
    expect(feeRateChange({ ...base, feePctDraft: "", pct: null })).toEqual({
      accountId: "a1",
      region: "DOMESTIC",
      pct: null,
    });
  });
});

describe("recordEditPrice", () => {
  const base = {
    id: "t1",
    account_id: "a",
    side: "BUY",
    ticker: "AAPL",
    market: "NASDAQ",
    name: "Apple",
    qty: 1,
    price_krw: 280_000,
    fee: null,
    trade_date: "2026-10-01",
    notes: null,
    created_at: "",
  } satisfies TradeRecord;

  it("달러로 적은 해외 기록은 그 달러 단가로 연다", () => {
    expect(recordEditPrice({ ...base, price_usd: 200.5 })).toEqual({
      price: "200.5",
      legacyKrw: null,
    });
  });

  it("달러 단가가 없는 옛 해외 기록은 원화 단가를 넘겨 창이 환율로 나눈다", () => {
    expect(recordEditPrice({ ...base, price_usd: null })).toEqual({
      price: "",
      legacyKrw: 280_000,
    });
    // 토스·메리츠 해외 보유분 시장 "US"도 해외
    expect(recordEditPrice({ ...base, market: "US" }).legacyKrw).toBe(280_000);
  });

  it("국내는 원화 그대로", () => {
    expect(recordEditPrice({ ...base, market: "KOSPI", price_krw: 70_000 })).toEqual({
      price: "70000",
      legacyKrw: null,
    });
  });
});

describe("krwToUsdPrice", () => {
  it("소수 넷째 자리로 나눈다", () => {
    expect(krwToUsdPrice(280_000, 1400)).toBe(200);
    expect(krwToUsdPrice(100_000, 1300)).toBe(76.9231);
  });

  it("환율이 없으면 null", () => {
    expect(krwToUsdPrice(1000, null)).toBeNull();
    expect(krwToUsdPrice(1000, 0)).toBeNull();
  });
});
