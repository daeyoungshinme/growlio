import { fmtKrw, fmtUsd } from "@/utils/format";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";

interface Props {
  /** 반영 전 예수금 — `currency` 단위 */
  deposit: number;
  /** 반영할 금액(절댓값) — `currency` 단위. 출금 방향은 `txType`이 WITHDRAWAL */
  amount: number;
  txType: string;
  /** 달러면 달러 예수금(`deposit_usd`)에 반영한다 — 해외 매매 */
  currency?: "KRW" | "USD";
  onApply: (next: number) => void;
  onSkip: () => void;
  className?: string;
}

// 거래 저장 후 "예수금에 반영할까요?" 확인 팝업
export default function DepositReflectPrompt({
  deposit,
  amount,
  txType,
  currency = "KRW",
  onApply,
  onSkip,
  className = "mx-6 mb-1 rounded-lg p-3",
}: Props) {
  const usd = currency === "USD";
  const raw = Math.max(0, deposit + (txType === "WITHDRAWAL" ? -amount : amount));
  // 달러는 센트까지 — 부동소수 오차가 그대로 저장되지 않게
  const next = usd ? Math.round(raw * 100) / 100 : raw;
  const fmt = usd ? fmtUsd : fmtKrw;

  return (
    <div
      className={`bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 ${className}`}
    >
      <p className="text-xs font-medium text-blue-800 dark:text-blue-300 mb-1">
        {usd ? "달러 예수금에 반영할까요?" : "예수금에 반영할까요?"}
      </p>
      <p className="text-xs text-blue-600 dark:text-blue-400 mb-2">
        {fmt(deposit)}
        {" → "}
        {fmt(next)}
        {" ("}
        {txType === "WITHDRAWAL" ? "-" : "+"}
        {fmt(amount)}
        {")"}
      </p>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => onApply(next)}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} px-3 bg-blue-600 text-white text-xs rounded-lg hover:bg-blue-700 transition-colors`}
        >
          반영
        </button>
        <button
          type="button"
          onClick={onSkip}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} px-3 text-gray-500 dark:text-gray-400 text-xs rounded-lg hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors`}
        >
          건너뜀
        </button>
      </div>
    </div>
  );
}
