import { DIP_BUY_INDEX_LABEL, type DipBuyIndex } from "@/api/dipBuy";
import { TOUCH_TARGET_MIN } from "@/constants/uiSizes";
import { fmtDrawdown } from "./dipBuyFormat";

/** 규칙이 없는 지수 — 지금 낙폭과 "규칙 추가" */
export default function DipBuyEmptyIndex({
  index,
  drawdownPct,
  canAdd,
  onAdd,
}: {
  index: DipBuyIndex;
  drawdownPct: number | null;
  canAdd: boolean;
  onAdd: () => void;
}) {
  return (
    <section className="rounded-xl border border-dashed border-gray-300 dark:border-gray-600 p-4 space-y-2">
      <div className="min-w-0">
        <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-200 break-keep">
          {DIP_BUY_INDEX_LABEL[index]}
          <span className="ml-2 text-xs font-normal text-gray-400">규칙 없음</span>
        </h3>
        <p className="text-xs text-gray-500 dark:text-gray-400">
          52주 고점 대비{" "}
          <span className="font-medium text-blue-600 dark:text-blue-400">
            {fmtDrawdown(drawdownPct)}
          </span>
        </p>
      </div>
      {canAdd ? (
        <button
          type="button"
          onClick={onAdd}
          aria-label={`${DIP_BUY_INDEX_LABEL[index]} 규칙 추가`}
          className={`${TOUCH_TARGET_MIN} w-full rounded-lg text-sm text-blue-600 dark:text-blue-400 hover:bg-gray-50 dark:hover:bg-gray-800`}
        >
          규칙 추가
        </button>
      ) : (
        <p className="text-xs text-gray-500 dark:text-gray-400">
          여윳돈을 먼저 정하면 규칙을 추가할 수 있어요.
        </p>
      )}
    </section>
  );
}
