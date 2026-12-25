import { useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Pencil, Trash2 } from "lucide-react";
import { Transaction, TransactionCreate } from "@/api/transactions";
import {
  TX_LABELS,
  TX_COLORS,
  txDeleteConfirmMessage,
  txRowLabel,
  txTickerLabel,
} from "@/constants/transaction";
import { TOUCH_HEIGHT_MIN, TOUCH_TARGET_MIN } from "@/constants/uiSizes";
import ConfirmModal from "@/components/common/ConfirmModal";
import { useIsSmUp } from "@/hooks/useMediaQuery";
import TxAmountText from "./TxAmountText";

// 모바일 카드 뷰는 페이지 스크롤 안에 있어 가상화 대신 나눠 그린다 — 전체를 한 번에 그리면
// 수백 건일 때 탭 전환마다 카드 수백 개를 만들었다
const MOBILE_PAGE_SIZE = 50;

/** 증권사 거래내역에서 자동으로 가져온 기록(plans/203) — 지워도 다시 들어오지 않는다 */
function BrokerBadge() {
  return (
    <span className="ml-1 rounded-sm bg-blue-50 px-1.5 py-0.5 text-xs font-normal text-blue-600 dark:bg-blue-900/30 dark:text-blue-300">
      자동
    </span>
  );
}

interface TransactionListProps {
  txList: Transaction[] | undefined;
  isLoading: boolean;
  loadFailed?: boolean;
  onRetry?: () => void;
  activeType: TransactionCreate["transaction_type"];
  isDeleting: boolean;
  onEdit: (tx: Transaction) => void;
  onDelete: (id: string) => void;
}

export function TransactionList({
  txList,
  isLoading,
  loadFailed,
  onRetry,
  activeType,
  isDeleting,
  onEdit,
  onDelete,
}: TransactionListProps) {
  const filtered = (txList ?? []).filter((t) => t.transaction_type === activeType);
  // 휴지통 아이콘이 수정 아이콘 바로 옆이라 오탭이 잦다 — 금융 기록은 확인 후 삭제
  const [pendingDelete, setPendingDelete] = useState<Transaction | null>(null);
  const [mobileLimit, setMobileLimit] = useState({ type: activeType, count: MOBILE_PAGE_SIZE });
  // 거래 유형 탭을 바꾸면 처음 50건부터
  const mobileCount = mobileLimit.type === activeType ? mobileLimit.count : MOBILE_PAGE_SIZE;
  const isSmUp = useIsSmUp();

  const tableContainerRef = useRef<HTMLDivElement>(null);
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

  if (isLoading) {
    return (
      <div className="py-8 text-center text-gray-300 dark:text-gray-600 text-sm">로딩 중...</div>
    );
  }

  if (loadFailed) {
    return (
      <div className="py-8 text-center text-sm text-gray-500 dark:text-gray-400">
        내역을 불러오지 못했습니다.{" "}
        <button
          type="button"
          onClick={onRetry}
          className="text-blue-600 dark:text-blue-400 underline"
        >
          다시 시도
        </button>
      </div>
    );
  }

  if (filtered.length === 0) {
    return (
      <div className="py-8 text-center text-gray-300 dark:text-gray-600 text-sm">
        등록된 내역이 없습니다
      </div>
    );
  }

  return (
    <>
      {/* 모바일 카드 뷰 */}
      {isSmUp !== true && (
        <div className="sm:hidden divide-y divide-gray-100 dark:divide-gray-800">
          {filtered.slice(0, mobileCount).map((tx) => (
            <div key={tx.id} className="px-3 py-3">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span
                      className={`shrink-0 text-sm font-medium ${TX_COLORS[tx.transaction_type]}`}
                    >
                      {TX_LABELS[tx.transaction_type]}
                    </span>
                    {tx.source === "BROKER" && <BrokerBadge />}
                    {tx.ticker && (
                      <span className="text-xs text-gray-400 dark:text-gray-500">
                        {txTickerLabel(tx)}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-gray-400 dark:text-gray-500 mt-0.5">
                    {tx.transaction_date}
                  </p>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <p className="font-semibold text-gray-900 dark:text-gray-50 text-sm">
                    <TxAmountText tx={tx} />
                  </p>
                  <button
                    onClick={() => onEdit(tx)}
                    aria-label={`${txRowLabel(tx)} 수정`}
                    className={`${TOUCH_TARGET_MIN} p-1.5 text-gray-300 dark:text-gray-600 hover:text-blue-400 transition-colors`}
                  >
                    <Pencil size={13} />
                  </button>
                  <button
                    onClick={() => setPendingDelete(tx)}
                    disabled={isDeleting}
                    aria-label={`${txRowLabel(tx)} 삭제`}
                    className={`${TOUCH_TARGET_MIN} p-1.5 text-gray-300 dark:text-gray-600 hover:text-red-400 transition-colors`}
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              </div>
              {tx.notes && (
                <p className="text-xs text-gray-400 dark:text-gray-500 mt-1 truncate">{tx.notes}</p>
              )}
            </div>
          ))}
          {filtered.length > mobileCount && (
            <button
              type="button"
              onClick={() =>
                setMobileLimit({ type: activeType, count: mobileCount + MOBILE_PAGE_SIZE })
              }
              className={`w-full ${TOUCH_HEIGHT_MIN} text-xs font-medium text-blue-600 dark:text-blue-400`}
            >
              더 보기 ({filtered.length - mobileCount}건 남음)
            </button>
          )}
        </div>
      )}

      {/* 데스크탑 테이블 — 가상화 (패딩-행 방식으로 native 레이아웃 유지, TransactionHistoryTab.tsx와 동일 패턴) */}
      {isSmUp !== false && (
        <div
          ref={tableContainerRef}
          className="hidden sm:block overflow-auto"
          style={{ maxHeight: "480px" }}
        >
          <table className="w-full text-sm">
            <thead className="sticky top-0 z-10 bg-gray-50 dark:bg-gray-800">
              <tr className="border-b border-gray-100 dark:border-gray-700">
                <th className="text-left px-3 py-2.5 text-xs font-medium text-gray-400 dark:text-gray-500 uppercase">
                  날짜
                </th>
                <th className="text-left px-3 py-2.5 text-xs font-medium text-gray-400 dark:text-gray-500 uppercase">
                  구분
                </th>
                <th className="text-right px-3 py-2.5 text-xs font-medium text-gray-400 dark:text-gray-500 uppercase">
                  금액
                </th>
                <th className="text-left px-3 py-2.5 text-xs font-medium text-gray-400 dark:text-gray-500 uppercase">
                  메모
                </th>
                <th className="px-3 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {paddingTop > 0 && (
                <tr>
                  <td colSpan={5} style={{ height: paddingTop }} />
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
                      {tx.source === "BROKER" && <BrokerBadge />}
                      {tx.ticker && (
                        <span className="block max-w-[160px] whitespace-normal break-keep text-xs text-gray-400 dark:text-gray-500 font-normal mt-0.5">
                          {txTickerLabel(tx)}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-3 text-right font-semibold text-gray-900 dark:text-gray-50 whitespace-nowrap">
                      <TxAmountText tx={tx} />
                    </td>
                    <td className="px-3 py-3 text-gray-500 dark:text-gray-400 text-xs">
                      <div className="max-w-[100px] truncate">{tx.notes || "—"}</div>
                    </td>
                    <td className="px-3 py-3 text-right">
                      <div className="flex justify-end gap-1">
                        <button
                          onClick={() => onEdit(tx)}
                          aria-label={`${txRowLabel(tx)} 수정`}
                          className={`${TOUCH_TARGET_MIN} p-1.5 text-gray-300 dark:text-gray-600 hover:text-blue-400 transition-colors`}
                        >
                          <Pencil size={13} />
                        </button>
                        <button
                          onClick={() => setPendingDelete(tx)}
                          disabled={isDeleting}
                          aria-label={`${txRowLabel(tx)} 삭제`}
                          className={`${TOUCH_TARGET_MIN} p-1.5 text-gray-300 dark:text-gray-600 hover:text-red-400 transition-colors`}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {paddingBottom > 0 && (
                <tr>
                  <td colSpan={5} style={{ height: paddingBottom }} />
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {pendingDelete && (
        <ConfirmModal
          message={txDeleteConfirmMessage(pendingDelete)}
          confirmLabel="삭제"
          onConfirm={() => {
            onDelete(pendingDelete.id);
            setPendingDelete(null);
          }}
          onCancel={() => setPendingDelete(null)}
        />
      )}
    </>
  );
}
