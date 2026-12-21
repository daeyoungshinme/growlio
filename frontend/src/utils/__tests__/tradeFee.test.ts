import { describe, it, expect } from "vitest";
import type { AssetAccount } from "@/api/assets";
import { calcTradeFee, savedTradeFeePct, tradeFeeRegion } from "@/utils/tradeFee";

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
