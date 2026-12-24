import { Link } from "react-router-dom";
import { OrderResultList } from "@/components/rebalancing/OrderResultList";
import type { ExecutionResult } from "@/api/rebalancing";
import { TOUCH_TARGET_MIN } from "@/constants/uiSizes";

interface Props {
  results: ExecutionResult[];
  historyUrl: string;
  syncing: boolean;
  onSync: () => void;
  onClose: () => void;
}

/** 직접 주문 결과 화면 — 접수 결과 목록 + 계좌 갱신 안내 */
export default function DirectOrderResult({
  results,
  historyUrl,
  syncing,
  onSync,
  onClose,
}: Props) {
  return (
    <div className="space-y-3">
      <OrderResultList results={results} />
      <p className="text-xs text-gray-500 dark:text-gray-400">
        보유 종목·예수금은 계좌를 갱신해야 반영됩니다. 접수된 주문은{" "}
        <Link
          to={historyUrl}
          onClick={onClose}
          className="text-blue-600 dark:text-blue-400 underline"
        >
          리밸런싱 › 이력
        </Link>
        에서도 볼 수 있어요.
      </p>
      <button
        type="button"
        onClick={onSync}
        disabled={syncing}
        className={`${TOUCH_TARGET_MIN} w-full px-4 py-2 rounded-lg text-sm font-medium border border-gray-200 dark:border-gray-700 text-gray-700 dark:text-gray-300 disabled:opacity-50`}
      >
        {syncing ? "계좌 갱신 중..." : "지금 계좌 갱신"}
      </button>
    </div>
  );
}
