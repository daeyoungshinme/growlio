import { lazy, Suspense, useMemo, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCheck, ChevronLeft, ChevronRight, Info, Plus } from "lucide-react";
import ConfirmModal from "@/components/common/ConfirmModal";
import EmptyState from "@/components/common/EmptyState";
import SkeletonCard from "@/components/common/SkeletonCard";
import SegmentedControl from "@/components/common/SegmentedControl";
import type { AssetAccount } from "@/api/assets";
import {
  confirmEstimates,
  deleteTrade,
  fetchPeriodPurchases,
  type PeriodPurchaseSummary,
  type PeriodTrade,
  type PeriodType,
  type TradeSide,
} from "@/api/trades";
import type { TradePrefill } from "./TradeFormModal";
import PurchaseCard from "./tradeHistory/PurchaseCard";
import TradeRow, { type TradeRowActions } from "./tradeHistory/TradeRow";
import { STOCK_TYPES } from "@/constants";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";
import { INPUT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_MIN } from "@/constants/uiSizes";
import { fmtKrw, fmtPct, fmtSigned } from "@/utils/format";
import { extractErrorMessage } from "@/utils/error";
import { buysOfItem, confirmableTrades, toConfirmItem, tradeKey } from "@/utils/periodTrades";
import { savedTradeFeePct, tradeFeeRegion } from "@/utils/tradeFee";
import { invalidateTradeData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";
import { pnlColor } from "@/utils/colors";
import { isDomesticMarket } from "@/constants/markets";

const TradeFormModal = lazy(() => import("./TradeFormModal"));

interface Props {
  accounts: AssetAccount[];
  /** 매수 내역 / 매도 내역 */
  side?: TradeSide;
}

const PERIOD_OPTIONS: { value: PeriodType; label: string }[] = [
  { value: "month", label: "월간" },
  { value: "year", label: "연간" },
];

function shiftPeriod(period: PeriodType, year: number, month: number, step: number) {
  if (period === "year") return { year: year + step, month };
  const idx = year * 12 + (month - 1) + step;
  return { year: Math.floor(idx / 12), month: (idx % 12) + 1 };
}

export default function PeriodPurchasesTab({ accounts, side = "BUY" }: Props) {
  const qc = useQueryClient();
  const now = new Date();
  const thisYear = now.getFullYear();
  const thisMonth = now.getMonth() + 1;
  const [period, setPeriod] = useState<PeriodType>("month");
  const [year, setYear] = useState(thisYear);
  const [month, setMonth] = useState(thisMonth);
  const [accountId, setAccountId] = useState("");
  const [modal, setModal] = useState<{
    prefill?: TradePrefill | null;
    trade?: PeriodTrade;
  } | null>(null);
  const [confirmingAll, setConfirmingAll] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<PeriodTrade | null>(null);

  const stockAccounts = useMemo(
    () => accounts.filter((a) => STOCK_TYPES.includes(a.asset_type)),
    [accounts],
  );

  const monthParam = period === "month" ? month : null;
  const { data, isLoading, isError, isPlaceholderData, refetch } = useQuery<PeriodPurchaseSummary>({
    queryKey: QUERY_KEYS.periodPurchases(period, year, monthParam, accountId || null),
    queryFn: () =>
      fetchPeriodPurchases({
        period,
        year,
        month: monthParam ?? undefined,
        account_id: accountId || undefined,
      }),
    staleTime: STALE_TIME.MEDIUM,
    // 기간 이동 때 목록이 스켈레톤으로 깜빡이지 않게 이전 기간을 흐리게 남긴다(plans/125 E8)
    placeholderData: keepPreviousData,
  });

  const confirmMut = useMutation({
    mutationFn: confirmEstimates,
    onSuccess: ({ created, skipped }) => {
      if (!created) {
        toast("이미 확정했거나 바뀐 추정입니다. 목록을 다시 확인해주세요", "error");
        return;
      }
      const note = skipped ? ` (${skipped}건은 바뀌어 건너뜀)` : "";
      toast(`${created}건을 확정했습니다${note}`, "success");
    },
    onError: (e) => toast(extractErrorMessage(e, "확정에 실패했습니다"), "error"),
    // 여러 묶음 중 일부만 저장된 실패도 목록에 반영한다. 새 목록이 올 때까지 버튼을 막아 둔다
    onSettled: () => {
      setConfirmingAll(false);
      return invalidateTradeData(qc);
    },
  });
  const deleteMut = useMutation({
    mutationFn: deleteTrade,
    onSuccess: () => void invalidateTradeData(qc),
    onError: (e) => toast(extractErrorMessage(e, "삭제에 실패했습니다"), "error"),
  });
  const actions: TradeRowActions = {
    onConfirm: (t) => confirmMut.mutate([toConfirmItem(t)]),
    onEdit: (t) => setModal({ trade: t }),
    onDelete: setPendingDelete,
    busy: confirmMut.isPending || isPlaceholderData,
  };

  const isCurrent =
    period === "year" ? year >= thisYear : year * 12 + month >= thisYear * 12 + thisMonth;
  const periodLabel = period === "year" ? `${year}년` : `${year}년 ${month}월`;
  const move = (step: number) => {
    const next = shiftPeriod(period, year, month, step);
    setYear(next.year);
    setMonth(next.month);
  };
  const changePeriod = (next: PeriodType) => {
    setPeriod(next);
    if (next === "month" && year === thisYear) setMonth(thisMonth);
  };

  const summary = data?.summary;
  const items = data?.items ?? [];
  const shown = (data?.trades ?? []).filter((t) => t.side === side);
  const hasEstimated = shown.some((t) => !t.trade_id);
  const confirmable = confirmableTrades(shown);
  const isSell = side === "SELL";
  const sideLabel = isSell ? "매도" : "매수";
  // 서버가 국내 주식 매도에 거래세를, 요율이 저장된 계좌의 매도에 수수료를 넣는다
  const autoTaxOnConfirm = isSell && confirmable.some((t) => isDomesticMarket(t.market));
  const autoFeeOnConfirm =
    isSell &&
    confirmable.some((t) => {
      const account = accounts.find((a) => a.id === t.account_id);
      return savedTradeFeePct(account, tradeFeeRegion(t.market)) != null;
    });
  const showAccount = !accountId && stockAccounts.length > 1;
  const hasOverseas = shown.some((t) => !isDomesticMarket(t.market));

  return (
    <div
      className={`space-y-5 transition-opacity ${isPlaceholderData ? "opacity-60" : ""}`}
      aria-busy={isPlaceholderData}
    >
      <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
        <div className="flex items-center gap-2">
          {/* 칩 버튼을 직접 만들지 않고 공용 택일 컨트롤로(plans/144 B8) */}
          <SegmentedControl
            ariaLabel="기간 단위"
            options={PERIOD_OPTIONS}
            value={period}
            onChange={changePeriod}
          />
          <div className="flex items-center ml-auto sm:ml-2">
            <button
              type="button"
              onClick={() => move(-1)}
              aria-label="이전 기간"
              className={`${TOUCH_TARGET_MIN} rounded-lg text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-800`}
            >
              <ChevronLeft size={18} />
            </button>
            <span className="min-w-[96px] text-center text-sm font-semibold text-gray-900 dark:text-gray-50">
              {periodLabel}
            </span>
            <button
              type="button"
              onClick={() => move(1)}
              disabled={isCurrent}
              aria-label="다음 기간"
              className={`${TOUCH_TARGET_MIN} rounded-lg text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-800 disabled:opacity-30`}
            >
              <ChevronRight size={18} />
            </button>
          </div>
        </div>
        <select
          value={accountId}
          onChange={(e) => setAccountId(e.target.value)}
          aria-label="계좌 필터"
          className={`${INPUT_SM} w-full sm:w-auto min-w-0`}
        >
          <option value="">전체 증권계좌</option>
          {stockAccounts.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => setModal({ prefill: null })}
          disabled={stockAccounts.length === 0}
          className={`${TOUCH_TARGET_MIN} sm:ml-auto gap-1.5 bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors`}
        >
          <Plus size={16} />
          매매 기록 추가
        </button>
      </div>

      {isLoading ? (
        <SkeletonCard rows={3} />
      ) : isError || !data || !summary ? (
        <div className="card">
          <EmptyState
            title={`기간별 ${sideLabel} 현황을 불러오지 못했습니다.`}
            action={{ label: "다시 시도", onClick: () => void refetch() }}
            compact
          />
        </div>
      ) : (
        <>
          {isSell ? (
            // 프론트가 백엔드보다 먼저 배포되는 몇 분 동안은 응답에 매도 합계가 없다
            data.sell_summary && (
              <SellSummaryCard
                periodLabel={periodLabel}
                summary={data.sell_summary}
                count={shown.length}
              />
            )
          ) : (
            <div className="card">
              <h2 className="text-sm font-medium text-gray-700 dark:text-gray-300 mb-3">
                {periodLabel} 매수 종목 수익
              </h2>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <Stat label="매수 금액" value={fmtKrw(summary.bought_amount_krw)} />
                <Stat label="현재 평가금액" value={fmtKrw(summary.value_krw)} />
                <Stat
                  label="손익"
                  value={fmtSigned(summary.total_pnl_krw, fmtKrw)}
                  className={pnlColor(summary.total_pnl_krw)}
                  sub={
                    summary.realized_pnl_krw !== 0
                      ? `실현 ${fmtSigned(summary.realized_pnl_krw, fmtKrw)} 포함`
                      : undefined
                  }
                />
                <Stat
                  label="수익률"
                  value={fmtPct(summary.return_pct)}
                  className={summary.return_pct != null ? pnlColor(summary.return_pct) : undefined}
                />
              </div>
            </div>
          )}

          {(hasEstimated || (isSell && hasOverseas) || data.tracking_started.length > 0) && (
            <div className="flex gap-2 rounded-xl bg-gray-50 dark:bg-gray-800/60 p-3 text-xs text-gray-500 dark:text-gray-400">
              <Info size={14} className="shrink-0 mt-0.5" />
              <div className="space-y-1">
                {hasEstimated && (
                  <p>
                    <b className="font-medium">추정</b> 항목은 매일 저장되는 보유 수량·평단 변화로
                    계산한 값입니다. 같은 날 사고판 거래나 동기화가 없던 날의 매매는 반영되지 않을
                    수 있어요. 증권사 체결내역과 비교해 확정하면 기록으로 바뀝니다.
                    {isSell &&
                      " 매도 단가는 그날 저장된 현재가이고, 손익은 매도 직전 평균단가 기준 참고값이에요."}
                  </p>
                )}
                {isSell && hasOverseas && (
                  <p>
                    기록한 해외 매도는 절세 탭의 올해 실현손익에 반영됩니다(한국투자 실전 계좌는
                    증권사 값을 씁니다).
                  </p>
                )}
                {data.tracking_started.map((t) => (
                  <p key={t.account_id}>
                    {t.account_name}: {t.since} 이전 기록이 없어 그날 보유분은 기존 보유로 봤어요.
                  </p>
                ))}
              </div>
            </div>
          )}

          {confirmable.length > 1 && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setConfirmingAll(true)}
                disabled={actions.busy}
                className={`${TOUCH_TARGET_MIN} gap-1.5 border border-blue-600 text-blue-600 dark:border-blue-400 dark:text-blue-400 px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-50 dark:hover:bg-blue-950 disabled:opacity-50 transition-colors`}
              >
                <CheckCheck size={16} />
                {`추정 ${sideLabel} ${confirmable.length}건 모두 확정`}
              </button>
            </div>
          )}

          {isSell && shown.length > 0 ? (
            <ul className="card divide-y divide-gray-100 dark:divide-gray-700">
              {shown.map((t) => (
                <TradeRow
                  key={tradeKey(t)}
                  trade={t}
                  showStock
                  showAccount={showAccount}
                  {...actions}
                />
              ))}
            </ul>
          ) : isSell || items.length === 0 ? (
            <div className="card">
              <EmptyState title={`${periodLabel}에 ${sideLabel}한 종목이 없습니다.`} compact />
            </div>
          ) : (
            <ul className="space-y-3">
              {items.map((item) => (
                <PurchaseCard
                  key={`${item.account_id}-${item.ticker}-${item.market}`}
                  item={item}
                  trades={buysOfItem(shown, item)}
                  showAccount={showAccount}
                  {...actions}
                  onRecord={() =>
                    setModal({
                      prefill: {
                        account_id: item.account_id,
                        ticker: item.ticker,
                        market: item.market,
                        name: item.name,
                      },
                    })
                  }
                />
              ))}
            </ul>
          )}
        </>
      )}

      {modal && (
        <Suspense fallback={null}>
          <TradeFormModal
            accounts={stockAccounts}
            prefill={modal.prefill}
            trade={modal.trade}
            defaultSide={side}
            onClose={() => setModal(null)}
          />
        </Suspense>
      )}
      {confirmingAll && (
        <ConfirmModal
          danger={false}
          message={`${periodLabel} 추정 ${sideLabel} ${confirmable.length}건을 기록으로 확정할까요? 날짜와 단가는 보유 종목 변화로 계산한 값이라 실제 체결과 다를 수 있어요.${autoTaxOnConfirm ? " 국내 주식은 증권거래세를 자동으로 계산해 넣어요(ETF 제외)." : ""}${autoFeeOnConfirm ? " 수수료율을 저장한 계좌는 수수료도 자동으로 계산해 넣어요." : ""} 확정한 뒤에도 하나씩 고치거나 지울 수 있습니다.`}
          confirmLabel="모두 확정"
          confirmDisabled={confirmMut.isPending}
          onConfirm={() => confirmMut.mutate(confirmable.map(toConfirmItem))}
          onCancel={() => setConfirmingAll(false)}
        />
      )}
      {pendingDelete && (
        <ConfirmModal
          message={`${pendingDelete.trade_date} ${pendingDelete.name} ${sideLabel} ${pendingDelete.qty.toLocaleString("ko-KR")}주 기록을 삭제할까요? ${pendingDelete.estimated_on ? "삭제하면 다시 추정으로 보여요." : "삭제하면 되돌릴 수 없어요."}`}
          confirmLabel="삭제"
          onConfirm={() => {
            if (pendingDelete.trade_id) deleteMut.mutate(pendingDelete.trade_id);
            setPendingDelete(null);
          }}
          onCancel={() => setPendingDelete(null)}
        />
      )}
    </div>
  );
}

function SellSummaryCard({
  periodLabel,
  summary,
  count,
}: {
  periodLabel: string;
  summary: PeriodPurchaseSummary["sell_summary"];
  count: number;
}) {
  const pnl = summary.realized_pnl_krw;
  return (
    <div className="card">
      <h2 className="text-sm font-medium text-gray-700 dark:text-gray-300 mb-3">
        {periodLabel} 매도 손익
      </h2>
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
        <Stat label="매도 금액" value={fmtKrw(summary.sold_amount_krw)} />
        <Stat
          label="손익"
          value={pnl != null ? fmtSigned(pnl, fmtKrw) : "—"}
          className={pnl != null ? pnlColor(pnl) : undefined}
          sub={
            summary.unknown_pnl_count > 0
              ? `손익을 모르는 ${summary.unknown_pnl_count}건 제외`
              : undefined
          }
        />
        <Stat label="매도 건수" value={`${count}건`} />
      </div>
    </div>
  );
}

function Stat({
  label,
  value,
  className,
  sub,
}: {
  label: string;
  value: string;
  className?: string;
  sub?: string;
}) {
  return (
    <div>
      <p className="text-xs text-gray-500 dark:text-gray-400">{label}</p>
      <p className={`text-base font-bold mt-0.5 ${className ?? "text-gray-900 dark:text-gray-50"}`}>
        {value}
      </p>
      {sub && <p className="text-xs text-gray-400 dark:text-gray-500">{sub}</p>}
    </div>
  );
}
