import { FORM_LABEL, INPUT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_COMPACT_MOBILE_ONLY } from "@/constants/uiSizes";
import type { SellTaxRate } from "@/hooks/useSellTaxRate";
import { fmtKrwPrice } from "@/utils/format";
import {
  MAX_TRADE_FEE_PCT,
  calcSellTax,
  calcTradeFee,
  feePctFromTotal,
  type TradeFeeRegion,
} from "@/utils/tradeFee";

interface Props {
  /** 종목을 고르기 전이면 null — 국내·해외 어느 요율인지 모른다 */
  region: TradeFeeRegion | null;
  qty: number;
  priceKrw: number;
  ratePct: string;
  onRateChange: (value: string) => void;
  /** 적은 금액에 맞춰 구한 요율 — 금액은 그대로 둔다 */
  onRateFit: (value: string) => void;
  taxRate: SellTaxRate;
  taxIncluded: boolean;
  onTaxIncludedChange: (value: boolean) => void;
  fee: string;
  autoFee: number | null;
  onFeeChange: (value: string) => void;
  onRecalculate: () => void;
}

const LINK = `${TOUCH_TARGET_COMPACT_MOBILE_ONLY} text-xs text-blue-600 dark:text-blue-400`;

/** 매매 기록 창의 수수료·세금 칸 — 요율(%)을 적으면 금액을 채우고, 국내 매도는 증권거래세를 더한다. grid 안에 놓인다 */
export default function TradeFeeField({
  region,
  qty,
  priceKrw,
  ratePct,
  onRateChange,
  onRateFit,
  taxRate,
  taxIncluded,
  onTaxIncludedChange,
  fee,
  autoFee,
  onFeeChange,
  onRecalculate,
}: Props) {
  const amount = qty > 0 && priceKrw > 0 ? qty * priceKrw : 0;
  const tax = taxIncluded ? (calcSellTax(qty, priceKrw, taxRate.rateBp) ?? 0) : 0;
  const commission = calcTradeFee(qty, priceKrw, ratePct === "" ? null : Number(ratePct));
  const typed = fee !== "" && fee !== String(autoFee ?? "");
  const taxKnown = taxRate.status === "ready" || taxRate.status === "off";
  const canFit = !!region && typed && amount > 0 && taxKnown;
  const fitted = canFit ? feePctFromTotal(Number(fee), tax, amount) : null;
  const taxPct = (taxRate.rateBp / 100).toFixed(2);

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
          수수료·세금 (원, 선택)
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
      </div>
      {region && (
        <div className="col-span-2 space-y-1 text-xs text-gray-500 dark:text-gray-400">
          {taxRate.status === "ready" && taxRate.rateBp > 0 && (
            <label
              className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} inline-flex justify-start! gap-2 text-sm text-gray-700 dark:text-gray-300`}
            >
              <input
                type="checkbox"
                checked={taxIncluded}
                onChange={(e) => onTaxIncludedChange(e.target.checked)}
              />
              증권거래세 {taxPct}% 포함 (ETF·ETN은 제외)
            </label>
          )}
          {taxRate.status === "loading" && <p>증권거래세율을 확인하는 중...</p>}
          {taxRate.status === "error" && (
            <p role="status">
              증권거래세율을 불러오지 못해 자동으로 계산하지 못했습니다. 금액을 직접 적거나{" "}
              <button type="button" onClick={taxRate.retry} className={LINK}>
                다시 시도
              </button>
            </p>
          )}
          {taxRate.status === "unsupported" && (
            <p role="status">
              이 날짜의 증권거래세율은 알 수 없어 자동으로 계산하지 않습니다. 금액을 직접
              적어주세요.
            </p>
          )}
          {autoFee !== null && !typed && fee !== "" && (
            <p>
              {commission !== null && `수수료 ${fmtKrwPrice(commission)}`}
              {commission !== null && tax > 0 && " + "}
              {tax > 0 && `거래세 ${fmtKrwPrice(tax)}`}
              {commission === null && " — 수수료율을 적으면 수수료도 더합니다"}
            </p>
          )}
          {autoFee !== null && fee !== String(autoFee) && (
            <button type="button" onClick={onRecalculate} className={`${LINK} mr-3`}>
              요율로 다시 계산
            </button>
          )}
          {fitted !== null && String(fitted) !== ratePct && (
            <button type="button" onClick={() => onRateFit(String(fitted))} className={LINK}>
              이 금액으로 요율 맞추기
            </button>
          )}
          {canFit && Number(fee) < tax && (
            <p role="status">
              적은 금액이 증권거래세({fmtKrwPrice(tax)})보다 적습니다. 실제로 빠진 금액을
              확인해주세요.
            </p>
          )}
          <p>
            실제로 빠진 금액을 적고 요율을 맞출 수 있어요. 요율은 저장할 때 이 계좌의{" "}
            {region === "DOMESTIC" ? "국내" : "해외"} 주식 요율로 기억합니다.
          </p>
        </div>
      )}
    </>
  );
}
