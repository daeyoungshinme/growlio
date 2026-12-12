import { useState } from "react";
import {
  ChartNoAxesColumn,
  ChevronDown,
  Loader2,
  Receipt,
  RefreshCw,
  Settings,
  Trash2,
} from "lucide-react";
import {
  type AssetAccount,
  ACCOUNT_TAX_TYPE_LABELS,
  INVESTMENT_HORIZON_LABELS,
} from "@/api/assets";
import { useHaptic } from "@/hooks/useHaptic";
import { depositTotalKrw, fmtKrw, fmtPct, relativeTime, fmtUsd, fmtSigned } from "@/utils/format";
import { pnlColor } from "@/utils/colors";
import { STOCK_TYPE_LABELS } from "@/constants";
import { isSyncableAccount, SYNC_PAUSED_MESSAGE } from "@/utils/accounts";
import { toast } from "@/utils/toast";
import { TOUCH_HEIGHT_MIN, TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import EditableNameField from "@/components/common/EditableNameField";
import AccountActionsMenu from "@/components/common/AccountActionsMenu";
import SkeletonStatBox from "@/components/common/SkeletonStatBox";
import InfoTip from "@/components/common/InfoTip";
import { depositReturn } from "@/utils/accountReturn";

export interface AccountStats {
  amount_krw: number;
  invested_krw: number;
  unrealized_pnl: number;
  deposit_total: number;
  /** 없으면 0 — 순입금 = 입금 − 출금 */
  withdrawal_total?: number;
  dividend_total: number;
}

export const DEPOSIT_RETURN_TIP =
  "기록된 입금에서 출금을 뺀 순입금과 지금 평가액(예수금·배당 포함)을 비교한 값이에요. 입금 시점을 반영한 기간 수익률은 아니고, 기록 이전에 넣은 돈이 있으면 실제보다 커 보여요.";

/** 평가 통계(overview·입출금 합계) 조회 상태 — 로딩·실패가 0원으로 보이지 않게 구분한다(plans/144 B2) */
export type AccountStatsStatus = "loading" | "error" | "ready";

interface Props {
  account: AssetAccount;
  stats?: AccountStats;
  statsStatus?: AccountStatsStatus;
  onRetryStats?: () => void;
  /** 부모가 한 번 읽어 내려준다 — 카드마다 컨텍스트를 다시 구독하지 않는다 */
  usdRate: number | null;
  onDelete: (id: string) => void;
  onManagePositions: (account: { id: string; name: string; dataSource: string }) => void;
  onTransactions: (account: { id: string; name: string }) => void;
  onEdit: (account: AssetAccount) => void;
  onEditName: (id: string, name: string) => void;
  onSync: (id: string) => void;
  isSyncing: boolean;
  isDeleting: boolean;
}

export default function StockAccountCard({
  account,
  stats,
  statsStatus = "ready",
  onRetryStats,
  usdRate,
  onDelete,
  onManagePositions,
  onTransactions,
  onEdit,
  onEditName,
  onSync,
  isSyncing,
  isDeleting,
}: Props) {
  const [showMoreStats, setShowMoreStats] = useState(false);
  const typeLabel = STOCK_TYPE_LABELS[account.asset_type] ?? account.asset_type;
  const accountNo =
    account.kis_account_no ?? account.kiwoom_account_no ?? account.meritz_account_no ?? null;
  const syncError = account.last_sync_error;
  const lastSyncedAt = account.last_synced_at;
  const hasStats =
    stats && (stats.amount_krw > 0 || stats.deposit_total > 0 || stats.dividend_total > 0);
  const pnl = stats?.unrealized_pnl ?? 0;
  const ret = stats?.invested_krw ? (pnl / stats.invested_krw) * 100 : 0;
  const vsDeposit = stats
    ? depositReturn({
        amountKrw: stats.amount_krw,
        depositTotal: stats.deposit_total,
        withdrawalTotal: stats.withdrawal_total ?? 0,
      })
    : null;
  const { impact } = useHaptic();

  return (
    <div className="card">
      <div className="flex items-start justify-between gap-4">
        <div className="flex-1 min-w-0">
          {/* 줄1: 계좌명 + 편집버튼 */}
          <EditableNameField
            name={account.name}
            onSave={(name) => onEditName(account.id, name)}
            className="min-w-0"
            textClassName="text-base font-semibold text-gray-900 dark:text-gray-50 line-clamp-2 break-keep wrap-anywhere"
          />
          {/* 줄2: 기관명·계좌번호 (truncate, 항상 1줄) */}
          {(account.institution || accountNo) && (
            <div className="mt-1 min-w-0">
              <span className="text-xs text-gray-400 dark:text-gray-500 truncate block">
                {[account.institution, accountNo].filter(Boolean).join(" · ")}
              </span>
            </div>
          )}
          {/* 줄2.5: 동기화 상태 (증권사 연동 계좌만) */}
          {isSyncableAccount(account.data_source) &&
            (syncError || lastSyncedAt || account.sync_paused) && (
              <div className="mt-0.5 min-w-0">
                {account.sync_paused ? (
                  <button
                    type="button"
                    onClick={() => toast(SYNC_PAUSED_MESSAGE, "info")}
                    className="text-xs text-amber-600 dark:text-amber-400 block text-left underline decoration-dotted underline-offset-2"
                  >
                    로컬 PC에서만 동기화
                    {lastSyncedAt ? ` · ${relativeTime(lastSyncedAt)} 동기화` : ""}
                  </button>
                ) : syncError ? (
                  <button
                    type="button"
                    onClick={() => toast(syncError, "error")}
                    title={syncError}
                    className="text-xs text-red-500 dark:text-red-400 truncate block text-left underline decoration-dotted underline-offset-2"
                  >
                    동기화 실패
                  </button>
                ) : lastSyncedAt ? (
                  <span className="text-xs text-gray-400 dark:text-gray-500 truncate block">
                    {relativeTime(lastSyncedAt)} 동기화
                  </span>
                ) : null}
              </div>
            )}
          {/* 줄3: 배지 (넘치면 다음 줄로 — 현재 라벨 조합 기준 사실상 1줄) */}
          <div className="flex flex-wrap items-center gap-1.5 gap-y-1 mt-1 min-w-0">
            <span className="px-1.5 py-px bg-gray-100 dark:bg-gray-800 text-gray-500 dark:text-gray-400 text-xs rounded-full shrink-0">
              {typeLabel}
            </span>
            {account.tax_type && account.tax_type !== "GENERAL" && (
              <span className="px-1.5 py-px border border-purple-300 dark:border-purple-700 text-purple-600 dark:text-purple-400 text-xs rounded-full shrink-0">
                {ACCOUNT_TAX_TYPE_LABELS[account.tax_type]}
              </span>
            )}
            {account.investment_horizon && (
              <span className="px-1.5 py-px border border-teal-300 dark:border-teal-700 text-teal-600 dark:text-teal-400 text-xs rounded-full shrink-0">
                {INVESTMENT_HORIZON_LABELS[account.investment_horizon]}
              </span>
            )}
            {account.has_own_kis_credentials && (
              <span className="px-1.5 py-px border border-blue-300 dark:border-blue-700 text-blue-600 dark:text-blue-400 text-xs rounded-full shrink-0">
                API 키
              </span>
            )}
            {account.has_own_kiwoom_credentials && (
              <span className="px-1.5 py-px border border-amber-300 dark:border-amber-700 text-amber-600 dark:text-amber-400 text-xs rounded-full shrink-0">
                키움 API 키
              </span>
            )}
            {account.has_own_toss_credentials && (
              <span className="px-1.5 py-px border border-indigo-300 dark:border-indigo-700 text-indigo-600 dark:text-indigo-400 text-xs rounded-full shrink-0">
                토스 API 키
              </span>
            )}
            {account.has_own_meritz_credentials && (
              <span className="px-1.5 py-px border border-rose-300 dark:border-rose-700 text-rose-600 dark:text-rose-400 text-xs rounded-full shrink-0">
                메리츠 API 키
              </span>
            )}
          </div>
        </div>
        <div className="flex flex-wrap justify-end gap-1 shrink-0">
          <button
            onClick={() => onEdit(account)}
            title="계좌 수정"
            aria-label="계좌 수정"
            className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} p-2.5 sm:p-1.5 text-gray-400 hover:text-orange-600 hover:bg-orange-50 dark:hover:bg-orange-950 rounded-lg transition-colors`}
          >
            <Settings size={16} />
          </button>
          {isSyncableAccount(account.data_source) && (
            <button
              onClick={() => {
                impact("light");
                onSync(account.id);
              }}
              disabled={isSyncing}
              title={`${STOCK_TYPE_LABELS[account.asset_type] ?? "증권사"} 데이터 동기화`}
              aria-label={`${STOCK_TYPE_LABELS[account.asset_type] ?? "증권사"} 데이터 동기화`}
              className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} p-2.5 sm:p-1.5 text-gray-400 hover:text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-950 rounded-lg transition-colors disabled:opacity-50`}
            >
              {isSyncing ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />}
            </button>
          )}
          <AccountActionsMenu
            ariaLabel="계좌 관리 메뉴"
            items={[
              {
                icon: <ChartNoAxesColumn size={16} />,
                label: "종목 관리",
                onClick: () =>
                  onManagePositions({
                    id: account.id,
                    name: account.name,
                    dataSource: account.data_source,
                  }),
              },
              {
                icon: <Receipt size={16} />,
                label: "입출금 내역",
                onClick: () => onTransactions({ id: account.id, name: account.name }),
              },
              {
                icon: <Trash2 size={16} />,
                label: "계좌 삭제",
                onClick: () => onDelete(account.id),
                disabled: isDeleting,
                variant: "danger",
              },
            ]}
          />
        </div>
      </div>
      {statsStatus === "loading" && (
        <div
          role="status"
          aria-label="평가 정보 불러오는 중"
          className="mt-3 pt-3 border-t border-gray-100 dark:border-gray-700 grid grid-cols-2 sm:grid-cols-3 gap-px"
        >
          <SkeletonStatBox />
          <SkeletonStatBox />
        </div>
      )}
      {statsStatus === "error" && (
        <div className="mt-3 pt-3 border-t border-gray-100 dark:border-gray-700 flex items-center justify-between gap-2">
          <p className="text-xs text-red-500 dark:text-red-400">평가액을 불러오지 못했어요</p>
          {onRetryStats && (
            <button
              type="button"
              onClick={onRetryStats}
              className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} shrink-0 px-2 text-xs text-blue-600 dark:text-blue-400 hover:underline`}
            >
              다시 시도
            </button>
          )}
        </div>
      )}
      {statsStatus === "ready" && hasStats && (
        <div className="mt-3 pt-3 border-t border-gray-100 dark:border-gray-700 grid grid-cols-2 sm:grid-cols-3 gap-x-4 gap-y-2">
          <div>
            <p className="text-xs text-gray-400 dark:text-gray-500">평가금액</p>
            <p className="text-sm font-semibold text-gray-900 dark:text-gray-50 mt-0.5 break-keep">
              {fmtKrw(stats.amount_krw)}
            </p>
          </div>
          <div>
            <p className="text-xs text-gray-500 dark:text-gray-400">평가손익</p>
            <p className={`text-sm font-semibold mt-0.5 break-keep ${pnlColor(pnl)}`}>
              {fmtSigned(pnl, fmtKrw)}
            </p>
            <p className={`text-xs font-medium ${pnlColor(pnl)}`}>({fmtPct(ret)})</p>
          </div>
          {/* 모바일은 2열 + 예수금 전폭 — 3열(약 100px 칸)에서 금액이 잘려 전체 값이 title에만 있었다 (plans/102 B2).
              예수금 수정은 헤더 ⚙(같은 onEdit)로 — 칸 안 연필은 중복이라 제거 */}
          <div className="col-span-2 sm:col-span-1">
            <p className="text-xs text-gray-500 dark:text-gray-400">예수금</p>
            <div className="mt-0.5">
              <div className="min-w-0">
                {(() => {
                  const krw = account.deposit_krw ?? 0;
                  const usd = account.deposit_usd ?? 0;
                  const hasUsd = usd > 0;
                  const total = depositTotalKrw(account, usdRate);
                  return (
                    <>
                      <p className="text-sm font-semibold text-gray-700 dark:text-gray-300 break-keep">
                        {fmtKrw(total ?? krw)}
                      </p>
                      {hasUsd && (
                        <p className="text-xs text-gray-400 dark:text-gray-500">
                          {usdRate
                            ? `${fmtKrw(krw)} + ${fmtUsd(usd)}`
                            : `${fmtUsd(usd)} (환율 조회 중)`}
                        </p>
                      )}
                    </>
                  );
                })()}
              </div>
            </div>
          </div>
          {/* 누적 입금·배당은 상단 증권계좌 요약 카드와 같은 지표라 기본은 접어 카드 높이를 줄인다(U4) */}
          {showMoreStats && (
            <>
              <div>
                <p className="text-xs text-gray-400 dark:text-gray-500">누적 입금</p>
                <p className="text-xs font-semibold text-blue-600 dark:text-blue-400 mt-0.5">
                  {fmtKrw(stats.deposit_total)}
                </p>
              </div>
              <div>
                <p className="text-xs text-gray-400 dark:text-gray-500">누적 배당</p>
                <p className="text-xs font-semibold text-green-600 dark:text-green-400 mt-0.5">
                  {fmtKrw(stats.dividend_total)}
                </p>
              </div>
              {vsDeposit && (
                <div className="col-span-2 sm:col-span-1">
                  <p className="flex items-center gap-1 text-xs text-gray-400 dark:text-gray-500">
                    입금 대비
                    <InfoTip label="입금 대비 수익 설명" content={DEPOSIT_RETURN_TIP} />
                  </p>
                  <p className={`text-xs font-semibold mt-0.5 ${pnlColor(vsDeposit.gain)}`}>
                    {fmtSigned(vsDeposit.gain, fmtKrw)} ({fmtPct(vsDeposit.pct)})
                  </p>
                </div>
              )}
            </>
          )}
          <button
            type="button"
            onClick={() => setShowMoreStats((v) => !v)}
            aria-expanded={showMoreStats}
            className={`col-span-2 sm:col-span-3 flex items-center justify-center gap-1 ${TOUCH_HEIGHT_MIN} text-xs text-gray-400 dark:text-gray-500 hover:text-gray-600 dark:hover:text-gray-300`}
          >
            {showMoreStats
              ? "접기"
              : vsDeposit
                ? "입금 대비 수익·누적 입금 보기"
                : "누적 입금·배당 보기"}
            <ChevronDown
              size={12}
              className={`transition-transform ${showMoreStats ? "rotate-180" : ""}`}
            />
          </button>
        </div>
      )}
    </div>
  );
}
