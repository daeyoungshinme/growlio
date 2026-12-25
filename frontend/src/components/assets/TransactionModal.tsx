import { useId } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import Modal, { ModalBody } from "@/components/common/Modal";
import { useAccountPositions } from "@/hooks/useAccountPositions";
import {
  createTransaction,
  deleteTransaction,
  fetchAllTransactions,
  Transaction,
  updateTransaction,
} from "@/api/transactions";
import { fmtKrwPreview, formatUsdAsKrw, localToday } from "@/utils/format";
import { invalidateTransactionData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";
import { extractErrorMessage } from "@/utils/error";
import { TX_LABELS, TX_TYPES, CURRENCY_OPTIONS } from "@/constants/transaction";
import { TransactionList } from "./TransactionList";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { transactionSchema } from "@/schemas/transaction";
import { useTransactionFormState } from "@/hooks/useTransactionFormState";
import TransactionTickerField from "./TransactionTickerField";
import TxImportDuplicateNotice from "./TxImportDuplicateNotice";
import DepositReflectPrompt from "./DepositReflectPrompt";
import { INPUT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import SegmentedControl from "@/components/common/SegmentedControl";
import { depositDeltaAfterEdit } from "@/utils/depositDelta";

interface Props {
  accountId: string;
  accountName: string;
  /** 입출금·배당 자동 가져오기 연동 시작일 — 켠 계좌만(그 이후 날짜 직접 입력 시 중복 안내) */
  txImportSince?: string | null;
  depositKrw?: number;
  onDepositUpdate?: (newDeposit: number) => void;
  onClose: () => void;
}

export default function TransactionModal({
  accountId,
  accountName,
  txImportSince,
  depositKrw = 0,
  onDepositUpdate,
  onClose,
}: Props) {
  const uid = useId();
  const qc = useQueryClient();
  const {
    form,
    set,
    formError,
    setFormError,
    currency,
    amountUsd,
    usdRate,
    usdConversionError,
    amountUsdField,
    tickerDirect,
    setTickerDirect,
    tickerQuery,
    tickerSuggestions,
    tickerSearchLoading,
    showTickerSuggestions,
    setShowTickerSuggestions,
    clearTickerSuggestions,
    editingTx,
    setEditingTx,
    depositPrompt,
    setDepositPrompt,
    resetForm,
    startEdit,
    triggerDepositPrompt,
    handleCurrencySwitch,
    handleUsdAmountChange,
    handleTxTypeChange,
    handleTickerQueryChange,
  } = useTransactionFormState(accountId);

  const {
    data: txList,
    isLoading,
    isError: txListFailed,
    refetch: refetchTxList,
  } = useQuery<Transaction[]>({
    queryKey: QUERY_KEYS.transactions(accountId),
    queryFn: () => fetchAllTransactions({ account_id: accountId }),
  });

  const accountPositions = useAccountPositions(accountId, true);

  const invalidate = () => void invalidateTransactionData(qc);

  const createMut = useMutation({
    mutationFn: createTransaction,
    onSuccess: (_, vars) => {
      invalidate();
      resetForm();
      triggerDepositPrompt(vars.amount ?? 0, vars.transaction_type);
    },
    onError: (e) => toast(extractErrorMessage(e, "내역 저장에 실패했습니다")),
  });

  const updateMut = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof updateTransaction>[1] }) =>
      updateTransaction(id, data),
    onSuccess: (_, vars) => {
      invalidate();
      const delta = depositDeltaAfterEdit(
        editingTx,
        vars.data.amount ?? 0,
        vars.data.transaction_type ?? form.transaction_type,
      );
      setEditingTx(null);
      resetForm();
      triggerDepositPrompt(delta.amount, delta.txType);
    },
    onError: (e) => toast(extractErrorMessage(e, "내역 수정에 실패했습니다")),
  });

  const deleteMut = useMutation({
    mutationFn: deleteTransaction,
    onSuccess: invalidate,
    onError: (e) => toast(extractErrorMessage(e, "내역 삭제에 실패했습니다")),
  });

  const handleSubmit = () => {
    const conversionError = usdConversionError(form.transaction_type);
    if (conversionError) {
      setFormError(conversionError);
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
      setFormError(result.error.issues[0]?.message ?? "입력값을 확인해주세요");
      return;
    }
    setFormError(null);
    const amountUsdValue = amountUsdField(form.transaction_type, !!editingTx);
    const payload = {
      ...form,
      ticker: form.transaction_type === "DIVIDEND" && form.ticker ? form.ticker : undefined,
      ticker_name:
        form.transaction_type === "DIVIDEND" && form.ticker && form.ticker_name
          ? form.ticker_name
          : undefined,
      notes: form.notes || undefined,
    };
    if (editingTx) {
      updateMut.mutate({
        id: editingTx.id,
        // 지운 칸은 null로 보내야 서버가 지운다(undefined는 전송되지 않아 옛 값이 남는다)
        data: {
          ...payload,
          ...(amountUsdValue !== undefined && { amount_usd: amountUsdValue }),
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

  return (
    <Modal size="md" onClose={onClose}>
      {/* 헤더 */}
      <div className="flex items-center justify-between px-6 py-4 border-b border-gray-100 dark:border-gray-700 shrink-0">
        <div>
          <h2 className="text-base font-bold text-gray-900 dark:text-gray-50">입출금 내역</h2>
          <p className="text-xs text-gray-400 dark:text-gray-500 mt-0.5">{accountName}</p>
        </div>
        <button
          onClick={onClose}
          aria-label="닫기"
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} p-2 hover:bg-gray-100 dark:hover:bg-gray-800 rounded-lg transition-colors`}
        >
          <X size={18} aria-hidden="true" className="text-gray-500 dark:text-gray-400" />
        </button>
      </div>

      {/* 폼과 목록을 한 스크롤 영역에 둔다 — 폼을 고정하면 키보드가 올라온 짧은 화면에서 폼 하단·추가 버튼에 닿지 못한다 (plans/102 A1) */}
      <ModalBody padding="">
        {/* 추가 폼 */}
        <div className="px-6 py-4 border-b border-gray-100 dark:border-gray-700 space-y-3">
          {/* 유형 */}
          <div className="flex gap-2">
            {TX_TYPES.map((t) => (
              <button
                key={t}
                type="button"
                aria-pressed={form.transaction_type === t}
                onClick={() => handleTxTypeChange(t)}
                className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 text-sm font-medium rounded-lg border transition-colors ${
                  form.transaction_type === t
                    ? "bg-blue-600 text-white border-blue-600"
                    : "border-gray-200 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-blue-300"
                }`}
              >
                {TX_LABELS[t]}
              </button>
            ))}
          </div>

          <div className="grid grid-cols-2 gap-3">
            {/* 금액 */}
            <div>
              {/* 모바일 통화 토글(36px)이 h-5에 갇혀 아래 입력칸을 덮지 않게 최소 높이만 둔다 (plans/99 C) */}
              <div className="flex items-center justify-between min-h-5">
                <label
                  htmlFor={
                    currency === "USD" && form.transaction_type === "DIVIDEND"
                      ? `${uid}-amount-usd`
                      : `${uid}-amount`
                  }
                  className="text-xs font-medium text-gray-600 dark:text-gray-400"
                >
                  금액 *
                </label>
                {form.transaction_type === "DIVIDEND" && (
                  <SegmentedControl
                    options={CURRENCY_OPTIONS}
                    value={currency}
                    onChange={handleCurrencySwitch}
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
                      className={`w-full ${INPUT_SM}`}
                      id={`${uid}-amount-usd`}
                      aria-label="금액 (USD)"
                      value={amountUsd || ""}
                      onChange={(e) => handleUsdAmountChange(parseFloat(e.target.value) || 0)}
                      placeholder="0.00"
                      step="0.01"
                      min={0}
                    />
                  </div>
                  {formatUsdAsKrw(amountUsd, usdRate) && (
                    <p className="text-xs text-gray-400 dark:text-gray-500 text-right mt-0.5">
                      {formatUsdAsKrw(amountUsd, usdRate)}
                    </p>
                  )}
                </div>
              ) : (
                <div>
                  <input
                    id={`${uid}-amount`}
                    type="number"
                    inputMode="decimal"
                    className={`mt-1 w-full ${INPUT_SM}`}
                    value={form.amount || ""}
                    onChange={(e) => set("amount", Number(e.target.value))}
                    placeholder="예: 500000"
                    min={0}
                  />
                  {form.amount > 0 && (
                    <p className="text-xs font-medium text-blue-600 dark:text-blue-400 mt-1">
                      {fmtKrwPreview(form.amount)}
                    </p>
                  )}
                </div>
              )}
            </div>
            {/* 날짜 */}
            <div className="min-w-0">
              <div className="flex items-center h-5">
                <label
                  htmlFor="tx-date"
                  className="text-xs font-medium text-gray-600 dark:text-gray-400"
                >
                  날짜 *
                </label>
              </div>
              <input
                id="tx-date"
                type="date"
                className={`mt-1 w-full ${INPUT_SM}`}
                max={localToday()}
                value={form.transaction_date}
                onChange={(e) => set("transaction_date", e.target.value)}
              />
            </div>
          </div>
          <TxImportDuplicateNotice since={txImportSince} date={form.transaction_date} />

          {/* 종목 (배당 전용) */}
          {form.transaction_type === "DIVIDEND" && (
            <TransactionTickerField
              set={set}
              ticker={form.ticker ?? ""}
              accountPositions={accountPositions}
              tickerDirect={tickerDirect}
              setTickerDirect={setTickerDirect}
              tickerQuery={tickerQuery}
              tickerSuggestions={tickerSuggestions}
              tickerSearchLoading={tickerSearchLoading}
              showTickerSuggestions={showTickerSuggestions}
              setShowTickerSuggestions={setShowTickerSuggestions}
              clearTickerSuggestions={clearTickerSuggestions}
              onTickerQueryChange={handleTickerQueryChange}
            />
          )}

          {/* 메모 */}
          <div>
            <label
              htmlFor="tx-notes"
              className="text-xs font-medium text-gray-600 dark:text-gray-400"
            >
              메모 (선택)
            </label>
            <input
              id="tx-notes"
              className={`mt-1 w-full ${INPUT_SM}`}
              value={form.notes || ""}
              onChange={(e) => set("notes", e.target.value)}
              placeholder="메모 입력"
            />
          </div>

          {formError && (
            <p role="alert" className="text-xs text-red-500 dark:text-red-400">
              {formError}
            </p>
          )}
          <button
            onClick={handleSubmit}
            disabled={editingTx ? updateMut.isPending : createMut.isPending}
            aria-busy={editingTx ? updateMut.isPending : createMut.isPending}
            className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} w-full py-2 bg-blue-600 text-white text-sm font-medium rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors`}
          >
            {(editingTx ? updateMut.isPending : createMut.isPending)
              ? "저장 중..."
              : editingTx
                ? "수정"
                : "내역 추가"}
          </button>
        </div>

        {/* 예수금 반영 확인 팝업 */}
        {depositPrompt && onDepositUpdate && (
          <DepositReflectPrompt
            depositKrw={depositKrw}
            amount={depositPrompt.amount}
            txType={depositPrompt.txType}
            onApply={(next) => {
              onDepositUpdate(next);
              setDepositPrompt(null);
            }}
            onSkip={() => setDepositPrompt(null)}
          />
        )}

        {/* 내역 목록 */}
        <div>
          <TransactionList
            txList={txList}
            isLoading={isLoading}
            loadFailed={txListFailed}
            onRetry={() => void refetchTxList()}
            activeType={form.transaction_type}
            isDeleting={deleteMut.isPending}
            onEdit={startEdit}
            onDelete={(id) => deleteMut.mutate(id)}
          />
        </div>
      </ModalBody>
    </Modal>
  );
}
