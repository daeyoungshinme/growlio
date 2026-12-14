import { monthlyRate } from "@/utils/savingsProjection";
import { projectedValueAtMonth } from "@/utils/dcaScenarioProjection";

/**
 * 은퇴 생활비 계획 계산(plans/224) — 금액 입력은 전부 현재 가치(월), 결과는 따로 적지 않으면 그 시점의 실제 금액(명목)이다.
 * 생활비와 연금은 매달 물가만큼 오르고, 남은 자금은 은퇴 후 수익률로 계속 운용된다고 본다. 세금은 넣지 않는다.
 */
export interface RetirementInputs {
  monthlyExpenseKrw: number;
  inflationPct: number;
  postReturnPct: number;
  endAge: number;
  pensionMonthlyKrw: number;
  pensionStartAge: number;
  retireYear: number;
  birthYear: number;
}

export interface RetirementMilestone {
  age: number;
  year: number;
  expenseKrw: number;
  /** 연금을 뺀, 모아 둔 돈에서 꺼내 쓸 금액 */
  withdrawalKrw: number;
}

export interface RetirementPlan {
  monthsToRetirement: number;
  retireAge: number;
  expenseAtRetirementKrw: number;
  /** 은퇴 시점에 모여 있어야 하는 돈 */
  requiredKrw: number;
  /** requiredKrw를 지금 돈 가치로 바꾼 값 */
  requiredTodayKrw: number;
  milestones: RetirementMilestone[];
}

export type RetirementPlanResult =
  { ok: true; plan: RetirementPlan } | { ok: false; reason: "PAST_YEAR" | "END_AGE" };

/**
 * 오늘("YYYY-MM-DD")부터 그해 12월 말까지 남은 개월 수 — 백엔드 `months_until_year_end`와 같은 규칙
 * (올해가 은퇴 연도면 12월에도 최소 1개월). 지난 연도면 null.
 */
export function monthsUntilYearEnd(targetYear: number, today: string): number | null {
  const [y, m] = today.split("-").map(Number) as [number, number];
  if (targetYear < y) return null;
  return Math.max(1, (targetYear - y) * 12 + (12 - m));
}

/** 물가를 반영한 금액의 반올림 단위 */
const PRICE_ROUND_UNIT = 10_000;

/** 입력일 뒤로 꽉 채워 지난 개월 수 */
function fullMonthsSince(setOn: string, today: string): number {
  const [y0, m0, d0] = setOn.split("-").map(Number) as [number, number, number];
  const [y, m, d] = today.split("-").map(Number) as [number, number, number];
  return Math.max(0, (y - y0) * 12 + (m - m0) - (d < d0 ? 1 : 0));
}

/**
 * 예전에 입력한 금액을 지금 물가로 바꾼다 — 실제 물가 통계가 아니라 사용자가 정한 물가상승률을 쓴다.
 * 한 달이 안 지났거나 입력일을 모르면(NULL) 입력한 값 그대로.
 */
export function toTodayPrice(
  amountKrw: number,
  setOn: string | null | undefined,
  inflationPct: number,
  today: string,
): number {
  const months = setOn ? fullMonthsSince(setOn, today) : 0;
  if (months === 0 || inflationPct === 0) return amountKrw;
  const raised = amountKrw * Math.pow(1 + monthlyRate(inflationPct), months);
  // 반올림 때문에 입력한 값보다 작아지지 않게
  return Math.max(amountKrw, Math.round(raised / PRICE_ROUND_UNIT) * PRICE_ROUND_UNIT);
}

export function computeRetirementPlan(
  input: RetirementInputs,
  today: string,
): RetirementPlanResult {
  const monthsToRetirement = monthsUntilYearEnd(input.retireYear, today);
  if (monthsToRetirement === null) return { ok: false, reason: "PAST_YEAR" };
  const retireAge = input.retireYear - input.birthYear;
  const years = input.endAge - retireAge;
  if (years <= 0) return { ok: false, reason: "END_AGE" };

  const inflation = 1 + monthlyRate(input.inflationPct);
  const growth = 1 + monthlyRate(input.postReturnPct);
  // 은퇴는 연말이라 첫 달(m=0)은 (은퇴 나이 + 1)세가 되는 해의 1월이다
  const pensionFromMonth = Math.max(0, (input.pensionStartAge - retireAge - 1) * 12);

  /** 은퇴 후 m번째 달에 꺼낼 돈(현재 가치) */
  const realWithdrawal = (m: number) =>
    Math.max(
      0,
      input.monthlyExpenseKrw - (m >= pensionFromMonth ? Math.max(0, input.pensionMonthlyKrw) : 0),
    );
  const priceAt = (m: number) => Math.pow(inflation, monthsToRetirement + m);

  let requiredKrw = 0;
  for (let m = 0; m < years * 12; m++) {
    requiredKrw += (realWithdrawal(m) * priceAt(m)) / Math.pow(growth, m);
  }

  const offsets = [0, 10, 20].filter((y) => y < years).concat(years);
  return {
    ok: true,
    plan: {
      monthsToRetirement,
      retireAge,
      expenseAtRetirementKrw: input.monthlyExpenseKrw * priceAt(0),
      requiredKrw,
      requiredTodayKrw: requiredKrw / priceAt(0),
      milestones: offsets.map((y) => ({
        age: retireAge + y,
        year: input.retireYear + y,
        expenseKrw: input.monthlyExpenseKrw * priceAt(y * 12),
        withdrawalKrw: realWithdrawal(y * 12) * priceAt(y * 12),
      })),
    },
  };
}

export interface RetirementGap {
  /** 지금 속도로 모았을 때 은퇴 시점 예상 자산 */
  projectedKrw: number;
  /** 필요 자금 − 예상 자산(충분하면 0) */
  shortfallKrw: number;
  /** 부족분을 메우려면 매달 더 넣어야 하는 돈(충분하면 0) */
  extraMonthlyKrw: number;
}

/** 현재 투자자산에 월 적립을 이어 갔을 때 필요 자금에 닿는지 */
export function computeRetirementGap(
  plan: Pick<RetirementPlan, "monthsToRetirement" | "requiredKrw">,
  currentAssetsKrw: number,
  monthlyDepositKrw: number,
  annualReturnPct: number,
): RetirementGap {
  const n = plan.monthsToRetirement;
  const projectedKrw = projectedValueAtMonth(
    currentAssetsKrw,
    monthlyDepositKrw,
    annualReturnPct,
    n,
  );
  const shortfallKrw = Math.max(0, plan.requiredKrw - projectedKrw);
  // 매달 1원을 더 넣으면 은퇴 시점에 늘어나는 금액
  const perWon = projectedValueAtMonth(0, 1, annualReturnPct, n);
  return { projectedKrw, shortfallKrw, extraMonthlyKrw: shortfallKrw / perWon };
}
