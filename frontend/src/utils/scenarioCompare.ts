/**
 * 목표 시나리오 비교(plans/261 F) — 지금 자산에서 출발해 월 적립액·연 수익률을 바꿨을 때 목표 달성 시점·N년 뒤 자산.
 * 공식은 `dcaScenarioProjection`(백엔드 `dca_service._build_projection_curve` 포팅본)을 그대로 쓴다.
 */
import type { DCAProjectionPoint } from "@/api/invest";
import {
  monthAfter,
  monthsToReachGoal,
  projectedValueAtMonth,
} from "@/utils/dcaScenarioProjection";

export interface ScenarioInput {
  monthlyDeposit: number;
  annualReturnPct: number;
}

export interface ScenarioStart {
  month: string;
  value: number;
  /** 실제 자산 기록이 없어 계획 곡선의 시작값을 썼는지 */
  fromPlan: boolean;
}

export interface ScenarioResult {
  /** 출발 달부터 목표에 처음 닿는 개월 수(이미 넘었으면 0, 50년 안에 못 닿으면 null) */
  monthsToGoal: number | null;
  reachMonth: string | null;
  /** 첫 시나리오(현재 설정) 대비 개월 차이 — 음수면 더 빠르다. 어느 한쪽이 못 닿으면 null */
  deltaMonths: number | null;
  valueAtYears: { years: number; value: number }[];
}

export const SCENARIO_HORIZON_YEARS = [5, 10] as const;

/** 출발점 — 실제 자산이 기록된 마지막 달. 없으면 계획 곡선의 첫 달(초기 투자금) */
export function scenarioStart(points: readonly DCAProjectionPoint[]): ScenarioStart | null {
  for (let i = points.length - 1; i >= 0; i--) {
    const p = points[i];
    if (p && p.has_data && p.actual_krw != null)
      return { month: p.month, value: p.actual_krw, fromPlan: false };
  }
  const first = points[0];
  return first ? { month: first.month, value: first.projected_krw, fromPlan: true } : null;
}

export function compareScenarios(
  start: ScenarioStart,
  goalAmount: number,
  scenarios: readonly ScenarioInput[],
  horizons: readonly number[] = SCENARIO_HORIZON_YEARS,
): ScenarioResult[] {
  const months = scenarios.map((s) =>
    monthsToReachGoal(start.value, s.monthlyDeposit, s.annualReturnPct, goalAmount),
  );
  const base = months[0] ?? null;
  return scenarios.map((s, i) => {
    const n = months[i] ?? null;
    return {
      monthsToGoal: n,
      reachMonth: n == null ? null : monthAfter(start.month, n),
      deltaMonths: n == null || base == null || i === 0 ? null : n - base,
      valueAtYears: horizons.map((years) => ({
        years,
        value: projectedValueAtMonth(start.value, s.monthlyDeposit, s.annualReturnPct, years * 12),
      })),
    };
  });
}

/** "12개월 빨라요" / "3개월 늦어요" / "같아요" */
export function fmtDeltaMonths(delta: number): string {
  if (delta === 0) return "같아요";
  const abs = Math.abs(delta);
  const span =
    abs >= 12 ? `${Math.floor(abs / 12)}년${abs % 12 ? ` ${abs % 12}개월` : ""}` : `${abs}개월`;
  return delta < 0 ? `${span} 빨라요` : `${span} 늦어요`;
}

/** "2027-03" → "2027년 3월" */
export function fmtYearMonth(key: string): string {
  return `${key.slice(0, 4)}년 ${Number(key.slice(5, 7))}월`;
}
