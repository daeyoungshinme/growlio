import { describe, it, expect } from "vitest";
import { projectedValueAtMonth, monthAfter, monthsToReachGoal } from "../dcaScenarioProjection";

describe("projectedValueAtMonth", () => {
  it("n=0이면 초기값 그대로 반환", () => {
    expect(projectedValueAtMonth(10_000_000, 500_000, 7, 0)).toBe(10_000_000);
  });

  it("r=0(수익률 0%)이면 원금 단순 합산", () => {
    expect(projectedValueAtMonth(10_000_000, 500_000, 0, 12)).toBe(10_000_000 + 500_000 * 12);
  });

  it("양수 r이면 백엔드 공식과 동일한 복리 계산", () => {
    const initial = 10_000_000;
    const pmt = 500_000;
    const annualReturnPct = 7;
    const n = 12;
    const r = Math.pow(1 + annualReturnPct / 100, 1 / 12) - 1;
    const expected = initial * Math.pow(1 + r, n) + pmt * ((Math.pow(1 + r, n) - 1) / r);
    expect(projectedValueAtMonth(initial, pmt, annualReturnPct, n)).toBeCloseTo(expected, 6);
  });

  it("수익률이 높을수록 같은 개월수에서 더 큰 값", () => {
    const conservative = projectedValueAtMonth(10_000_000, 500_000, 4, 24);
    const aggressive = projectedValueAtMonth(10_000_000, 500_000, 10, 24);
    expect(aggressive).toBeGreaterThan(conservative);
  });
});

describe("monthsToReachGoal", () => {
  it("수익률 0%면 원금 합산으로 닿는 달", () => {
    expect(monthsToReachGoal(0, 1_000_000, 0, 12_000_000)).toBe(12);
  });

  it("이미 목표 이상이면 0개월", () => {
    expect(monthsToReachGoal(20_000_000, 0, 5, 10_000_000)).toBe(0);
  });

  it("수익률이 높을수록 일찍 닿는다", () => {
    const low = monthsToReachGoal(10_000_000, 500_000, 4, 100_000_000)!;
    const high = monthsToReachGoal(10_000_000, 500_000, 10, 100_000_000)!;
    expect(high).toBeLessThan(low);
  });

  it("50년 안에 못 닿으면 null", () => {
    expect(monthsToReachGoal(0, 1, 0, 1_000_000_000)).toBeNull();
  });
});

describe("monthAfter", () => {
  it("연도를 넘긴다", () => {
    expect(monthAfter("2026-11", 0)).toBe("2026-11");
    expect(monthAfter("2026-11", 2)).toBe("2027-01");
    expect(monthAfter("2026-01", 25)).toBe("2028-02");
  });
});
