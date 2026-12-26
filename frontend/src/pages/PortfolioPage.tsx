import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef, useState, lazy, Suspense } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CalendarRange, ChevronRight, RefreshCw, X } from "lucide-react";
import Tabs from "@/components/common/Tabs";
import { syncAccount, syncAllAccounts } from "@/api/assets";
import { useSyncStore } from "@/stores/syncStore";
import { useDividendData } from "@/hooks/useDividendData";
import StockHoldingsTable from "@/components/assets/StockHoldingsTable";
import HorizonSummaryCard from "@/components/portfolio/HorizonSummaryCard";
import AllocationHistoryCard from "@/components/dashboard/AllocationHistoryCard";
import DividendTab from "@/components/portfolio/DividendTab";
import { fmtFxRate, fmtKrw, fmtPct, fmtSigned, relativeTime } from "@/utils/format";
import {
  invalidateAccountListData,
  invalidateSyncData,
  refetchActiveData,
} from "@/utils/queryInvalidation";
import { mergeSyncFailures, syncFailureKey } from "@/utils/syncFailures";
import { useRegisterRefresh } from "@/hooks/useRegisterRefresh";
import { useSwipeTabs } from "@/hooks/useSwipeNavigation";
import { toast } from "@/utils/toast";
import { extractErrorMessage } from "@/utils/error";
import { pnlColor } from "@/utils/colors";
import { investPlanUrl } from "@/utils/tabUrl";
import { defaultAnnualReportYear } from "@/utils/annualReport";
import SkeletonCard from "@/components/common/SkeletonCard";
import ErrorBoundary from "@/components/ErrorBoundary";
import { REFETCH_INTERVAL } from "@/constants/queryConfig";
import { isNativePlatform } from "@/utils/platform";
import { PORTFOLIO_TABS } from "@/constants/tabs";
import {
  TOUCH_HEIGHT_MIN,
  TOUCH_TARGET_MIN_MOBILE_ONLY,
  TOUCH_TARGET_COMPACT_MOBILE_ONLY,
} from "@/constants/uiSizes";
import { SELECT_SM } from "@/constants/inputStyles";
import type { HoldingOrderActions } from "@/components/assets/stockHoldings/holdings";
import type { OrderHolding, OrderSide, OrderStock } from "@/components/assets/order/directOrder";
import {
  horizonTaggedAccounts,
  isOrderExecutableAccount,
  isPortfolioAccount,
  isStockAccount,
  isSyncableAccount,
  SYNC_PAUSED_MESSAGE,
} from "@/utils/accounts";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  accountsQuery,
  dailyChangesQuery,
  fxGainQuery,
  portfolioOverviewQuery,
} from "@/api/queryOptions";
import PageLoadError from "@/components/common/PageLoadError";

const AllocationCard = lazy(() => import("../components/portfolio/AllocationCard"));
const DirectOrderModal = lazy(() => import("../components/assets/order/DirectOrderModal"));

/** 주문 창 대상 — 보유 행에서 열면 종목·방향, "종목 매수"면 빈 검색(initial 없음) */
type OrderTarget = { initial: { stock: OrderStock; side: OrderSide } | null };

const SYNC_BUTTON_CLASS = `${TOUCH_TARGET_MIN_MOBILE_ONLY} gap-1.5 px-3 py-1.5 text-sm border border-blue-300 dark:border-blue-700 text-blue-600 dark:text-blue-400 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-950 disabled:opacity-50 transition-colors`;
/** 자산탭 계좌별 추이 카드 접힘 상태 — 홈 카드와 따로(기본 접힘) */
const ASSETS_HISTORY_OPEN_KEY = "growlio:assets:allocationHistoryOpen";
const TABS = PORTFOLIO_TABS;
type Tab = (typeof TABS)[number];

export default function PortfolioPage() {
  const qc = useQueryClient();

  // 당겨서 새로고침은 화면에 붙은 쿼리만 — sync 무효화는 화면 밖 무거운 쿼리까지 stale로 만든다(plans/126 C2)
  const handleRefresh = useCallback(async () => {
    await refetchActiveData(qc);
  }, [qc]);
  useRegisterRefresh(handleRefresh);

  const [searchParams, setSearchParams] = useSearchParams();
  const rawTab = searchParams.get("portfolioTab");

  const tab: Tab = TABS.includes(rawTab as Tab) ? (rawTab as Tab) : TABS[0];

  const handleTabChange = useCallback(
    (next: Tab) => {
      setSearchParams(
        (prev) => {
          prev.set("portfolioTab", next);
          return prev;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );

  const selectedAccountId = searchParams.get("account") || null;

  const handleAccountChange = useCallback(
    (next: string) => {
      setSearchParams(
        (prev) => {
          if (next) prev.set("account", next);
          else prev.delete("account");
          return prev;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );
  const isSyncingAll = useSyncStore((s) => s.isSyncingAll);
  const syncDone = useSyncStore((s) => s.done);
  const syncTotal = useSyncStore((s) => s.total);
  const startSyncAll = useSyncStore((s) => s.startSyncAll);
  const storeFailures = useSyncStore((s) => s.failedAccounts);
  const dismissedFailures = useSyncStore((s) => s.dismissedFailures);
  const removeFailedAccount = useSyncStore((s) => s.removeFailedAccount);
  const dismissFailedAccounts = useSyncStore((s) => s.dismissFailedAccounts);
  const [retryingAccountId, setRetryingAccountId] = useState<string | null>(null);
  const [isSyncingSelected, setIsSyncingSelected] = useState(false);
  const [orderTarget, setOrderTarget] = useState<OrderTarget | null>(null);

  const tabContentRef = useRef<HTMLDivElement>(null);
  useSwipeTabs(tabContentRef, TABS, tab, handleTabChange);

  const { data: accountsList } = useQuery(accountsQuery);
  const accountOptions = useMemo(
    () => (accountsList ?? []).filter((a) => isStockAccount(a.asset_type)),
    [accountsList],
  );
  const failedAccounts = useMemo(
    () => mergeSyncFailures(accountsList ?? [], storeFailures, dismissedFailures),
    [accountsList, storeFailures, dismissedFailures],
  );
  const selectedAccount = useMemo(
    () => accountOptions.find((a) => a.id === selectedAccountId) ?? null,
    [accountOptions, selectedAccountId],
  );
  const canSyncSelected =
    !!selectedAccount &&
    isSyncableAccount(selectedAccount.data_source) &&
    !selectedAccount.sync_paused;
  const pausedAccounts = accountOptions.filter((a) => a.sync_paused);

  const { data, isLoading, error, refetch, isPlaceholderData } = useQuery({
    ...portfolioOverviewQuery(selectedAccountId),
    // 계좌를 바꿀 때 페이지 전체(계좌 선택 포함)가 스켈레톤으로 바뀌지 않게 이전 결과를 흐리게 남긴다(plans/125 E8)
    placeholderData: keepPreviousData,
    refetchInterval: isNativePlatform() ? false : REFETCH_INTERVAL.PORTFOLIO,
  });

  // 등락률은 외부 시세라 overview와 따로 늦게 — 종목 현황 탭에서만
  const { data: dayChangeMap } = useQuery({ ...dailyChangesQuery, enabled: tab === "종목 현황" });

  const { data: fxGain } = useQuery(fxGainQuery(selectedAccountId));

  // 배당 조회는 종목마다 외부 배당 체인을 탈 수 있다 — 콜드 서버에서 overview와 다투지 않게 그 뒤에(plans/213 C3)
  const {
    dividendPositions: dividendData,
    dividendSummary: divSummary,
    dividendByTicker,
    isLoading: divLoading,
    isError: divError,
    retry: retryDividends,
  } = useDividendData(data !== undefined, selectedAccountId, tab === "배당");

  const handleSyncAll = async () => {
    try {
      const { total } = await syncAllAccounts();
      startSyncAll(total);
    } catch (e) {
      toast(extractErrorMessage(e, "전체 동기화를 시작하지 못했습니다"), "error");
    }
  };

  const handleRetryFailedAccount = async (accountId: string) => {
    setRetryingAccountId(accountId);
    try {
      await syncAccount(accountId);
      await invalidateSyncData(qc);
      removeFailedAccount(accountId);
      toast("동기화 완료", "success");
    } catch (e) {
      void invalidateAccountListData(qc); // 서버에 새로 기록된 실패 사유를 받는다
      toast(extractErrorMessage(e, "계좌 동기화에 실패했습니다"), "error");
    } finally {
      setRetryingAccountId(null);
    }
  };

  const handleSyncSelected = async () => {
    if (!selectedAccount) return;
    setIsSyncingSelected(true);
    try {
      await syncAccount(selectedAccount.id);
      await invalidateSyncData(qc);
      removeFailedAccount(selectedAccount.id);
      toast("동기화 완료", "success");
    } catch (e) {
      void invalidateAccountListData(qc);
      toast(extractErrorMessage(e, "계좌 동기화에 실패했습니다"), "error");
    } finally {
      setIsSyncingSelected(false);
    }
  };

  // StockHoldingsTable이 memo라 매 렌더 새 객체를 넘기면 표 전체가 다시 그려진다
  const dividendMap = useMemo(
    () => Object.fromEntries(dividendData.map((d) => [`${d.ticker}-${d.market}`, d])),
    [dividendData],
  );

  const stockAccounts = useMemo(
    () => data?.accounts.filter((a) => isPortfolioAccount(a.asset_type)) ?? [],
    [data],
  );

  // 계좌별 직접 주문(plans/208) — 주문 가능한 계좌 하나를 골랐을 때만. 전체 보기는 어느 계좌 주문인지 모호하다
  const orderAccount =
    selectedAccount && isOrderExecutableAccount(selectedAccount.asset_type)
      ? selectedAccount
      : null;
  const orderHoldings = useMemo<OrderHolding[]>(
    () =>
      orderAccount
        ? (data?.all_positions ?? [])
            .filter((p) => p.account_id === orderAccount.id)
            .map((p) => ({
              ticker: p.ticker,
              name: p.name,
              market: p.market,
              qty: p.qty,
              avgPrice: p.avg_price,
              avgPriceUsd: p.avg_price_usd,
            }))
        : [],
    [data, orderAccount],
  );
  // 버튼이 없는 이유 — 전체 보기에선 계좌를 고르라고, 토스·수기 계좌면 주문 불가라고 알린다
  const hasOrderableAccount = accountOptions.some((a) => isOrderExecutableAccount(a.asset_type));
  const orderHint = !hasOrderableAccount
    ? undefined
    : !selectedAccount
      ? "위에서 한국투자·키움·메리츠 계좌를 선택하면 종목을 바로 매수·매도할 수 있어요"
      : orderAccount
        ? undefined
        : "이 계좌는 앱에서 주문할 수 없어요(한국투자·키움·메리츠 연동 계좌만 가능)";
  // StockHoldingsTable이 memo라 계좌가 바뀔 때만 새 객체를 만든다
  const orderActions = useMemo<HoldingOrderActions | undefined>(
    () =>
      orderAccount
        ? {
            onOrder: (agg, side) =>
              setOrderTarget({
                initial: {
                  stock: { ticker: agg.ticker, name: agg.name, market: agg.market },
                  side,
                },
              }),
            onNewBuy: () => setOrderTarget({ initial: null }),
          }
        : undefined,
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 계좌 id가 같으면 같은 동작이다
    [orderAccount?.id],
  );

  // overview가 오기 전에도 계좌 선택·갱신 버튼·실패 배너·하위 탭은 계좌 목록만으로 그린다 — 콜드 서버에서 overview
  // 하나가 페이지 전체를 스켈레톤으로 막았다(plans/213 C3). 값 자리만 스켈레톤
  if (!isLoading && (error || !data))
    return <PageLoadError message="데이터를 불러오지 못했습니다" onRetry={() => void refetch()} />;

  const hasHorizonTags =
    !!data &&
    horizonTaggedAccounts(data.accounts).some(
      (a) => !!selectedAccountId || a.include_in_total !== false,
    );
  // 전체 보기에선 서버가 합산 제외 계좌를 합계·보유종목에서 뺀다(plans/144 A2) — 빠진 사실을 알린다
  const excludedCount = selectedAccountId
    ? 0
    : stockAccounts.filter((a) => a.include_in_total === false).length;
  const reportYear = defaultAnnualReportYear(new Date());
  const stockSharePct =
    data && data.total_assets_krw > 0 ? (data.total_stock_krw / data.total_assets_krw) * 100 : null;

  // 모바일은 좁은 헤더에 맞춰 짧은 라벨을 보이고, 접근 이름(aria-label)은 전체 문구를 유지한다.
  const syncAction = selectedAccount
    ? {
        // 수동 계좌는 비활성 사유가 title로만 있어 터치에서 안 보였다 — 누르면 사유를 토스트로 (plans/102 B2)
        onClick: canSyncSelected
          ? handleSyncSelected
          : () =>
              toast(
                selectedAccount.sync_paused
                  ? SYNC_PAUSED_MESSAGE
                  : "수동 계좌는 갱신할 수 없어요. 계좌관리에서 직접 수정해 주세요",
                "info",
              ),
        disabled: isSyncingSelected,
        unavailable: !canSyncSelected,
        spinning: isSyncingSelected,
        label: isSyncingSelected ? "갱신 중..." : "선택 계좌 갱신",
        shortLabel: isSyncingSelected ? "갱신 중" : "갱신",
      }
    : {
        onClick: handleSyncAll,
        disabled: isSyncingAll,
        unavailable: false,
        spinning: isSyncingAll,
        label: isSyncingAll ? `${syncDone}/${syncTotal} 갱신 중...` : "증권사에서 전체 갱신",
        shortLabel: isSyncingAll ? `${syncDone}/${syncTotal}` : "갱신",
      };

  return (
    <div
      className={`space-y-6 transition-opacity ${isPlaceholderData ? "opacity-60" : ""}`}
      aria-busy={isPlaceholderData}
    >
      {/* 상단 요약 */}
      <div className="bg-white dark:bg-gray-900 rounded-2xl border border-gray-200 dark:border-gray-700 p-4 sm:p-5">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <p className="text-xs tracking-wide uppercase font-semibold text-gray-400 dark:text-gray-500">
            주식 총평가액
          </p>
          <div className="flex items-center gap-2 min-w-0">
            {accountOptions.length > 0 && (
              <select
                value={selectedAccountId ?? ""}
                onChange={(e) => handleAccountChange(e.target.value)}
                className={`${SELECT_SM} min-w-0 max-w-40 sm:max-w-none truncate`}
                aria-label="계좌 선택"
              >
                <option value="">
                  전체 계좌 ({data ? stockAccounts.length : accountOptions.length}개)
                </option>
                {accountOptions.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            )}
            <button
              onClick={syncAction.onClick}
              disabled={syncAction.disabled}
              aria-label={syncAction.label}
              aria-disabled={syncAction.unavailable || undefined}
              className={`${SYNC_BUTTON_CLASS} shrink-0 ${syncAction.unavailable ? "opacity-50" : ""}`}
            >
              <RefreshCw size={14} className={syncAction.spinning ? "animate-spin" : ""} />
              <span className="sm:hidden">{syncAction.shortLabel}</span>
              <span className="hidden sm:inline">{syncAction.label}</span>
            </button>
          </div>
        </div>
        {data ? (
          <>
            <p className="text-2xl sm:text-3xl font-bold mt-1 leading-tight tabular-nums text-blue-600 dark:text-blue-400">
              {fmtKrw(data.total_stock_krw)}
            </p>
            <p
              className={`mt-2 text-sm font-semibold tabular-nums ${pnlColor(data.unrealized_pnl_krw)}`}
            >
              평가손익 <span>{fmtSigned(data.unrealized_pnl_krw, fmtKrw)}</span> (
              <span>{fmtPct(data.stock_return_pct)}</span>)
            </p>
            {fxGain?.total_gain_krw != null && fxGain.avg_rate != null && (
              <p className="mt-0.5 text-sm tabular-nums">
                <Link
                  to={investPlanUrl("환전")}
                  className="text-gray-500 dark:text-gray-400 hover:underline"
                >
                  환차손익{" "}
                  <span className={`font-semibold ${pnlColor(fxGain.total_gain_krw)}`}>
                    {fmtSigned(fxGain.total_gain_krw, fmtKrw)}
                  </span>{" "}
                  · 평균 {fmtFxRate(fxGain.avg_rate)}
                </Link>
              </p>
            )}
          </>
        ) : (
          <div role="status" aria-label="로딩 중" aria-busy="true" className="mt-2 space-y-2">
            <div className="h-8 w-40 bg-gray-200 dark:bg-gray-700 rounded-sm animate-pulse" />
            <div className="h-4 w-32 bg-gray-200 dark:bg-gray-700 rounded-sm animate-pulse" />
          </div>
        )}
        {data && (stockSharePct !== null || data.total_non_stock_krw > 0 || excludedCount > 0) && (
          <p className="mt-0.5 text-xs text-gray-400 dark:text-gray-500">
            {[
              stockSharePct !== null && `전체 자산 중 ${stockSharePct.toFixed(1)}%`,
              data.total_non_stock_krw > 0 &&
                `현금·부동산 등 ${fmtKrw(data.total_non_stock_krw)} 별도`,
              excludedCount > 0 && `합산 제외 계좌 ${excludedCount}개는 빠짐`,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        )}
        {/* 특정 계좌 선택 시 overview.accounts가 해당 계좌 1건으로 축소되어
            상단 "주식 총평가액"과 동일한 값만 나오므로 전체 계좌 뷰에서만 표시 */}
        {data && !selectedAccountId && hasHorizonTags && (
          <div className="mt-3 pt-3 border-t border-gray-100 dark:border-gray-700">
            <HorizonSummaryCard overview={data} accountSelected={!!selectedAccountId} />
          </div>
        )}
        {pausedAccounts.length > 0 && (
          <div className="mt-3 pt-3 border-t border-gray-100 dark:border-gray-700 text-xs text-amber-700 dark:text-amber-400">
            <p>키움 계좌는 로컬 PC에서만 동기화해요. 아래 시각의 잔고로 계산했어요.</p>
            <ul className="mt-1 space-y-0.5">
              {pausedAccounts.map((a) => (
                <li key={a.id}>
                  {a.name} ·{" "}
                  {a.last_synced_at
                    ? `${relativeTime(a.last_synced_at)} 동기화`
                    : "동기화 기록 없음"}
                </li>
              ))}
            </ul>
          </div>
        )}
        {failedAccounts.length > 0 && !isSyncingAll && (
          <div className="mt-3 pt-3 border-t border-gray-100 dark:border-gray-700">
            <div className="rounded-xl border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950 p-3">
              <div className="flex items-start justify-between gap-2">
                <p className="text-sm font-medium text-red-700 dark:text-red-400">
                  {failedAccounts.length}개 계좌 동기화 실패
                </p>
                <button
                  onClick={() => dismissFailedAccounts(failedAccounts.map(syncFailureKey))}
                  aria-label="닫기"
                  className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} -m-1 text-red-400 hover:text-red-600 dark:hover:text-red-300 rounded-lg transition-colors`}
                >
                  <X size={14} />
                </button>
              </div>
              <ul className="mt-2 space-y-1.5">
                {failedAccounts.map((a) => (
                  <li
                    key={a.account_id}
                    className="flex items-center justify-between gap-2 text-xs"
                  >
                    <span className="min-w-0 flex-1">
                      <span className="font-medium text-gray-700 dark:text-gray-200">
                        {a.account_name}
                      </span>
                      <span className="block break-words text-red-600 dark:text-red-400">
                        {a.error}
                      </span>
                    </span>
                    <button
                      onClick={() => handleRetryFailedAccount(a.account_id)}
                      disabled={retryingAccountId === a.account_id}
                      className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} shrink-0 px-2 text-xs border border-red-300 dark:border-red-700 text-red-600 dark:text-red-400 rounded-lg hover:bg-red-100 dark:hover:bg-red-900 disabled:opacity-50 transition-colors`}
                    >
                      {retryingAccountId === a.account_id ? "재시도 중..." : "다시 시도"}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </div>

      {/* 연간 결산 진입점(plans/268 C) — 예전엔 계좌관리 › 내역 안에만 있었다. 1·2월엔 지난해, 그 밖엔 올해 누적 */}
      <Link
        to={`/annual-report?year=${reportYear}`}
        className={`${TOUCH_HEIGHT_MIN} flex items-center justify-between gap-2 rounded-lg bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-700 px-3 text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-800`}
      >
        <span className="inline-flex items-center gap-2">
          <CalendarRange size={16} className="text-blue-500" aria-hidden="true" />
          {reportYear}년 투자 결산 보기
        </span>
        <ChevronRight size={16} className="text-gray-400" aria-hidden="true" />
      </Link>

      {/* 탭 */}
      <div>
        {/* 상위 "투자현황/계좌관리"가 pill이라 하위 탭은 밑줄형으로 위계를 구분한다 */}
        <Tabs tabs={TABS} activeTab={tab} onChange={handleTabChange} variant="underline" />
      </div>

      <div ref={tabContentRef}>
        {!data && (
          <div className="space-y-4">
            <SkeletonCard rows={5} height="h-4" />
            <SkeletonCard rows={3} height="h-4" />
          </div>
        )}
        {data && tab === "종목 현황" && (
          <ErrorBoundary variant="section">
            <div className="space-y-4">
              <Suspense fallback={<SkeletonCard rows={3} height="h-10" />}>
                <AllocationCard overview={data} accountId={selectedAccountId} />
              </Suspense>
              <StockHoldingsTable
                positions={data.all_positions}
                dividendMap={dividendMap}
                dayChangeMap={dayChangeMap}
                divLoading={divLoading}
                divError={divError}
                orderActions={orderActions}
                orderHint={orderHint}
              />
              {/* 계좌를 골랐을 때만 — 전체 합산 추이는 홈 카드와 같아 두지 않는다(plans/144 C1).
                  접힌 동안은 차트 청크·이력을 받지 않는다 */}
              {selectedAccount && (
                <AllocationHistoryCard
                  key={selectedAccount.id}
                  accountId={selectedAccount.id}
                  title={`${selectedAccount.name} 추이`}
                  storageKey={ASSETS_HISTORY_OPEN_KEY}
                  defaultOpen={() => false}
                />
              )}
            </div>
          </ErrorBoundary>
        )}

        {data && tab === "배당" && (
          <ErrorBoundary variant="section">
            <DividendTab
              dividendData={dividendData}
              dividendMap={dividendMap}
              divLoading={divLoading}
              divError={divError}
              onRetry={retryDividends}
              divSummary={divSummary}
              dividendByTicker={dividendByTicker}
              totalInvestedKrw={data?.total_invested_krw}
            />
          </ErrorBoundary>
        )}
      </div>
      {orderTarget && orderAccount && (
        <Suspense fallback={null}>
          <DirectOrderModal
            key={orderAccount.id}
            account={orderAccount}
            holdings={orderHoldings}
            initial={orderTarget.initial}
            onClose={() => setOrderTarget(null)}
          />
        </Suspense>
      )}
    </div>
  );
}
