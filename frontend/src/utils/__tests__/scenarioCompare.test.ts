import { describe, expect, it } from "vitest";
import type { DCAProjectionPoint } from "@/api/invest";
import {
  compareScenarios,
  fmtDeltaMonths,
  fmtYearMonth,
  scenarioStart,
} from "@/utils/scenarioCompare";

const pt = (month: string, projected: number, actual: number | null): DCAProjectionPoint => ({
  month,
  projected_krw: projected,
  actual_krw: actual,
  achievement_pct: null,
  has_data: actual != null,
});

describe("scenarioStart", () => {
  it("실제 자산이 있는 마지막 달에서 출발", () => {
    const s = scenarioStart([
      pt("2026-01", 100, 90),
      pt("2026-02", 110, 120),
      pt("2026-03", 120, null),
    ]);
    expect(s).toEqual({ month: "2026-02", value: 120, fromPlan: false });
  });

  it("실제 기록이 없으면 계획 첫 달", () => {
    expect(scenarioStart([pt("2026-01", 100, null)])).toEqual({
      month: "2026-01",
      value: 100,
      fromPlan: true,
    });
    expect(scenarioStart([])).toBeNull();
  });
});

describe("compareScenarios", () => {
  const start = { month: "2026-12", value: 0, fromPlan: false };

  it("수익률 0%면 원금 단순 합산 — 적립액을 두 배로 하면 절반 기간", () => {
    const [base, double] = compareScenarios(start, 1_200_000, [
      { monthlyDeposit: 100_000, annualReturnPct: 0 },
      { monthlyDeposit: 200_000, annualReturnPct: 0 },
    ]);
    expect(base?.monthsToGoal).toBe(12);
    expect(base?.reachMonth).toBe("2027-12");
    expect(base?.deltaMonths).toBeNull();
    expect(double?.monthsToGoal).toBe(6);
    expect(double?.deltaMonths).toBe(-6);
    expect(base?.valueAtYears).toEqual([
      { years: 5, value: 6_000_000 },
      { years: 10, value: 12_000_000 },
    ]);
  });

  it("못 닿는 시나리오는 차이를 계산하지 않는다", () => {
    const [, never] = compareScenarios(start, 1e15, [
      { monthlyDeposit: 100_000, annualReturnPct: 0 },
      { monthlyDeposit: 0, annualReturnPct: 0 },
    ]);
    expect(never?.monthsToGoal).toBeNull();
    expect(never?.reachMonth).toBeNull();
    expect(never?.deltaMonths).toBeNull();
  });

  it("이미 넘었으면 0개월", () => {
    const [r] = compareScenarios({ ...start, value: 2_000_000 }, 1_000_000, [
      { monthlyDeposit: 0, annualReturnPct: 5 },
    ]);
    expect(r?.monthsToGoal).toBe(0);
    expect(r?.reachMonth).toBe("2026-12");
  });
});

describe("fmtDeltaMonths", () => {
  it("개월·년 표기", () => {
    expect(fmtDeltaMonths(0)).toBe("같아요");
    expect(fmtDeltaMonths(-3)).toBe("3개월 빨라요");
    expect(fmtDeltaMonths(14)).toBe("1년 2개월 늦어요");
    expect(fmtDeltaMonths(-24)).toBe("2년 빨라요");
    expect(fmtYearMonth("2027-03")).toBe("2027년 3월");
  });
});
