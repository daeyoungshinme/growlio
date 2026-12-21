import type { PurchaseSource } from "@/api/trades";

const LABEL: Record<PurchaseSource, string> = {
  MANUAL: "기록",
  ESTIMATED: "추정",
  MIXED: "일부 추정",
};

/** 사용자가 기록·확정한 값인지, 스냅샷으로 계산한 추정인지 */
export default function SourceBadge({ source }: { source: PurchaseSource }) {
  return (
    <span
      className={`px-1.5 py-0.5 rounded-sm text-xs ${
        source === "MANUAL"
          ? "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300"
          : "bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-300"
      }`}
    >
      {LABEL[source]}
    </span>
  );
}
