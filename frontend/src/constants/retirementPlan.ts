/**
 * 은퇴 생활비 계획 기본 가정(plans/224) — 서버는 비워 둔 값을 NULL로 두므로 기본값은 여기 한 곳에만 있다.
 * 물가는 한국은행 물가안정목표(2%)보다 조금 높게, 수익률은 보수적 프리셋(4%)과 같게 둔다.
 */
export const RETIREMENT_DEFAULTS = {
  inflationPct: 2.5,
  postReturnPct: 4,
  endAge: 90,
  pensionStartAge: 65,
} as const;

/** 서버 `GoalUpdate` 검증 범위와 같게 */
export const RETIREMENT_LIMITS = {
  inflationPct: { min: 0, max: 20 },
  postReturnPct: { min: 0, max: 30 },
  endAge: { min: 50, max: 120 },
  pensionStartAge: { min: 40, max: 100 },
} as const;
