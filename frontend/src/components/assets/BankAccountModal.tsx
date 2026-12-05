import { useId } from "react";
import type { AssetAccount, AssetAccountCreate } from "@/api/assets";
import { ACCOUNT_TAX_TYPE_LABELS, INVESTMENT_HORIZON_LABELS } from "@/api/assets";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import AmountUnitButtons from "@/components/common/AmountUnitButtons";
import { useCurrencyInput } from "@/hooks/useCurrencyInput";
import { useForm } from "@/hooks/useForm";
import { fmtFxRate, fmtKrw, fmtKrwPreview } from "@/utils/format";
import { FORM_LABEL, INPUT_SM, TEXTAREA_SM } from "@/constants/inputStyles";

interface Props {
  initialAccount?: AssetAccount;
  onClose: () => void;
  onSubmit: (data: AssetAccountCreate) => void;
  isLoading: boolean;
}

export default function BankAccountModal({ initialAccount, onClose, onSubmit, isLoading }: Props) {
  const formId = useId();
  const isEdit = !!initialAccount;

  const { form, set } = useForm<AssetAccountCreate>({
    name: initialAccount?.name ?? "",
    institution: initialAccount?.institution ?? "",
    asset_type: initialAccount?.asset_type ?? "BANK_ACCOUNT",
    notes: initialAccount?.notes ?? "",
    include_in_total: initialAccount?.include_in_total ?? true,
    tax_type: initialAccount?.tax_type ?? "GENERAL",
    investment_horizon: initialAccount?.investment_horizon ?? undefined,
  });

  const {
    depositKrw,
    depositUsd,
    usdRate,
    usdAsKrw,
    totalKrw,
    usdPending,
    krwChanged,
    usdChanged,
    setDepositKrw,
    setDepositUsd,
  } = useCurrencyInput(
    initialAccount?.deposit_krw ?? initialAccount?.manual_amount ?? undefined,
    initialAccount?.deposit_usd ?? undefined,
  );

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSubmit({
      name: form.name,
      institution: form.institution || (initialAccount ? null : undefined),
      asset_type: form.asset_type,
      data_source: "MANUAL",
      // 수정은 잔액을 바꿨을 때만 보낸다(plans/178 A2). 바꿨으면 원화·달러·합계를 함께 — 예수금 없이 manual_amount만
      // 있던 옛 계좌는 원화 칸이 manual_amount로 채워져 있어 하나만 보내면 나머지가 0으로 계산된다
      ...(!isEdit || krwChanged || usdChanged
        ? {
            deposit_krw: depositKrw ?? 0,
            deposit_usd: depositUsd ?? 0,
            manual_amount: totalKrw > 0 ? totalKrw : undefined,
          }
        : {}),
      notes: form.notes || (initialAccount ? null : undefined),
      include_in_total: form.include_in_total,
      tax_type: form.tax_type,
      investment_horizon: form.investment_horizon ?? null,
    });
  };

  return (
    <Modal
      onClose={onClose}
      title={isEdit ? "은행계좌 수정" : "은행계좌 추가"}
      size="md"
      closeOnBackdrop
    >
      <ModalBody>
        <form id={formId} onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="bank-name" className={FORM_LABEL}>
              계좌 별칭 *
            </label>
            <input
              id="bank-name"
              type="text"
              required
              value={form.name}
              onChange={(e) => set("name", e.target.value)}
              placeholder="예: 국민은행 주계좌"
              className={`w-full ${INPUT_SM}`}
            />
          </div>
          <div>
            <label htmlFor="bank-institution" className={FORM_LABEL}>
              은행명
            </label>
            <input
              id="bank-institution"
              type="text"
              value={form.institution ?? ""}
              onChange={(e) => set("institution", e.target.value)}
              placeholder="예: 국민은행"
              className={`w-full ${INPUT_SM}`}
            />
          </div>
          {!isEdit && (
            <div>
              <label htmlFor="bank-asset-type" className={FORM_LABEL}>
                계좌 종류
              </label>
              <select
                id="bank-asset-type"
                value={form.asset_type}
                onChange={(e) => set("asset_type", e.target.value)}
                className={`w-full ${INPUT_SM}`}
              >
                <option value="BANK_ACCOUNT">입출금</option>
                <option value="DEPOSIT">예·적금</option>
                <option value="CASH_OTHER">현금/기타</option>
              </select>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="bank-tax-type" className={FORM_LABEL}>
                세제 유형
              </label>
              <select
                id="bank-tax-type"
                value={form.tax_type ?? "GENERAL"}
                onChange={(e) => set("tax_type", e.target.value as AssetAccountCreate["tax_type"])}
                className={`w-full ${INPUT_SM}`}
              >
                {Object.entries(ACCOUNT_TAX_TYPE_LABELS).map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="bank-horizon" className={FORM_LABEL}>
                투자 기간
              </label>
              <select
                id="bank-horizon"
                value={form.investment_horizon ?? ""}
                onChange={(e) =>
                  set(
                    "investment_horizon",
                    (e.target.value || undefined) as AssetAccountCreate["investment_horizon"],
                  )
                }
                className={`w-full ${INPUT_SM}`}
              >
                <option value="">미지정</option>
                {Object.entries(INVESTMENT_HORIZON_LABELS).map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="space-y-2" role="group" aria-labelledby={`${formId}-balance`}>
            <p
              id={`${formId}-balance`}
              className="block text-sm font-medium text-gray-700 dark:text-gray-300"
            >
              잔액
            </p>
            <div className="flex items-center gap-2">
              <span className="text-sm text-gray-500 dark:text-gray-400 w-8 shrink-0">₩</span>
              <input
                type="number"
                inputMode="decimal"
                aria-label="잔액 (원)"
                value={depositKrw ?? ""}
                onChange={(e) =>
                  setDepositKrw(e.target.value === "" ? undefined : Number(e.target.value))
                }
                placeholder="0"
                min="0"
                className={`flex-1 ${INPUT_SM}`}
              />
            </div>
            {(depositKrw ?? 0) > 0 && (
              <p className="text-xs font-medium text-blue-600 dark:text-blue-400 pl-10">
                {fmtKrwPreview(depositKrw ?? 0)}
              </p>
            )}
            <AmountUnitButtons
              onAdd={(delta) => setDepositKrw((depositKrw ?? 0) + delta)}
              className="pl-10"
            />
            <div className="flex items-center gap-2">
              <span className="text-sm text-gray-500 dark:text-gray-400 w-8 shrink-0">$</span>
              <input
                type="number"
                inputMode="decimal"
                aria-label="잔액 (USD)"
                value={depositUsd ?? ""}
                onChange={(e) =>
                  setDepositUsd(e.target.value === "" ? undefined : Number(e.target.value))
                }
                placeholder="0"
                min="0"
                step="0.01"
                className={`flex-1 ${INPUT_SM}`}
              />
            </div>
            {(depositUsd ?? 0) > 0 && (
              <p className="text-xs text-gray-500 dark:text-gray-400 pl-10">
                {usdRate == null
                  ? "환율 정보를 불러오는 중..."
                  : `≈ ${fmtKrw(usdAsKrw)} (환율 ${fmtFxRate(usdRate)}/USD)`}
              </p>
            )}
            {((depositKrw ?? 0) > 0 || (depositUsd ?? 0) > 0) && (
              <p className="text-xs font-medium text-gray-700 dark:text-gray-300 pl-10">
                합계: {fmtKrw(totalKrw)}
              </p>
            )}
          </div>
          <div>
            <label htmlFor="bank-notes" className={FORM_LABEL}>
              메모
            </label>
            <textarea
              id="bank-notes"
              value={form.notes ?? ""}
              onChange={(e) => set("notes", e.target.value)}
              placeholder="선택 입력"
              rows={2}
              className={`w-full ${TEXTAREA_SM}`}
            />
          </div>
          <div className="flex items-center gap-2">
            <input
              type="checkbox"
              id="bank-include-in-total"
              checked={form.include_in_total}
              onChange={(e) => set("include_in_total", e.target.checked)}
              className="w-4 h-4 text-blue-600"
            />
            <label
              htmlFor="bank-include-in-total"
              className="text-sm text-gray-700 dark:text-gray-300"
            >
              전체 자산 합계에 포함
            </label>
          </div>
        </form>
      </ModalBody>
      <ModalFooter>
        <button
          type="button"
          onClick={onClose}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 px-4 py-2 text-sm border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors`}
        >
          취소
        </button>
        <button
          type="submit"
          form={formId}
          disabled={isLoading || usdPending}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 px-5 py-2 bg-blue-600 text-white text-sm font-medium rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors`}
        >
          {isLoading ? "저장 중..." : isEdit ? "저장" : "추가"}
        </button>
      </ModalFooter>
    </Modal>
  );
}
