import { TrendingDown, TrendingUp } from "lucide-react";
import type { GoalTimeline } from "@/api/invest";
import { fmtMonth } from "@/utils/format";

interface Props {
  timeline: GoalTimeline;
}

/** 목표 달성 전망 — "앞당기려면"은 목표 시나리오 카드로 옮겼다(plans/267 A2) */
export default function GoalTimelineCard({ timeline }: Props) {
  const {
    expected_goal_date,
    actual_expected_goal_date,
    current_progress_pct,
    on_track,
    lead_lag_months,
  } = timeline;

  // 앞섬/뒤처짐은 손익이 아니라 계획 대비 진척이라 에메랄드/앰버 (docs/plans/67).
  // 예전엔 "계획 대비"(개월)와 "상태"(달성 중/미달) 두 칸이 같은 판정을 반복했다 — 한 칸으로 합침(P1-15)
  const leadLagLabel = () => {
    if (lead_lag_months === null || lead_lag_months === undefined) {
      if (on_track === null) return null;
      return on_track ? (
        <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
          <TrendingUp size={14} /> 계획 달성 중
        </span>
      ) : (
        <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400">
          <TrendingDown size={14} /> 계획 미달
        </span>
      );
    }
    if (lead_lag_months > 0)
      return (
        <span className="flex flex-col gap-0.5">
          <span className="text-emerald-600 dark:text-emerald-400 flex items-center gap-1">
            <TrendingUp size={14} />
            {lead_lag_months}개월 앞서고 있음
          </span>
          {actual_expected_goal_date && (
            <span className="text-xs text-gray-500 dark:text-gray-400">
              {fmtMonth(actual_expected_goal_date)} 달성 예상
            </span>
          )}
        </span>
      );
    if (lead_lag_months < 0)
      return (
        <span className="flex flex-col gap-0.5">
          <span className="text-amber-600 dark:text-amber-400 flex items-center gap-1">
            <TrendingDown size={14} />
            {Math.abs(lead_lag_months)}개월 뒤처지고 있음
          </span>
          {actual_expected_goal_date && (
            <span className="text-xs text-gray-500 dark:text-gray-400">
              {fmtMonth(actual_expected_goal_date)} 달성 예상
            </span>
          )}
        </span>
      );
    return <span className="text-gray-500 dark:text-gray-400">계획과 정확히 일치</span>;
  };

  return (
    <div>
      <h3 className="text-base font-semibold text-gray-900 dark:text-gray-50 mb-1">
        목표 달성 전망
      </h3>
      <p className="text-xs text-gray-500 dark:text-gray-400 mb-3">
        부동산 등 실물자산은 제외, 투자자산 기준
      </p>
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        <div>
          <p className="text-xs text-gray-500 dark:text-gray-400 mb-1">현재 진행률</p>
          <p className="text-xl font-bold text-gray-900 dark:text-gray-50">
            {current_progress_pct !== null ? `${current_progress_pct.toFixed(1)}%` : "—"}
          </p>
        </div>
        <div>
          <p className="text-xs text-gray-500 dark:text-gray-400 mb-1">계획 기준 달성 예상</p>
          <p className="text-xl font-bold text-gray-900 dark:text-gray-50">
            {expected_goal_date ? fmtMonth(expected_goal_date) : "—"}
          </p>
        </div>
        <div className="col-span-2 sm:col-span-1">
          <p className="text-xs text-gray-500 dark:text-gray-400 mb-1">계획 대비</p>
          <p className="text-sm font-medium mt-1">{leadLagLabel() ?? "—"}</p>
        </div>
      </div>

      {current_progress_pct !== null && (
        <div className="mt-4">
          <div className="flex justify-between text-xs text-gray-500 dark:text-gray-400 mb-1">
            <span>0%</span>
            <span>100%</span>
          </div>
          <div className="h-2 bg-gray-100 dark:bg-gray-800 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all ${
                on_track === true
                  ? "bg-emerald-500"
                  : on_track === false
                    ? "bg-amber-500"
                    : "bg-gray-400 dark:bg-gray-600"
              }`}
              style={{ width: `${Math.min(current_progress_pct, 100)}%` }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
