import { describe, it, expect } from "vitest";
import type { AssetAccount } from "@/api/assets";
import {
  asksTradeDepositReflect,
  tradeCashChange,
  tradeCashUsdChange,
  tradeCashKrw,
  tradeCashUsd,
} from "@/utils/tradeCash";

describe("tradeCashKrw", () => {
  it("매수는 수량×단가에 수수료를 더한 만큼 예수금이 준다", () => {
    expect(tradeCashKrw({ side: "BUY", qty: 3, price_krw: 10_000, fee: 15 })).toBe(-30_015);
  });

  it("매도는 수수료·거래세를 뺀 만큼 예수금이 는다", () => {
    expect(tradeCashKrw({ side: "SELL", qty: 3, price_krw: 10_000, fee: 75 })).toBe(29_925);
  });

  it("수수료가 없으면 0으로 본다", () => {
    expect(tradeCashKrw({ side: "SELL", qty: 1, price_krw: 500, fee: null })).toBe(500);
    expect(tradeCashKrw({ side: "BUY", qty: 1, price_krw: 500 })).toBe(-500);
  });
});

describe("tradeCashChange", () => {
  const buy = { side: "BUY" as const, qty: 2, price_krw: 10_000, fee: 10 };

  it("새 기록은 전액", () => {
    expect(tradeCashChange(null, buy)).toBe(-20_010);
  });

  it("값이 그대로인 수정은 0 — 메모만 고쳐도 이중 반영하지 않는다", () => {
    expect(tradeCashChange(buy, { ...buy })).toBe(0);
  });

  it("수량을 늘린 수정은 늘어난 만큼만 더 뺀다", () => {
    expect(tradeCashChange(buy, { ...buy, qty: 3 })).toBe(-10_000);
  });

  it("매수를 매도로 바꾸면 되돌린 매수와 매도 금액을 함께 반영한다", () => {
    expect(tradeCashChange(buy, { ...buy, side: "SELL" })).toBe(19_990 + 20_010);
  });
});

describe("tradeCashUsd", () => {
  it("거래일 환율로 달러로 되돌린다(센트 반올림)", () => {
    expect(tradeCashUsd(-280_000, 1400)).toBe(-200);
    expect(tradeCashUsd(1000, 1300)).toBe(0.77);
  });

  it("환율이 없으면 null", () => {
    expect(tradeCashUsd(1000, null)).toBeNull();
    expect(tradeCashUsd(1000, 0)).toBeNull();
  });
});

describe("asksTradeDepositReflect", () => {
  it("수기 입력 계좌만 묻는다 — 연동 계좌 예수금엔 체결한 매매가 이미 들어 있다", () => {
    expect(asksTradeDepositReflect({ data_source: "MANUAL" } as AssetAccount)).toBe(true);
    expect(asksTradeDepositReflect({ data_source: "KIWOOM_API" } as AssetAccount)).toBe(false);
    expect(asksTradeDepositReflect(undefined)).toBe(false);
  });
});

describe("tradeCashUsdChange (plans/269 A1)", () => {
  const before = { side: "BUY" as const, qty: 2, price_krw: 260_000, fee: 0 }; // 200달러 × 1,300원
  it("새 기록은 그 거래일 환율로 전액", () => {
    expect(tradeCashUsdChange(null, null, before, 1300)).toBe(-400);
  });
  it("거래일만 바꾼 수정은 0 — 각자 거래일 환율로 되돌린다", () => {
    const after = { ...before, price_krw: 280_000 }; // 같은 200달러 × 1,400원
    expect(tradeCashUsdChange(before, 1300, after, 1400)).toBe(0);
  });
  it("달러 단가가 있는 기록은 저장할 때 쓴 환율로 되돌린다 — 다시 받은 종가와 달라도 0 (plans/270 A1)", () => {
    // 오늘 날짜로 현재 환율 1,450원에 저장(200달러) → 다음 날 그날 종가 1,400원으로 다시 연다
    const saved = { side: "BUY" as const, qty: 2, price_krw: 290_000, price_usd: 200, fee: 0 };
    const reopened = { ...saved, price_krw: 280_000 };
    expect(tradeCashUsdChange(saved, 1400, reopened, 1400)).toBe(0);
  });
  it("수수료를 그대로 둔 수정은 수수료도 수정 전 환율로 — 센트 차액을 만들지 않는다 (plans/271 A1)", () => {
    // 1,450원에 저장(200달러·수수료 1,450원) → 종가 1,400원으로 다시 열어 그대로 저장
    const saved = { side: "BUY" as const, qty: 2, price_krw: 290_000, price_usd: 200, fee: 1450 };
    expect(tradeCashUsdChange(saved, 1400, { ...saved, price_krw: 280_000 }, 1400)).toBe(0);
  });
  it("수수료를 고친 수정은 새 수수료를 새 환율로", () => {
    const saved = { side: "BUY" as const, qty: 2, price_krw: 290_000, price_usd: 200, fee: 1450 };
    // 수수료 1달러(1,450원) → 2달러(1,400원 환율로 2,800원) — 매수라 1달러 더 줄어든다
    expect(tradeCashUsdChange(saved, 1400, { ...saved, price_krw: 280_000, fee: 2800 }, 1400)).toBe(
      -1,
    );
  });
  it("달러 단가가 없는 옛 기록은 받은 거래일 환율로 되돌린다", () => {
    expect(
      tradeCashUsdChange({ ...before, price_usd: null }, 1300, { ...before, qty: 3 }, 1300),
    ).toBe(-200);
  });
  it("수량을 바꾸면 달러 차액만", () => {
    expect(tradeCashUsdChange(before, 1300, { ...before, qty: 3, price_krw: 260_000 }, 1300)).toBe(
      -200,
    );
  });
  it("환율이 하나라도 없으면 null", () => {
    expect(tradeCashUsdChange(before, null, before, 1300)).toBeNull();
    expect(tradeCashUsdChange(null, null, before, null)).toBeNull();
  });
});
