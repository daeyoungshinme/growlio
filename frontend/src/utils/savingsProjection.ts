/** 월 복리 수익률 — 적립 시나리오(`dcaScenarioProjection`)·은퇴 계획(`retirementPlan`)이 같이 쓴다 */

/** 연 수익률(%) → 월 복리 수익률. 12개월 복리가 정확히 연 수익률이 된다 — 백엔드 `monthly_rate`와 같은 식. */
export function monthlyRate(annualReturnPct: number): number {
  return Math.pow(1 + annualReturnPct / 100, 1 / 12) - 1;
}
