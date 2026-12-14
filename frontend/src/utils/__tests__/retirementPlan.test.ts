import { describe, expect, it } from "vitest";
import {
  computeRetirementGap,
  computeRetirementPlan,
  monthsUntilYearEnd,
  toTodayPrice,
  type RetirementInputs,
} from "@/utils/retirementPlan";

// 2026-12에 2046년 은퇴 → 정확히 240개월 뒤
const TODAY = "2026-12-14";

const BASE: RetirementInputs = {
  monthlyExpenseKrw: 3_000_000,
  inflationPct: 2.5,
  postReturnPct: 4,
  endAge: 90,
  pensionMonthlyKrw: 0,
  pensionStartAge: 65,
  retireYear: 2046,
  birthYear: 1986,
};

function planOf(overrides: Partial<RetirementInputs> = {}, today = TODAY) {
  const result = computeRetirementPlan({ ...BASE, ...overrides }, today);
  if (!result.ok) throw new Error(result.reason);
  return result.plan;
}

describe("monthsUntilYearEnd", () => {
  it("그해 12월 말까지 남은 개월 수", () => {
    expect(monthsUntilYearEnd(2046, TODAY)).toBe(240);
    expect(monthsUntilYearEnd(2027, "2026-03-01")).toBe(21);
  });

  it("올해가 은퇴 연도면 12월에도 최소 1개월, 지난 연도는 null", () => {
    expect(monthsUntilYearEnd(2026, TODAY)).toBe(1);
    expect(monthsUntilYearEnd(2025, TODAY)).toBeNull();
  });
});

describe("computeRetirementPlan", () => {
  it("월 300만·물가 2.5%·20년 뒤 60세 은퇴 → 월 약 492만, 총 약 14.35억", () => {
    const plan = planOf();
    expect(plan.retireAge).toBe(60);
    expect(plan.expenseAtRetirementKrw / 10_000).toBeCloseTo(491.58, 1);
    // 손으로 푼 값: 491.58만 × (1 − (1.025/1.04)^30) / (1 − (1.025/1.04)^(1/12))
    const q = 1.025 / 1.04;
    const closedForm = (3_000_000 * 1.025 ** 20 * (1 - q ** 30)) / (1 - Math.pow(q, 1 / 12));
    expect(plan.requiredKrw).toBeCloseTo(closedForm, -2);
    expect(plan.requiredKrw / 1e8).toBeCloseTo(14.35, 1);
    expect(plan.requiredTodayKrw).toBeCloseTo(plan.requiredKrw / 1.025 ** 20, 0);
  });

  it("65세부터 연금 월 100만이면 약 10.3억으로 준다", () => {
    expect(planOf({ pensionMonthlyKrw: 1_000_000 }).requiredKrw / 1e8).toBeCloseTo(10.33, 1);
  });

  it("물가와 수익률이 같으면 은퇴 때 생활비 × 개월 수", () => {
    const plan = planOf({ inflationPct: 3, postReturnPct: 3 });
    expect(plan.requiredKrw).toBeCloseTo(plan.expenseAtRetirementKrw * 360, -1);
  });

  it("물가·수익률이 모두 0%면 단순 합", () => {
    expect(planOf({ inflationPct: 0, postReturnPct: 0 }).requiredKrw).toBeCloseTo(
      3_000_000 * 360,
      0,
    );
  });

  it("연금이 생활비보다 크면 남는 돈을 쌓지 않고 그 기간만 0원", () => {
    const flat = { inflationPct: 0, postReturnPct: 0, pensionMonthlyKrw: 5_000_000 };
    // 61~64세 48개월만 스스로 부담
    expect(planOf(flat).requiredKrw).toBeCloseTo(3_000_000 * 48, 0);
    // 은퇴 전에 연금이 시작되면 첫 달부터 충당
    expect(planOf({ ...flat, pensionStartAge: 55 }).requiredKrw).toBe(0);
  });

  it("생활비 추이는 은퇴·10년·20년 뒤와 종료 나이", () => {
    const { milestones } = planOf({ pensionMonthlyKrw: 1_000_000 });
    expect(milestones.map((m) => [m.age, m.year])).toEqual([
      [60, 2046],
      [70, 2056],
      [80, 2066],
      [90, 2076],
    ]);
    expect(milestones[0]?.withdrawalKrw).toBe(milestones[0]?.expenseKrw);
    const at70 = milestones[1];
    expect((at70?.withdrawalKrw ?? 0) / (at70?.expenseKrw ?? 1)).toBeCloseTo(2 / 3, 6);
    expect(planOf({ endAge: 70 }).milestones.map((m) => m.age)).toEqual([60, 70]);
  });

  it("지난 은퇴 연도·은퇴 나이 이하 종료 나이는 계산하지 않는다", () => {
    expect(computeRetirementPlan({ ...BASE, retireYear: 2025 }, TODAY)).toEqual({
      ok: false,
      reason: "PAST_YEAR",
    });
    expect(computeRetirementPlan({ ...BASE, endAge: 60 }, TODAY)).toEqual({
      ok: false,
      reason: "END_AGE",
    });
  });
});

describe("computeRetirementGap", () => {
  it("추가 적립액을 더하면 필요 자금에 정확히 닿는다", () => {
    const plan = { monthsToRetirement: 240, requiredKrw: 1_435_000_000 };
    const gap = computeRetirementGap(plan, 100_000_000, 1_000_000, 6);
    expect(gap.shortfallKrw).toBeGreaterThan(0);
    const filled = computeRetirementGap(plan, 100_000_000, 1_000_000 + gap.extraMonthlyKrw, 6);
    expect(filled.projectedKrw).toBeCloseTo(plan.requiredKrw, -1);
  });

  it("이미 충분하면 부족분·추가 적립이 0, 수익률 0%도 계산된다", () => {
    const enough = computeRetirementGap(
      { monthsToRetirement: 12, requiredKrw: 1_000 },
      10_000,
      0,
      0,
    );
    expect(enough).toEqual({ projectedKrw: 10_000, shortfallKrw: 0, extraMonthlyKrw: 0 });
    expect(
      computeRetirementGap({ monthsToRetirement: 10, requiredKrw: 1_000 }, 0, 0, 0).extraMonthlyKrw,
    ).toBe(100);
  });
});

describe("toTodayPrice", () => {
  it("입력한 뒤 지난 기간만큼 물가를 반영해 만원 단위로 맞춘다", () => {
    // 300만 × 1.025^2 = 315.2만, ×1.025^10 = 384.0만
    expect(toTodayPrice(3_000_000, "2026-12-14", 2.5, "2028-12-14")).toBe(3_150_000);
    expect(toTodayPrice(3_000_000, "2026-12-14", 2.5, "2036-12-14")).toBe(3_840_000);
  });

  it("꽉 찬 한 달이 안 지났거나 입력일이 없거나 물가가 0%면 입력한 값 그대로", () => {
    expect(toTodayPrice(3_001_234, "2026-12-14", 2.5, "2027-01-13")).toBe(3_001_234);
    expect(toTodayPrice(3_001_234, null, 2.5, "2036-12-14")).toBe(3_001_234);
    expect(toTodayPrice(3_001_234, "2026-12-14", 0, "2036-12-14")).toBe(3_001_234);
    // 기기 시계가 입력일보다 앞서도 줄어들지 않는다
    expect(toTodayPrice(3_001_234, "2026-12-14", 2.5, "2026-01-01")).toBe(3_001_234);
  });

  it("반올림 때문에 입력한 값보다 작아지지 않는다", () => {
    expect(toTodayPrice(1_004_000, "2026-12-14", 0.1, "2027-01-14")).toBe(1_004_000);
  });

  it("시간이 흘러도 은퇴 시점 생활비는 거의 같다", () => {
    const later = "2031-12-14";
    const before = computeRetirementPlan(BASE, TODAY);
    const after = computeRetirementPlan(
      { ...BASE, monthlyExpenseKrw: toTodayPrice(BASE.monthlyExpenseKrw, TODAY, 2.5, later) },
      later,
    );
    if (!before.ok || !after.ok) throw new Error("계산 실패");
    const ratio = after.plan.expenseAtRetirementKrw / before.plan.expenseAtRetirementKrw;
    expect(Math.abs(ratio - 1)).toBeLessThan(0.005);
  });
});
