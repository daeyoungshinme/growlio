import type {
  MarketConditionMode,
  ScheduleType,
  TaxImpactGateMode,
  TriggerCondition,
} from "@/api/alerts";

export const SCHEDULE_OPTIONS: { value: ScheduleType; label: string }[] = [
  { value: "DAILY", label: "매일" },
  { value: "WEEKLY", label: "매주" },
  { value: "MONTHLY", label: "매월" },
  { value: "QUARTERLY", label: "3개월" },
  { value: "SEMIANNUAL", label: "6개월" },
  { value: "ANNUAL", label: "1년" },
];

export const DAYS_KO = ["월", "화", "수", "목", "금", "토", "일"] as const;

export const SCHEDULE_LABEL: Record<ScheduleType, string> = {
  DAILY: "매일",
  WEEKLY: "매주",
  MONTHLY: "매월",
  QUARTERLY: "매 3개월",
  SEMIANNUAL: "매 6개월",
  ANNUAL: "매년",
};

export const NEEDS_DAY_OF_MONTH: ScheduleType[] = ["MONTHLY", "QUARTERLY", "SEMIANNUAL", "ANNUAL"];

/**
 * 상대 이탈 기준 선택지(목표 대비 %, plans/136) — "off"는 끔. 백엔드 허용 범위 10~100과 맞춘다.
 * 25%면 목표 10% 종목은 7.5% 미만·12.5% 초과에서 이탈("5/25 규칙").
 */
const RELATIVE_THRESHOLD_OPTIONS = [
  { value: "off", label: "끔" },
  { value: "20", label: "20%" },
  { value: "25", label: "25%" },
  { value: "50", label: "50%" },
] as const;

/** 선택지 + 목록에 없는 저장값(API로 30 등)은 그 값을 그대로 보탠다 — "끔"으로 보이면 화면과 저장값이 어긋난다 */
export function relativeThresholdOptions(value: number | null): { value: string; label: string }[] {
  const options: { value: string; label: string }[] = [...RELATIVE_THRESHOLD_OPTIONS];
  if (value != null && !options.some((o) => o.value === String(value))) {
    options.push({ value: String(value), label: `${value}%` });
  }
  return options;
}

export const TRIGGER_CONDITION_OPTIONS: { value: TriggerCondition; label: string; desc: string }[] =
  [
    {
      value: "DRIFT_ONLY",
      label: "비중 이탈 시에만",
      desc: "이탈 종목이 있을 때만 동작합니다 (같은 이탈은 7일마다 다시)",
    },
    {
      value: "SCHEDULE_ONLY",
      label: "주기마다 항상",
      desc: "주기마다 무조건 리포트를 받습니다",
    },
    {
      value: "BOTH",
      label: "주기마다 + 비중 이탈 시",
      desc: "정기 리포트 + 이탈 즉시 알림 (같은 이탈은 7일마다 다시)",
    },
  ];

export const MODE_OPTIONS: { value: "NOTIFY" | "AUTO"; label: string; desc: string }[] = [
  { value: "NOTIFY", label: "알림만 (권장)", desc: "이메일로 알림 수신" },
  { value: "AUTO", label: "자동 실행", desc: "매수는 대기 후 자동 실행, 매도는 이메일 승인 필요" },
];

export const STRATEGY_OPTIONS: {
  value: "BUY_ONLY" | "FULL" | "TWO_PHASE";
  label: string;
  desc: string;
}[] = [
  { value: "BUY_ONLY", label: "매수만", desc: "매도 없이 예수금으로만 매수 — 매매차익 과세 회피" },
  { value: "FULL", label: "매도+매수", desc: "매도 후 매수 순서로 완전 리밸런싱" },
  {
    value: "TWO_PHASE",
    label: "2단계 자동실행",
    desc: "예수금 매수 → 과비중 매도 → 매도금 추가 매수",
  },
];

export const NOTIFY_TIME_OPTIONS: { value: string; label: string }[] = Array.from(
  { length: 30 },
  (_, i) => {
    const totalMinutes = 450 + i * 30; // 07:30(서버가 깨는 시각, EARLIEST_NOTIFY_TIME)부터 22:00까지 30분 간격
    const h = Math.floor(totalMinutes / 60);
    const m = totalMinutes % 60;
    const value = `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
    return { value, label: value };
  },
);

export const BUY_WAIT_MINUTES_OPTIONS: { value: number; label: string }[] = [
  5, 10, 15, 20, 30, 60,
].map((v) => ({ value: v, label: `${v}분` }));

export const MARKET_CONDITION_OPTIONS: {
  value: MarketConditionMode;
  label: string;
  desc: string;
}[] = [
  { value: "DISABLED", label: "신호 무시", desc: "시장 상황과 무관하게 자동 실행" },
  { value: "CAUTIOUS", label: "신중", desc: "고위험(RED) 신호 시 자동 실행 중단" },
  { value: "STRICT", label: "엄격", desc: "중위험(YELLOW) 이상에서 자동 실행 중단" },
  {
    value: "TACTICAL",
    label: "전술 연동",
    desc: "전술 배분이 방어 국면이면 이번 매수 보류(현금 보관 → 다음 매수일에 함께 매수) · 전술 배분을 켠 포트폴리오만",
  },
];

export const TAX_IMPACT_GATE_OPTIONS: { value: TaxImpactGateMode; label: string; desc: string }[] =
  [
    { value: "DISABLED", label: "끄기", desc: "세금영향과 무관하게 자동 실행" },
    {
      value: "ENABLED",
      label: "켜기",
      desc: "매도로 인한 추정 양도세가 상한을 넘으면 자동 실행 보류",
    },
  ];

/** 정기 적립식 자동매수(DCA) 빠른 설정의 고정 드리프트 임계값 — 사실상 0에 가까운 값으로,
 * 스케줄일에 예수금이 조금이라도 쌓여 있으면 거의 항상 목표 비중대로 매수되게 한다.
 * 사용자에게는 노출하지 않고 내부적으로만 사용 (AlertQuickDcaSection.tsx 참고). */
export const DCA_AUTO_BUY_THRESHOLD_PCT = 0.5;

/**
 * 대기 플랜 leg 상태 라벨 — 백엔드 `RebalancingPlanLeg.status`
 * (PENDING | EXECUTED | CANCELED | REJECTED | EXPIRED | FAILED) 전부를 덮어 영문 코드가 노출되지 않게 한다.
 * 이력 탭과 이메일·푸시 승인 페이지가 공유.
 */
export const PLAN_LEG_STATUS_LABEL: Record<string, string> = {
  PENDING: "대기 중",
  WAITING_FX: "환전 대기",
  // 운영에서 승인만 기록된 키움 leg — 로컬 PC 서버가 장중에 실행(plans/174 A)
  APPROVED: "승인됨 · 로컬 실행 대기",
  EXECUTED: "실행됨",
  CANCELED: "취소됨",
  REJECTED: "거부됨",
  EXPIRED: "만료됨",
  FAILED: "실패",
};

/** 진단 탭 카드 앵커 — 요약 칩(`DiagnosisSummaryStrip`)이 스크롤해 가는 곳(plans/137 C3) */
export const DIAGNOSIS_ANCHORS = {
  drift: "diagnosis-drift",
  market: "diagnosis-market",
  risk: "diagnosis-risk",
} as const;
