import { FORM_LABEL, INPUT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_COMPACT_MOBILE_ONLY } from "@/constants/uiSizes";
import { MAX_TRADE_FEE_PCT, type TradeFeeRegion } from "@/utils/tradeFee";

interface Props {
  /** 종목을 고르기 전이면 null — 국내·해외 어느 요율인지 모른다 */
  region: TradeFeeRegion | null;
  ratePct: string;
  onRateChange: (value: string) => void;
  fee: string;
  onFeeChange: (value: string) => void;
  /** 요율로 계산한 금액과 다른 값이 적혀 있을 때만 */
  onRecalculate?: () => void;
}

/** 매매 기록 창의 수수료 칸 — 요율(%)을 적으면 금액을 채운다. grid 안에 두 칸 + 안내로 놓인다 */
export default function TradeFeeField({
  region,
  ratePct,
  onRateChange,
  fee,
  onFeeChange,
  onRecalculate,
}: Props) {
  return (
    <>
      <div>
        <label htmlFor="trade-fee-rate" className={FORM_LABEL}>
          수수료율 (%)
        </label>
        <input
          id="trade-fee-rate"
          type="number"
          inputMode="decimal"
          min="0"
          max={MAX_TRADE_FEE_PCT}
          step="any"
          placeholder={region ? "예: 0.015" : "종목 선택 후 입력"}
          disabled={!region}
          value={ratePct}
          onChange={(e) => onRateChange(e.target.value)}
          className={`${INPUT_SM} w-full`}
        />
      </div>
      <div>
        <label htmlFor="trade-fee" className={FORM_LABEL}>
          수수료 (원, 선택)
        </label>
        <input
          id="trade-fee"
          type="number"
          inputMode="decimal"
          min="0"
          step="any"
          value={fee}
          onChange={(e) => onFeeChange(e.target.value)}
          className={`${INPUT_SM} w-full`}
        />
        {onRecalculate && (
          <button
            type="button"
            onClick={onRecalculate}
            className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} mt-1 text-xs text-blue-600 dark:text-blue-400`}
          >
            요율로 다시 계산
          </button>
        )}
      </div>
      {region && (
        <p className="col-span-2 text-xs text-gray-500 dark:text-gray-400">
          요율은 저장할 때 이 계좌의 {region === "DOMESTIC" ? "국내" : "해외"} 주식 요율로
          기억합니다. 증권거래세는 자동으로 더하지 않으니 필요하면 금액을 고쳐주세요.
        </p>
      )}
    </>
  );
}
