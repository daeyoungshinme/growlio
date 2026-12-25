import { useId, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useAccountPositions } from "@/hooks/useAccountPositions";
import type { AssetAccount } from "@/api/assets";
import {
  createTransaction,
  updateTransaction,
  type Transaction,
  type TransactionCreate,
  type TransactionUpdate,
} from "@/api/transactions";
import { useForm } from "@/hooks/useForm";
import { useUsdAmountInput } from "@/hooks/useUsdAmountInput";
import { formatUsdAsKrw, fmtKrwPreview, localToday } from "@/utils/format";
import { invalidateTransactionData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";
import { TX_LABELS, TX_TYPES, CURRENCY_OPTIONS } from "@/constants/transaction";
import { INPUT_MD, LABEL_MD } from "@/constants/inputStyles";
import AmountUnitButtons from "@/components/common/AmountUnitButtons";
import FormInput from "@/components/common/FormInput";
import { TickerSearchField } from "./TickerSearchField";
import { extractErrorMessage } from "@/utils/error";
import { transactionSchema, type TransactionFormData } from "@/schemas/transaction";
import SegmentedControl from "@/components/common/SegmentedControl";
import { depositDeltaAfterEdit } from "@/utils/depositDelta";
import TxImportDuplicateNotice from "./TxImportDuplicateNotice";

// 모듈 로드 시점에 고정하면 자정을 넘긴 세션에서 어제 날짜가 남는다 — 폼을 열 때마다 계산
const makeEmptyForm = (): TransactionCreate => ({
  account_id: "",
  transaction_type: "DEPOSIT",
  amount: 0,
  fee: undefined,
  transaction_date: localToday(),
  ticker: "",
  ticker_name: "",
  notes: "",
});

interface Props {
  accounts: AssetAccount[];
  editingTx: Transaction | null;
  onSuccess: (accId: string, amount: number, txType: string) => void;
  onCancel: () => void;
}

export function TransactionForm({ accounts, editingTx, onSuccess, onCancel }: Props) {
  const uid = useId();
  const qc = useQueryClient();

  const initial: TransactionCreate = editingTx
    ? {
        account_id: editingTx.account_id ?? "",
        transaction_type: editingTx.transaction_type,
        amount: editingTx.amount,
        fee: editingTx.fee ?? undefined,
        transaction_date: editingTx.transaction_date,
        ticker: editingTx.ticker ?? "",
        ticker_name: editingTx.ticker_name ?? "",
        notes: editingTx.notes ?? "",
      }
    : makeEmptyForm();

  const { form, set: setField } = useForm<TransactionCreate>(initial);
  // 종목코드와 표시용 이름은 함께 바꾼다 — 코드만 바꾸면 옛 이름이 다른 종목에 붙는다
  const setTicker = (ticker: string, name = "") => {
    setField("ticker", ticker);
    setField("ticker_name", name);
  };
  const {
    currency,
    amountUsd,
    usdRate,
    switchCurrency,
    changeUsd,
    reset,
    amountUsdField,
    conversionError,
  } = useUsdAmountInput(
    form.amount,
    (krw) => setField("amount", krw),
    editingTx?.transaction_type === "DIVIDEND" ? editingTx.amount_usd : null,
  );
  const [fieldErrors, setFieldErrors] = useState<
    Partial<Record<keyof TransactionFormData, string>>
  >({});
  const accountPositions = useAccountPositions(
    form.account_id ?? "",
    form.transaction_type === "DIVIDEND",
  );

  const createMut = useMutation({
    mutationFn: createTransaction,
    onSuccess: (_, vars) => {
      void invalidateTransactionData(qc);
      toast("추가되었습니다", "success");
      onSuccess(vars.account_id ?? "", vars.amount ?? 0, vars.transaction_type);
    },
    onError: (e) => toast(extractErrorMessage(e, "내역 저장에 실패했습니다"), "error"),
  });

  const updateMut = useMutation({
    mutationFn: ({ id, data }: { id: string; data: TransactionUpdate }) =>
      updateTransaction(id, data),
    onSuccess: (_, vars) => {
      void invalidateTransactionData(qc);
      toast("수정되었습니다", "success");
      // 메모만 고쳐도 전액을 다시 제안하면 예수금에 이중 반영된다 — 달라진 금액만 제안한다
      const delta = depositDeltaAfterEdit(
        editingTx,
        vars.data.amount ?? 0,
        vars.data.transaction_type ?? form.transaction_type,
      );
      onSuccess(editingTx?.account_id ?? "", delta.amount, delta.txType);
    },
    onError: (e) => toast(extractErrorMessage(e, "내역 수정에 실패했습니다"), "error"),
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const usdError = conversionError(form.transaction_type);
    if (usdError) {
      setFieldErrors({ amount: usdError });
      return;
    }
    const result = transactionSchema.safeParse({
      transaction_type: form.transaction_type,
      amount: form.amount,
      transaction_date: form.transaction_date,
      ticker: form.ticker || undefined,
      notes: form.notes || undefined,
    });
    if (!result.success) {
      const errors: Partial<Record<keyof TransactionFormData, string>> = {};
      for (const issue of result.error.issues) {
        const key = issue.path[0] as keyof TransactionFormData;
        if (!errors[key]) errors[key] = issue.message;
      }
      setFieldErrors(errors);
      return;
    }
    setFieldErrors({});
    const amountUsdValue = amountUsdField(form.transaction_type, !!editingTx);
    const payload = {
      ...form,
      account_id: form.account_id || undefined,
      ticker: form.transaction_type === "DIVIDEND" && form.ticker ? form.ticker : undefined,
      ticker_name:
        form.transaction_type === "DIVIDEND" && form.ticker && form.ticker_name
          ? form.ticker_name
          : undefined,
      notes: form.notes || undefined,
    };
    if (editingTx) {
      // 계좌는 수정할 수 없다(입력도 잠겨 있다). 지운 칸은 null로 보내야 서버가 지운다.
      updateMut.mutate({
        id: editingTx.id,
        data: {
          ...payload,
          ...(amountUsdValue !== undefined && { amount_usd: amountUsdValue }),
          account_id: undefined,
          fee: form.fee ?? null,
          ticker: payload.ticker ?? null,
          ticker_name: payload.ticker_name ?? null,
          notes: payload.notes ?? null,
        },
      });
    } else {
      createMut.mutate({ ...payload, amount_usd: amountUsdValue ?? undefined });
    }
  };

  const isPending = editingTx ? updateMut.isPending : createMut.isPending;
  const inputCls = `mt-1 w-full ${INPUT_MD}`;
  const labelCls = LABEL_MD;

  return (
    <>
      <form
        onSubmit={handleSubmit}
        className={`bg-white dark:bg-gray-900 rounded-2xl border p-5 space-y-4 ${editingTx ? "border-amber-200 dark:border-amber-800" : "border-blue-200 dark:border-blue-800"}`}
      >
        <div className="flex gap-2">
          {TX_TYPES.map((t) => (
            <button
              key={t}
              type="button"
              aria-pressed={form.transaction_type === t}
              onClick={() => {
                setField("transaction_type", t);
                setTicker("");
                reset();
              }}
              className={`flex-1 py-3 text-sm font-medium rounded-lg border transition-colors ${
                form.transaction_type === t
                  ? "bg-blue-600 text-white border-blue-600"
                  : "border-gray-200 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-blue-300 dark:hover:border-blue-600"
              }`}
            >
              {TX_LABELS[t]}
            </button>
          ))}
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label htmlFor="txform-account" className={labelCls}>
              계좌 선택
            </label>
            <select
              id="txform-account"
              value={form.account_id}
              disabled={editingTx !== null}
              onChange={(e) => {
                setField("account_id", e.target.value);
                setTicker("");
              }}
              className={inputCls}
            >
              <option value="">계좌 미지정</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </div>
          <FormInput
            id="txform-date"
            label="날짜"
            required
            type="date"
            inputSize="md"
            max={localToday()}
            value={form.transaction_date}
            onChange={(e) => setField("transaction_date", e.target.value)}
            error={fieldErrors.transaction_date}
          />
        </div>
        <TxImportDuplicateNotice
          since={
            accounts.find((a) => a.id === form.account_id && a.tx_import_enabled)?.tx_import_since
          }
          date={form.transaction_date}
        />
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <div className="flex items-center justify-between">
              <label
                htmlFor={
                  currency === "USD" && form.transaction_type === "DIVIDEND"
                    ? `${uid}-amount-usd`
                    : `${uid}-amount`
                }
                className={labelCls}
              >
                금액 *
              </label>
              {form.transaction_type === "DIVIDEND" && (
                <SegmentedControl
                  options={CURRENCY_OPTIONS}
                  value={currency}
                  onChange={switchCurrency}
                  ariaLabel="통화"
                />
              )}
            </div>
            {currency === "USD" && form.transaction_type === "DIVIDEND" ? (
              <div>
                <div className="flex items-center gap-1.5 mt-1">
                  <span className="text-sm text-gray-400 shrink-0">$</span>
                  <input
                    type="number"
                    inputMode="decimal"
                    id={`${uid}-amount-usd`}
                    aria-label="금액 (USD)"
                    value={amountUsd || ""}
                    onChange={(e) => changeUsd(parseFloat(e.target.value) || 0)}
                    placeholder="0.00"
                    step="0.01"
                    min={0}
                    className={inputCls}
                  />
                </div>
                {usdRate && amountUsd > 0 && (
                  <p className="text-xs text-gray-400 text-right mt-0.5">
                    {formatUsdAsKrw(amountUsd, usdRate)}
                  </p>
                )}
                {!usdRate && currency === "USD" && (
                  <p className="text-xs text-amber-500 mt-0.5">환율 정보를 불러오는 중입니다</p>
                )}
              </div>
            ) : (
              <>
                <input
                  id={`${uid}-amount`}
                  type="number"
                  inputMode="decimal"
                  required
                  min={1}
                  value={form.amount || ""}
                  onChange={(e) => setField("amount", Number(e.target.value))}
                  placeholder="예: 500000"
                  className={`${inputCls} mt-1`}
                />
                {form.amount > 0 && (
                  <p className="text-xs font-medium text-blue-600 dark:text-blue-400 mt-1">
                    {fmtKrwPreview(form.amount)}
                  </p>
                )}
                <AmountUnitButtons
                  onAdd={(delta) => setField("amount", (form.amount ?? 0) + delta)}
                />
              </>
            )}
            {fieldErrors.amount && (
              <p className="text-xs text-red-500 mt-1">{fieldErrors.amount}</p>
            )}
          </div>
          {form.transaction_type === "DIVIDEND" ? (
            <TickerSearchField
              key={`${form.account_id}-${form.transaction_type}`}
              accountPositions={accountPositions}
              ticker={form.ticker || ""}
              initialQuery={editingTx?.ticker_name || editingTx?.ticker || ""}
              onTickerChange={setTicker}
            />
          ) : (
            <FormInput
              id="txform-notes"
              label="메모 (선택)"
              inputSize="md"
              value={form.notes || ""}
              onChange={(e) => setField("notes", e.target.value)}
              placeholder="메모 입력"
              error={fieldErrors.notes}
            />
          )}
        </div>
        {form.transaction_type === "DIVIDEND" && (
          <FormInput
            id="txform-notes"
            label="메모 (선택)"
            inputSize="md"
            value={form.notes || ""}
            onChange={(e) => setField("notes", e.target.value)}
            placeholder="메모 입력"
            error={fieldErrors.notes}
          />
        )}
        <FormInput
          id="txform-fee"
          label="거래 수수료 (선택)"
          type="number"
          inputMode="numeric"
          inputSize="md"
          min={0}
          step={1}
          value={form.fee ?? ""}
          onChange={(e) => setField("fee", e.target.value ? Number(e.target.value) : undefined)}
          placeholder="예: 350"
          preview={form.fee ? fmtKrwPreview(form.fee) : undefined}
        />
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="px-4 py-2 text-sm border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors"
          >
            취소
          </button>
          <button
            type="submit"
            disabled={isPending || !form.amount}
            aria-busy={isPending}
            className="px-5 py-2 bg-blue-600 text-white text-sm font-medium rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors"
          >
            {isPending ? "저장 중..." : editingTx ? "수정" : "추가"}
          </button>
        </div>
      </form>

      {form.transaction_type === "DIVIDEND" && accountPositions.length > 0 && (
        <div className="bg-gray-50 dark:bg-gray-800 rounded-2xl border border-gray-200 dark:border-gray-700 p-4">
          <p className="text-xs font-medium text-gray-500 dark:text-gray-400 mb-2">
            보유 종목 참고
          </p>
          {/* ── 모바일 카드 뷰 (sm 미만) ── */}
          <div className="sm:hidden divide-y divide-gray-100 dark:divide-gray-700">
            {accountPositions.map((p) => (
              <button
                key={p.ticker}
                type="button"
                onClick={() => setTicker(p.ticker, p.name)}
                className="w-full flex items-center justify-between gap-2 py-2 text-left hover:bg-white dark:hover:bg-gray-700 transition-colors"
              >
                <div>
                  <p className="text-xs text-blue-600 dark:text-blue-400 font-medium">{p.ticker}</p>
                  <p className="text-xs text-gray-700 dark:text-gray-300">{p.name}</p>
                </div>
                <p className="text-xs text-gray-500 dark:text-gray-400 shrink-0">
                  {p.qty.toLocaleString("ko-KR")}주
                </p>
              </button>
            ))}
          </div>

          {/* ── 데스크탑 테이블 뷰 (sm 이상) ── */}
          <div className="hidden sm:block overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-gray-400 dark:text-gray-500">
                  <th className="text-left pb-1">종목코드</th>
                  <th className="text-left pb-1">종목명</th>
                  <th className="text-right pb-1">수량</th>
                </tr>
              </thead>
              <tbody>
                {accountPositions.map((p) => (
                  // 행 전체 클릭은 마우스 편의, 키보드는 종목코드 셀의 버튼으로
                  <tr
                    key={p.ticker}
                    className="border-t border-gray-100 dark:border-gray-700 cursor-pointer hover:bg-white dark:hover:bg-gray-700 transition-colors"
                    onClick={() => setTicker(p.ticker, p.name)}
                  >
                    <td className="py-1.5 text-blue-600 dark:text-blue-400 font-medium">
                      <button
                        type="button"
                        aria-label={`${p.name} 선택`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setTicker(p.ticker, p.name);
                        }}
                        className="font-medium text-left rounded-sm"
                      >
                        {p.ticker}
                      </button>
                    </td>
                    <td className="py-1.5 text-gray-700 dark:text-gray-300">{p.name}</td>
                    <td className="py-1.5 text-right text-gray-500 dark:text-gray-400">
                      {p.qty.toLocaleString("ko-KR")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  );
}
