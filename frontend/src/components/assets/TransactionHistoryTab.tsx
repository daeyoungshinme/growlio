import { lazy, Suspense, useState, useMemo, useRef } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { keepPreviousData, useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, ChevronUp, Pencil, Trash2 } from "lucide-react";
import EmptyState from "@/components/common/EmptyState";
import { useIsSmUp } from "@/hooks/useMediaQuery";
import ConfirmModal from "@/components/common/ConfirmModal";
import { updateAccount, type AssetAccount } from "@/api/assets";
import { fetchAllTransactions, deleteTransaction, type Transaction } from "@/api/transactions";
// 폼(zod 스키마)은 "내역 추가"·수정을 누를 때만 받는다(plans/125 E4)
import SkeletonCard from "@/components/common/SkeletonCard";
const TransactionForm = lazy(() =>
  import("./TransactionForm").then((m) => ({ default: m.TransactionForm })),
);
import DepositReflectPrompt from "./DepositReflectPrompt";
import { fmtKrw } from "@/utils/format";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";
import { invalidateAccountData, invalidateTransactionData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";
import { STOCK_TYPES } from "@/constants";
import {
  TX_LABELS,
  txRowLabel,
  txTickerLabel,
  TX_COLORS,
  TX_TYPES,
  isValidTxType,
  txDeleteConfirmMessage,
  type TxType,
} from "@/constants/transaction";
import { INPUT_SM } from "@/constants/inputStyles";
import {
  TOUCH_HEIGHT_MIN,
  TOUCH_HEIGHT_MIN_MOBILE_ONLY,
  TOUCH_TARGET_COMPACT_MOBILE_ONLY,
  TOUCH_TARGET_MIN,
  TOUCH_TARGET_MIN_MOBILE_ONLY,
} from "@/constants/uiSizes";
import { extractErrorMessage } from "@/utils/error";
import TxAmountText from "./TxAmountText";

interface Props {
  accounts: AssetAccount[];
}

// 거래 유형은 TX_TYPES/TX_LABELS 단일 출처 — 유형 추가 시 필터 칩이 자동으로 따라간다
const TYPE_FILTER_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "전체" },
  ...TX_TYPES.map((t) => ({ value: t, label: TX_LABELS[t] ?? t })),
];

// 모바일 카드는 페이지 스크롤 안 중첩 스크롤 대신 N건씩 "더 보기" (CLAUDE.md 모바일 규칙, plans/79 F)
const MOBILE_PAGE_SIZE = 50;

export default function TransactionHistoryTab({ accounts }: Props) {
  const qc = useQueryClient();
  // 연도 목록은 마운트 시점 기준 — 모듈 상수로 두면 앱을 켜 둔 채 새해를 넘겨도 작년이 "올해"로 남는다
  const [currentYear] = useState(() => new Date().getFullYear());
  const yearOptions = Array.from({ length: 5 }, (_, i) => currentYear - i);
  const [selectedYear, setSelectedYear] = useState(currentYear);
  const [filterAccountId, setFilterAccountId] = useState("");
  const [filterType, setFilterType] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [editingTx, setEditingTx] = useState<Transaction | null>(null);
  // 휴지통이 수정 아이콘 바로 옆이라 오탭이 잦다 — 금융 기록은 확인 후 삭제
  const [pendingDelete, setPendingDelete] = useState<Transaction | null>(null);
  const [depositPrompt, setDepositPrompt] = useState<{
    accountId: string;
    amount: number;
    txType: TxType;
    currentDeposit: number;
  } | null>(null);

  const {
    data: txList = [],
    isLoading,
    isError,
    refetch,
    isPlaceholderData,
  } = useQuery<Transaction[]>({
    queryKey: QUERY_KEYS.allTransactions(selectedYear),
    queryFn: () => fetchAllTransactions({ year: selectedYear }),
    // 연 단위 전체를 페이지로 끝까지 받는 무거운 조회 — 거래 CUD는 transactionsBase 무효화가 지운다(plans/125 E8)
    staleTime: STALE_TIME.FIVE_MINUTES,
    placeholderData: keepPreviousData,
  });

  const deleteMut = useMutation({
    mutationFn: deleteTransaction,
    onSuccess: () => invalidateTransactionData(qc),
    onError: (e) => toast(extractErrorMessage(e, "내역 삭제에 실패했습니다"), "error"),
  });

  const triggerDepositPrompt = (accId: string, amt: number, txType: string) => {
    if (!accId || amt <= 0 || !isValidTxType(txType)) return;
    const acc = accounts.find((a) => a.id === accId);
    if (!acc || !STOCK_TYPES.includes(acc.asset_type)) return;
    setDepositPrompt({
      accountId: accId,
      amount: amt,
      txType,
      currentDeposit: acc.deposit_krw ?? 0,
    });
  };

  const startEdit = (tx: Transaction) => {
    setEditingTx(tx);
    setShowForm(true);
  };

  const handleFormSuccess = (accId: string, amount: number, txType: string) => {
    setShowForm(false);
    setEditingTx(null);
    triggerDepositPrompt(accId, amount, txType);
  };

  const handleFormCancel = () => {
    setShowForm(false);
    setEditingTx(null);
  };

  const yearDeposit = useMemo(
    () => txList.filter((t) => t.transaction_type === "DEPOSIT").reduce((s, t) => s + t.amount, 0),
    [txList],
  );
  const yearDividend = useMemo(
    () => txList.filter((t) => t.transaction_type === "DIVIDEND").reduce((s, t) => s + t.amount, 0),
    [txList],
  );
  const yearInterest = useMemo(
    () => txList.filter((t) => t.transaction_type === "INTEREST").reduce((s, t) => s + t.amount, 0),
    [txList],
  );

  const filtered = useMemo(
    () =>
      txList.filter((t) => {
        if (filterAccountId && t.account_id !== filterAccountId) return false;
        if (filterType && t.transaction_type !== filterType) return false;
        return true;
      }),
    [txList, filterAccountId, filterType],
  );
  // 필터가 바뀌면 다시 첫 페이지 — effect 없이 렌더 중 파생
  const filterKey = `${selectedYear}|${filterAccountId}|${filterType}`;
  const [mobileLimit, setMobileLimit] = useState({ key: filterKey, count: MOBILE_PAGE_SIZE });
  const mobileCount = mobileLimit.key === filterKey ? mobileLimit.count : MOBILE_PAGE_SIZE;

  const accountMap = useMemo(
    () => Object.fromEntries(accounts.map((a) => [a.id, a.name])),
    [accounts],
  );

  const tableContainerRef = useRef<HTMLDivElement>(null);
  const isSmUp = useIsSmUp();
  // eslint-disable-next-line react-hooks/incompatible-library -- TanStack Virtual은 React Compiler와 호환되지 않음
  const rowVirtualizer = useVirtualizer({
    count: filtered.length,
    getScrollElement: () => tableContainerRef.current,
    estimateSize: () => 48,
    overscan: 10,
  });
  const virtualItems = rowVirtualizer.getVirtualItems();
  const firstVirtual = virtualItems[0];
  const lastVirtual = virtualItems[virtualItems.length - 1];
  const paddingTop = firstVirtual ? firstVirtual.start : 0;
  const paddingBottom = lastVirtual ? rowVirtualizer.getTotalSize() - lastVirtual.end : 0;

  return (
    <div
      className={`space-y-5 transition-opacity ${isPlaceholderData ? "opacity-60" : ""}`}
      aria-busy={isPlaceholderData}
    >
      <div className="grid grid-cols-2 gap-4">
        <div className="card">
          <p className="text-xs text-gray-500 dark:text-gray-400 mb-1">
            {selectedYear}년 입금 합계
          </p>
          <p className="text-xl font-bold text-blue-600 dark:text-blue-400">
            {isLoading || isError ? "—" : fmtKrw(yearDeposit)}
          </p>
        </div>
        <div className="card">
          <p className="text-xs text-gray-500 dark:text-gray-400 mb-1">
            {selectedYear}년 배당 합계
          </p>
          <p className="text-xl font-bold text-green-600 dark:text-green-400">
            {isLoading || isError ? "—" : fmtKrw(yearDividend)}
          </p>
          {yearInterest > 0 && (
            <p className="mt-0.5 text-xs text-teal-600 dark:text-teal-400">
              이자 {fmtKrw(yearInterest)}
            </p>
          )}
        </div>
      </div>

      <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
        {/* 모바일에서 드롭다운 3개가 한 줄에 몰려 계좌명이 잘리던 것 → 계좌·연도 드롭다운 + 유형 칩(U5a) */}
        <div className="grid grid-cols-[1fr_auto] gap-2 sm:flex sm:w-auto">
          <select
            value={filterAccountId}
            onChange={(e) => setFilterAccountId(e.target.value)}
            aria-label="계좌 필터"
            className={`${INPUT_SM} w-full sm:w-auto min-w-0`}
          >
            <option value="">전체 계좌</option>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>
          <select
            value={selectedYear}
            onChange={(e) => setSelectedYear(Number(e.target.value))}
            aria-label="연도 필터"
            className={`${INPUT_SM} w-auto`}
          >
            {yearOptions.map((y) => (
              <option key={y} value={y}>
                {y}년
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="유형 필터">
          {TYPE_FILTER_OPTIONS.map((o) => (
            <button
              key={o.value}
              type="button"
              onClick={() => setFilterType(o.value)}
              aria-pressed={filterType === o.value}
              className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} px-3 py-1.5 rounded-full text-xs font-medium transition-colors ${
                filterType === o.value
                  ? "bg-blue-600 text-white"
                  : "bg-gray-100 dark:bg-gray-800 text-gray-600 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-700"
              }`}
            >
              {o.label}
            </button>
          ))}
        </div>
        <button
          onClick={() => setShowForm((v) => !v)}
          className={`sm:ml-auto flex items-center justify-center gap-1.5 ${TOUCH_HEIGHT_MIN_MOBILE_ONLY} bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 transition-colors`}
        >
          {showForm ? <ChevronUp size={16} /> : <Plus size={16} />}
          내역 추가
        </button>
      </div>

      {showForm && (
        <Suspense fallback={<SkeletonCard rows={4} />}>
          <TransactionForm
            key={editingTx?.id ?? "new"}
            accounts={accounts}
            editingTx={editingTx}
            onSuccess={handleFormSuccess}
            onCancel={handleFormCancel}
          />
        </Suspense>
      )}

      {depositPrompt && (
        <DepositReflectPrompt
          depositKrw={depositPrompt.currentDeposit}
          amount={depositPrompt.amount}
          txType={depositPrompt.txType}
          className="rounded-2xl p-4"
          onApply={(next) => {
            void updateAccount(depositPrompt.accountId, { deposit_krw: next })
              .then(() => {
                void invalidateAccountData(qc);
              })
              .catch((e) => toast(extractErrorMessage(e, "예수금 반영에 실패했습니다"), "error"));
            setDepositPrompt(null);
          }}
          onSkip={() => setDepositPrompt(null)}
        />
      )}

      <div className="card-overflow">
        {isLoading ? (
          <SkeletonCard rows={4} height="h-4" />
        ) : isError ? (
          // 실패를 "내역 없음"으로 보이면 기록이 사라진 것처럼 오해한다
          <EmptyState
            title="거래 내역을 불러오지 못했습니다."
            action={{ label: "다시 시도", onClick: () => void refetch() }}
            compact
          />
        ) : filtered.length === 0 ? (
          <EmptyState title="등록된 내역이 없습니다." compact />
        ) : (
          <>
            {/* 모바일 카드 뷰 — 실제로 보이는 쪽만 렌더(숨겨진 쪽도 전 건을 그리던 것 방지) */}
            {isSmUp !== true && (
              <div className="sm:hidden divide-y divide-gray-100 dark:divide-gray-700">
                {filtered.slice(0, mobileCount).map((tx: Transaction) => (
                  <div key={tx.id} className="px-4 py-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span
                            className={`shrink-0 text-sm font-medium ${TX_COLORS[tx.transaction_type]}`}
                          >
                            {TX_LABELS[tx.transaction_type]}
                          </span>
                          {tx.ticker && (
                            <span className="text-xs text-gray-400 dark:text-gray-500">
                              {txTickerLabel(tx)}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-gray-400 dark:text-gray-500 mt-0.5">
                          {tx.transaction_date} ·{" "}
                          {tx.account_id ? (accountMap[tx.account_id] ?? "—") : "—"}
                        </p>
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        <p className="font-semibold text-gray-900 dark:text-gray-50 text-sm">
                          <TxAmountText tx={tx} />
                        </p>
                        <button
                          onClick={() => startEdit(tx)}
                          aria-label={`${txRowLabel(tx)} 수정`}
                          className={`${TOUCH_TARGET_MIN} p-1.5 text-gray-400 hover:text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-950 rounded-lg transition-colors`}
                        >
                          <Pencil size={14} />
                        </button>
                        <button
                          onClick={() => setPendingDelete(tx)}
                          disabled={deleteMut.isPending}
                          aria-label={`${txRowLabel(tx)} 삭제`}
                          className={`${TOUCH_TARGET_MIN} p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950 rounded-lg transition-colors`}
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </div>
                    {tx.notes && (
                      <p className="text-xs text-gray-400 dark:text-gray-500 mt-1 truncate">
                        {tx.notes}
                      </p>
                    )}
                  </div>
                ))}
                {filtered.length > mobileCount && (
                  <button
                    type="button"
                    onClick={() =>
                      setMobileLimit({ key: filterKey, count: mobileCount + MOBILE_PAGE_SIZE })
                    }
                    className={`w-full ${TOUCH_HEIGHT_MIN} text-xs font-medium text-blue-600 dark:text-blue-400`}
                  >
                    더 보기 ({filtered.length - mobileCount}건 남음)
                  </button>
                )}
              </div>
            )}

            {/* 데스크탑 테이블 — 가상화 (패딩-행 방식으로 native 레이아웃 유지) */}
            {isSmUp !== false && (
              <div
                ref={tableContainerRef}
                className="hidden sm:block overflow-auto"
                style={{ maxHeight: "640px" }}
              >
                <table className="w-full text-sm">
                  <thead className="sticky top-0 z-10 bg-gray-50 dark:bg-gray-800">
                    <tr className="border-b border-gray-100 dark:border-gray-700">
                      <th className="text-left px-3 py-3 text-xs font-medium text-gray-400 dark:text-gray-500 uppercase">
                        날짜
                      </th>
                      <th className="text-left px-3 py-3 text-xs font-medium text-gray-400 dark:text-gray-500 uppercase">
                        구분
                      </th>
                      <th className="text-right px-3 py-3 text-xs font-medium text-gray-400 dark:text-gray-500 uppercase">
                        금액
                      </th>
                      <th className="text-left px-3 py-3 text-xs font-medium text-gray-400 dark:text-gray-500 uppercase">
                        계좌
                      </th>
                      <th className="text-left px-3 py-3 text-xs font-medium text-gray-400 dark:text-gray-500 uppercase">
                        메모
                      </th>
                      <th className="px-3 py-3" />
                    </tr>
                  </thead>
                  <tbody>
                    {paddingTop > 0 && (
                      <tr>
                        <td colSpan={6} style={{ height: paddingTop }} />
                      </tr>
                    )}
                    {virtualItems.map((virtualRow) => {
                      const tx = filtered[virtualRow.index];
                      if (!tx) return null;
                      return (
                        <tr
                          key={tx.id}
                          className="border-b border-gray-50 dark:border-gray-800 hover:bg-gray-50 dark:hover:bg-gray-800"
                        >
                          <td className="px-3 py-3 text-gray-500 dark:text-gray-400 whitespace-nowrap text-xs">
                            {tx.transaction_date}
                          </td>
                          <td
                            className={`px-3 py-3 font-medium whitespace-nowrap ${TX_COLORS[tx.transaction_type]}`}
                          >
                            <span>{TX_LABELS[tx.transaction_type]}</span>
                            {tx.ticker && (
                              <span className="block max-w-[130px] whitespace-normal break-keep text-xs text-gray-400 dark:text-gray-500 font-normal mt-0.5">
                                {txTickerLabel(tx)}
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-3 text-right font-semibold text-gray-900 dark:text-gray-50 whitespace-nowrap">
                            <TxAmountText tx={tx} />
                          </td>
                          <td className="px-3 py-3 text-gray-500 dark:text-gray-400 text-xs min-w-[130px] break-keep wrap-anywhere">
                            {tx.account_id ? (accountMap[tx.account_id] ?? "—") : "—"}
                          </td>
                          <td className="px-3 py-3 text-gray-400 dark:text-gray-500 text-sm">
                            <div className="max-w-[90px] truncate" title={tx.notes ?? undefined}>
                              {tx.notes || "—"}
                            </div>
                          </td>
                          <td className="px-3 py-3 text-right">
                            <div className="flex justify-end gap-1">
                              <button
                                onClick={() => startEdit(tx)}
                                aria-label={`${txRowLabel(tx)} 수정`}
                                className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} p-1.5 text-gray-400 hover:text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-950 rounded-lg transition-colors`}
                              >
                                <Pencil size={15} />
                              </button>
                              <button
                                onClick={() => setPendingDelete(tx)}
                                disabled={deleteMut.isPending}
                                aria-label={`${txRowLabel(tx)} 삭제`}
                                className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950 rounded-lg transition-colors`}
                              >
                                <Trash2 size={15} />
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                    {paddingBottom > 0 && (
                      <tr>
                        <td colSpan={6} style={{ height: paddingBottom }} />
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </div>
      {pendingDelete && (
        <ConfirmModal
          message={txDeleteConfirmMessage(pendingDelete)}
          confirmLabel="삭제"
          onConfirm={() => {
            deleteMut.mutate(pendingDelete.id);
            setPendingDelete(null);
          }}
          onCancel={() => setPendingDelete(null)}
        />
      )}
    </div>
  );
}
