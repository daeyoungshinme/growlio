import { useState } from "react";
import { Loader2, RefreshCw, Check, CircleAlert } from "lucide-react";
import type { AssetAccount } from "@/api/assets";
import { useSyncAccounts } from "@/hooks/useSyncAccounts";
import { isSyncableAccount } from "@/utils/accounts";
import { STOCK_TYPE_LABELS } from "@/constants";
import { TOUCH_HEIGHT_MIN_MOBILE_ONLY } from "@/constants/uiSizes";

interface Props {
  accounts: AssetAccount[];
  onReanalyze: () => void;
}

export function RebalancingAccountSyncSection({ accounts, onReanalyze }: Props) {
  const syncableAccounts = accounts.filter((a) => isSyncableAccount(a.data_source));
  // 이 서버가 동기화하지 않는 계좌(운영의 키움)는 보이되 고를 수 없게 — 고르면 늘 "일부 실패"가 된다
  const selectableAccounts = syncableAccounts.filter((a) => !a.sync_paused);

  const [selectedIds, setSelectedIds] = useState<Set<string>>(
    () => new Set(selectableAccounts.map((a) => a.id)),
  );
  const { state: syncResult, run: syncAccounts } = useSyncAccounts();

  if (syncableAccounts.length === 0) return null;

  const isAllSelected =
    selectableAccounts.length > 0 && selectableAccounts.every((a) => selectedIds.has(a.id));

  function toggleAll() {
    setSelectedIds(isAllSelected ? new Set() : new Set(selectableAccounts.map((a) => a.id)));
  }

  function toggleAccount(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  // 동기화가 성공하면 바로 재분석 — "동기화 → 재분석" 두 번 누르던 단계를 하나로(plans/63 P2-3)
  async function handleSync() {
    if (selectedIds.size === 0) return;
    if (await syncAccounts(Array.from(selectedIds))) onReanalyze();
  }

  const isSyncing = syncResult === "syncing";

  return (
    <div className="border-t border-gray-100 dark:border-gray-800 pt-4 mt-4">
      <div className="flex items-center justify-between mb-3">
        <span className="text-xs font-medium text-gray-500 dark:text-gray-400">
          계좌 데이터 갱신
        </span>
        <label className="flex items-center gap-1.5 cursor-pointer text-xs text-gray-500 dark:text-gray-400">
          <input
            type="checkbox"
            checked={isAllSelected}
            onChange={toggleAll}
            disabled={isSyncing || selectableAccounts.length === 0}
            className="rounded-sm text-blue-600"
          />
          전체 선택
        </label>
      </div>

      <div className="flex flex-wrap gap-2 mb-3">
        {syncableAccounts.map((account) => (
          <label
            key={account.id}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs cursor-pointer transition-colors ${
              selectedIds.has(account.id)
                ? "border-blue-300 dark:border-blue-700 bg-blue-50 dark:bg-blue-900/20 text-blue-700 dark:text-blue-300"
                : "border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 text-gray-500 dark:text-gray-400"
            } ${isSyncing || account.sync_paused ? "opacity-50 cursor-not-allowed" : ""}`}
          >
            <input
              type="checkbox"
              checked={selectedIds.has(account.id)}
              onChange={() => toggleAccount(account.id)}
              disabled={isSyncing || account.sync_paused}
              className="rounded-sm text-blue-600"
            />
            <span className="font-medium truncate max-w-[120px]">{account.name}</span>
            <span className="shrink-0 bg-gray-100 dark:bg-gray-700 text-gray-500 dark:text-gray-400 px-1.5 py-0.5 rounded-sm text-xs">
              {account.sync_paused
                ? "로컬 PC에서만"
                : (STOCK_TYPE_LABELS[account.asset_type] ?? account.data_source)}
            </span>
          </label>
        ))}
      </div>

      <div className="flex items-center justify-end gap-2">
        {syncResult === "done" && (
          <>
            <span className="flex items-center gap-1 text-xs text-green-600 dark:text-green-400">
              <Check size={12} />
              동기화 완료 — 다시 분석했어요
            </span>
            <button
              onClick={() => void handleSync()}
              className={`flex items-center gap-1.5 px-3 py-1.5 ${TOUCH_HEIGHT_MIN_MOBILE_ONLY} text-xs bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-300 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-700 transition-colors`}
            >
              <RefreshCw size={12} />
              다시 동기화
            </button>
          </>
        )}
        {syncResult === "error" && (
          <>
            <span className="flex items-center gap-1 text-xs text-yellow-600 dark:text-yellow-400">
              <CircleAlert size={12} />
              일부 동기화 실패
            </span>
            <button
              onClick={() => void handleSync()}
              className={`px-3 py-1.5 ${TOUCH_HEIGHT_MIN_MOBILE_ONLY} text-xs bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-300 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-700 transition-colors`}
            >
              재시도
            </button>
          </>
        )}
        {(syncResult === "idle" || syncResult === "syncing") && (
          <button
            onClick={() => void handleSync()}
            disabled={isSyncing || selectedIds.size === 0}
            className={`flex items-center gap-1.5 px-3 py-1.5 ${TOUCH_HEIGHT_MIN_MOBILE_ONLY} text-xs font-medium bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-300 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-700 disabled:opacity-40 transition-colors`}
          >
            {isSyncing ? (
              <>
                <Loader2 size={12} className="animate-spin" />
                동기화 중...
              </>
            ) : (
              <>
                <RefreshCw size={12} />
                선택 계좌 동기화 후 재분석
              </>
            )}
          </button>
        )}
      </div>
    </div>
  );
}
