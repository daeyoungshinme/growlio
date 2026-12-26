import { Settings2 } from "lucide-react";
import type { DCASettings } from "@/api/invest";
import { TOUCH_HEIGHT_MIN, TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { fmtKrw } from "@/utils/format";

/**
 * 계획 › 적립 계획 탭의 "적립 계획 설정" 요약 — 핵심 4칸과 버튼 하나(plans/267 B1·B2).
 * 투자 시작일·시작시점 자산·은퇴 목표시점은 편집 모달에서만 본다(은퇴 시점은 은퇴 카드·홈 칩에도 있다)
 */
export default function DcaSettingsSummaryCard({
  settings: s,
  annualDepositGoal,
  showNotConfigured,
  onOpenWizard,
  onOpenEdit,
}: {
  settings: DCASettings | undefined;
  annualDepositGoal: number | null;
  /** 분석 응답은 왔지만 필수 설정이 비어 있을 때 — "설정 편집"이 마법사를 연다 */
  showNotConfigured: boolean;
  onOpenWizard: () => void;
  onOpenEdit: () => void;
}) {
  const stats = [
    {
      label: "월 적립액",
      value: s?.monthly_deposit_amount ? fmtKrw(s.monthly_deposit_amount) : null,
    },
    {
      label: "목표 연수익률",
      value: s?.goal_annual_return_pct ? `${s.goal_annual_return_pct}%` : null,
    },
    { label: "목표 금액", value: s?.goal_amount ? fmtKrw(s.goal_amount) : null },
    { label: "연간 입금 목표", value: annualDepositGoal ? fmtKrw(annualDepositGoal) : null },
  ];
  return (
    <div className="card">
      <div className="flex flex-wrap items-start justify-between gap-y-2 mb-3">
        <h2 className="shrink-0 text-sm font-semibold text-gray-500 dark:text-gray-400 uppercase tracking-wide whitespace-nowrap">
          적립 계획 설정
        </h2>
        <button
          onClick={showNotConfigured ? onOpenWizard : onOpenEdit}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} shrink-0 gap-2 px-4 py-2 text-sm font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-700 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors`}
        >
          <Settings2 size={15} />
          설정 편집
        </button>
      </div>
      <div className="grid gap-4 grid-cols-2 sm:grid-cols-4">
        {stats.map((stat) => (
          <div key={stat.label}>
            <p className="text-xs text-gray-500 dark:text-gray-400">{stat.label}</p>
            <p className="text-base font-bold text-gray-900 dark:text-gray-50 mt-0.5">
              {stat.value ?? <span className="text-gray-400 dark:text-gray-500">미설정</span>}
            </p>
          </div>
        ))}
      </div>
      {showNotConfigured && (
        <div className="mt-4 p-3 bg-yellow-50 dark:bg-yellow-950 rounded-lg text-sm text-yellow-800 dark:text-yellow-400">
          월 적립액, 목표 수익률, 목표 금액, 투자 시작일을 모두 설정해야 분석을 볼 수 있습니다.{" "}
          <button onClick={onOpenWizard} className={`underline font-medium ${TOUCH_HEIGHT_MIN}`}>
            지금 설정하기
          </button>
        </div>
      )}
    </div>
  );
}
