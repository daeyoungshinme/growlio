import { useState } from "react";
import type { DCAProjectionPoint, YearlyAchievement } from "@/api/invest";
import CollapsibleSection from "@/components/common/CollapsibleSection";
import SegmentedControl from "@/components/common/SegmentedControl";
import { useCollapsible } from "@/hooks/useCollapsible";
import { localMonth } from "@/utils/format";
import AchievementTable, { type AchievementRow } from "./AchievementTable";

const PERIODS = ["연별", "월별"] as const;
type Period = (typeof PERIODS)[number];
/** 월별은 최근 24개월만 */
const MONTHLY_ROWS = 24;

function yearlyRows(data: readonly YearlyAchievement[]): AchievementRow[] {
  return data
    .filter((d) => d.has_data)
    .map((d) => ({
      key: String(d.year),
      label: `${d.year}년`,
      projected: d.projected_year_end_krw,
      actual: d.actual_year_end_krw,
      achievementPct: d.achievement_pct,
    }));
}

function monthlyRows(points: readonly DCAProjectionPoint[], today: string): AchievementRow[] {
  return points
    .filter((d) => d.month <= today && d.has_data)
    .slice(-MONTHLY_ROWS)
    .map((d) => ({
      key: d.month,
      label: d.month,
      projected: d.projected_krw,
      actual: d.actual_krw,
      achievementPct: d.achievement_pct,
    }));
}

/**
 * 계획 대비 달성률 — 예전 연별 표(늘 보임)·월별 표(접힘) 둘을 연별/월별 전환 하나로(plans/267 B3).
 * 차트가 같은 비교를 그림으로 보여 주므로 기본 접힘
 */
export default function AchievementSection({
  yearly,
  points,
}: {
  yearly: readonly YearlyAchievement[];
  points: readonly DCAProjectionPoint[];
}) {
  const [open, toggle] = useCollapsible(false, "growlio:invest:achievementOpen");
  const [period, setPeriod] = useState<Period>("연별");
  const today = localMonth();
  const monthly = monthlyRows(points, today);
  const latest = monthly[monthly.length - 1];

  return (
    <CollapsibleSection
      isOpen={open}
      onToggle={toggle}
      label="계획 대비 달성률"
      collapsedHint={
        latest
          ? `최근 달(${latest.label}) 달성률 ${latest.achievementPct !== null ? `${latest.achievementPct.toFixed(1)}%` : "—"}`
          : undefined
      }
    >
      {/* 계획 탭(pill) 아래 카드 안의 2개 택일 — 탭 대신 segmented(plans/269 A2) */}
      <div className="mb-3">
        <SegmentedControl
          ariaLabel="달성률 기간"
          stretch
          options={PERIODS.map((p) => ({ value: p, label: p }))}
          value={period}
          onChange={setPeriod}
        />
      </div>
      {period === "연별" ? (
        <AchievementTable
          title="연말 기준"
          subtitle="이론값(복리 계획 곡선) 대비 실제 자산 비율입니다"
          emptyTitle="스냅샷 데이터가 없습니다."
          projectedLabel="이론 연말값"
          actualLabel="실제 연말값"
          rows={yearlyRows(yearly)}
        />
      ) : (
        <AchievementTable
          title={`최근 ${MONTHLY_ROWS}개월`}
          subtitle="이론값(복리 계획 곡선) 대비 실제 자산 비율입니다"
          emptyTitle="스냅샷 데이터가 없습니다."
          projectedLabel="이론값"
          actualLabel="실제값"
          rows={monthly}
          scrollable
        />
      )}
    </CollapsibleSection>
  );
}
