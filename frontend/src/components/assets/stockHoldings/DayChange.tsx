import { fmtPct } from "@/utils/format";
import { pnlColor } from "@/utils/colors";

/** 종목 전일 대비 등락률(plans/200) — 못 받은 종목(undefined)은 그리지 않는다. 해외는 현지 통화 기준 */
export default function DayChange({
  pct,
  className = "",
}: {
  pct: number | undefined;
  className?: string;
}) {
  if (pct == null) return null;
  return (
    <span
      title="전일 대비 등락률(해외는 현지 통화 기준)"
      className={`tabular-nums ${pct === 0 ? "text-gray-400 dark:text-gray-500" : pnlColor(pct)} ${className}`}
    >
      <span className="text-gray-400 dark:text-gray-500 font-normal">전일 </span>
      {fmtPct(pct)}
    </span>
  );
}
