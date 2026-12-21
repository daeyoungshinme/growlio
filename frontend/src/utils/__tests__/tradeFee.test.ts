import { describe, it, expect } from "vitest";
import type { AssetAccount } from "@/api/assets";
import {
  calcSellTax,
  calcTradeFee,
  feePctFromTotal,
  savedTradeFeePct,
  tradeFeeRegion,
} from "@/utils/tradeFee";

describe("calcTradeFee", () => {
  // 백엔드 `test_period_purchase_service.test_calc_trade_fee`와 같은 표 — 함께 고친다
  it.each([
    [10, 80_000, 0.015, 120],
    [5, 90_000, 0.0140527, 63],
    [1, 10_000, 0.005, 1],
    [1, 9_000, 0.005, 0],
    [2.5, 280_000, 0.25, 1_750],
    [3, 70_000, 0, 0],
  ])("%d주 × %d원 × %d%% = %d원", (qty, price, pct, fee) => {
    expect(calcTradeFee(qty, price, pct)).toBe(fee);
  });

  it("요율·수량·단가 중 하나라도 없으면 계산하지 않는다", () => {
    expect(calcTradeFee(1, 1000, null)).toBeNull();
    expect(calcTradeFee(0, 1000, 0.1)).toBeNull();
    expect(calcTradeFee(1, 0, 0.1)).toBeNull();
    expect(calcTradeFee(1, 1000, NaN)).toBeNull();
  });
});

describe("요율 고르기", () => {
  it("토스·메리츠 해외(US)는 해외 요율", () => {
    const account = { trade_fee_pct_domestic: 0.015, trade_fee_pct_overseas: 0.25 } as AssetAccount;
    expect(savedTradeFeePct(account, tradeFeeRegion("US"))).toBe(0.25);
    expect(savedTradeFeePct(account, tradeFeeRegion("KOSDAQ"))).toBe(0.015);
    expect(savedTradeFeePct(undefined, "DOMESTIC")).toBeNull();
  });
});

describe("증권거래세", () => {
  // 백엔드 `test_securities_transaction_tax.test_calc_sell_tax`와 같은 표 — 함께 고친다
  it.each([
    [50, 160_000, 20, 16_000],
    [3, 33_333, 15, 149],
    [1, 100, 20, 0],
  ])("%d주 × %d원 × %dbp = %d원", (qty, price, bp, tax) => {
    expect(calcSellTax(qty, price, bp)).toBe(tax);
  });

  it("실제로 빠진 16,340원에서 요율을 구하고 다시 같은 금액이 된다", () => {
    expect(feePctFromTotal(16_340, 16_000, 8_000_000)).toBe(0.00425);
    expect(calcTradeFee(50, 160_000, 0.00425)! + calcSellTax(50, 160_000, 20)!).toBe(16_340);
  });

  it("거래세보다 적거나 요율이 5%를 넘으면 구하지 않는다", () => {
    expect(feePctFromTotal(15_999, 16_000, 8_000_000)).toBeNull();
    expect(feePctFromTotal(500_000, 16_000, 8_000_000)).toBeNull();
    expect(feePctFromTotal(1, 0, 0)).toBeNull();
  });
});
