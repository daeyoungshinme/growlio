import { TOUCH_TARGET_COMPACT_MOBILE_ONLY, TOUCH_TARGET_MIN } from "@/constants/uiSizes";
import type { Agg, HoldingOrderActions } from "./holdings";

interface Props {
  agg: Agg;
  onOrder: HoldingOrderActions["onOrder"];
  /** 데스크톱 표 칸 — 작은 버튼 두 개 */
  compact?: boolean;
  className?: string;
}

/** 보유 종목 행의 매수·매도 버튼(plans/208) — 누르면 그 종목으로 주문 창을 연다 */
export default function HoldingOrderButtons({ agg, onOrder, compact, className = "" }: Props) {
  const size = compact
    ? `${TOUCH_TARGET_COMPACT_MOBILE_ONLY} px-2.5 py-1 text-xs`
    : `${TOUCH_TARGET_MIN} flex-1 px-3 py-2 text-sm`;
  return (
    <div className={`flex gap-1.5 ${compact ? "justify-end" : ""} ${className}`}>
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          onOrder(agg, "BUY");
        }}
        aria-label={`${agg.name} 매수`}
        className={`${size} rounded-lg border border-red-300 dark:border-red-800 text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950 transition-colors`}
      >
        매수
      </button>
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          onOrder(agg, "SELL");
        }}
        aria-label={`${agg.name} 매도`}
        className={`${size} rounded-lg border border-blue-300 dark:border-blue-800 text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950 transition-colors`}
      >
        매도
      </button>
    </div>
  );
}
