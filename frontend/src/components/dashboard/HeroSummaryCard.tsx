import { memo, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Eye, EyeOff, RefreshCw } from "lucide-react";
import {
  changeBaseLabel,
  fmtFxRate,
  fmtKrw,
  fmtKrwShort,
  fmtPct,
  fmtSigned,
  relativeTime,
} from "@/utils/format";
import { pnlColor, PIE_COLORS } from "@/utils/colors";
import { ASSET_TYPE_LABELS } from "@/constants";
import { TOUCH_HEIGHT_MIN_MOBILE_ONLY, TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import type { DashboardData } from "@/api/dashboard";
import { investPlanUrl, portfolioUrl } from "@/utils/tabUrl";
import MiniDonut from "@/components/common/MiniDonut";

const CASH_TYPES = new Set(["BANK_ACCOUNT", "DEPOSIT", "CASH_OTHER", "CASH_STOCK"]);
interface Props {
  data: DashboardData | undefined;
  exchangeRate: number | null;
  dataUpdatedAt?: number;
  isLoading?: boolean;
  onSync?: () => void;
  syncing?: boolean;
}

export default memo(function HeroSummaryCard({
  data,
  exchangeRate,
  dataUpdatedAt,
  isLoading,
  onSync,
  syncing,
}: Props) {
  // 금액은 기본 숨김, 탭하면 표시 — 남이 화면을 볼 수 있는 상황 대비. 저장하지 않아 홈에 올 때마다 다시 숨김
  const [amountVisible, setAmountVisible] = useState(false);
  const updatedLabel = dataUpdatedAt ? `${relativeTime(dataUpdatedAt)} 업데이트` : null;
  const stockPnl = data?.stock_pnl;

  const allocationChartData = useMemo(() => {
    if (!data) return [];
    const stockItems = data.asset_allocation.filter((item) => item.type.startsWith("STOCK_"));
    const cashItems = data.asset_allocation.filter((item) => CASH_TYPES.has(item.type));
    const otherItems = data.asset_allocation.filter(
      (item) => !item.type.startsWith("STOCK_") && !CASH_TYPES.has(item.type),
    );
    const result = otherItems.map((item) => ({
      name: ASSET_TYPE_LABELS[item.type] ?? item.type,
      value: item.amount_krw,
      pct: item.pct,
    }));
    if (cashItems.length > 0) {
      result.unshift({
        name: "현금",
        value: cashItems.reduce((sum, item) => sum + item.amount_krw, 0),
        pct: cashItems.reduce((sum, item) => sum + item.pct, 0),
      });
    }
    if (stockItems.length > 0) {
      result.unshift({
        name: "주식",
        value: stockItems.reduce((sum, item) => sum + item.amount_krw, 0),
        pct: stockItems.reduce((sum, item) => sum + item.pct, 0),
      });
    }
    return result;
  }, [data]);

  if (isLoading || !data) {
    // 실제 카드 모양(좌: 제목·총액·지표 / 우: 도넛)에 맞춘 스켈레톤
    return (
      <div className="card">
        <div
          role="status"
          aria-label="로딩 중"
          aria-busy="true"
          className="flex items-center gap-4 animate-pulse"
        >
          <div className="flex-1 space-y-2">
            <div className="h-3 w-16 rounded-sm bg-gray-200 dark:bg-gray-700" />
            <div className="h-7 w-32 rounded-sm bg-gray-200 dark:bg-gray-700" />
            <div className="h-4 w-40 rounded-sm bg-gray-200 dark:bg-gray-700" />
          </div>
          <div className="w-24 h-24 rounded-full bg-gray-200 dark:bg-gray-700 shrink-0" />
        </div>
      </div>
    );
  }

  return (
    <div className="card">
      {/* 1행 [지표 | 도넛], 2행 [업데이트 시각 | 범례] — 범례는 항상 도넛 바로 아래 (docs/plans/67 P1-2) */}
      <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-2 sm:gap-x-4 items-center">
        {/* 좌: 제목/금액 + 지표 */}
        <div className="min-w-0 flex flex-col gap-1 sm:gap-2">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-xs text-gray-500 dark:text-gray-400 font-medium">전체 자산</h2>
            <div className="flex items-center gap-1">
              {onSync && (
                <button
                  onClick={onSync}
                  disabled={syncing}
                  className={`lg:hidden -m-1 text-gray-400 hover:text-blue-500 dark:hover:text-blue-400 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors disabled:opacity-50 ${TOUCH_TARGET_MIN_MOBILE_ONLY}`}
                  aria-label="새로고침"
                >
                  <RefreshCw size={15} className={syncing ? "animate-spin" : ""} />
                </button>
              )}
            </div>
          </div>
          {/* 원 단위 전체 금액은 같은 값의 이중 표기라 title로만 제공(U1) — 숨김 중엔 title도 생략 */}
          <button
            type="button"
            onClick={() => setAmountVisible((v) => !v)}
            aria-pressed={amountVisible}
            aria-label={amountVisible ? "전체 자산 금액 숨기기" : "전체 자산 금액 보기"}
            title={
              amountVisible
                ? `${Math.floor(data.total_assets_krw).toLocaleString("ko-KR")}원`
                : undefined
            }
            className={`self-start ${TOUCH_HEIGHT_MIN_MOBILE_ONLY} flex items-center gap-2 text-left rounded-lg text-2xl sm:text-3xl lg:text-4xl font-bold text-gray-900 dark:text-gray-50 focus:outline-hidden focus-visible:ring-2 focus-visible:ring-blue-500`}
          >
            <span>{amountVisible ? fmtKrw(Math.floor(data.total_assets_krw)) : "••••••"}</span>
            {amountVisible ? (
              <EyeOff size={16} className="text-gray-400 dark:text-gray-500 shrink-0" />
            ) : (
              <Eye size={16} className="text-gray-400 dark:text-gray-500 shrink-0" />
            )}
          </button>
          {/* 전일 대비 — 금액은 총액과 함께 숨기고 비율은 항상 보인다(주식 평가손익과 같은 규칙) */}
          {data.daily_change_krw != null && data.daily_change_base_date && (
            <p className="text-xs sm:text-sm tabular-nums">
              <span className="text-gray-500 dark:text-gray-400">
                {changeBaseLabel(data.daily_change_base_date)}{" "}
              </span>
              <span
                className={`font-semibold ${
                  data.daily_change_krw === 0
                    ? "text-gray-400 dark:text-gray-500"
                    : pnlColor(data.daily_change_krw)
                }`}
              >
                {amountVisible ? fmtSigned(data.daily_change_krw, fmtKrw) : "••••••"}
                {data.daily_change_pct != null && ` (${fmtPct(data.daily_change_pct)})`}
              </span>
            </p>
          )}
          <div className="grid grid-cols-2 gap-2 sm:gap-4 pt-1.5 sm:pt-2">
            <div>
              {/* 기준을 화면에 표시 — 주식 평가손익률(매입원가)·목표 연수익률(XIRR)과 구분 (67 P1-1) */}
              <p className="text-xs text-gray-500 dark:text-gray-400 font-medium">
                누적 수익률 <span className="font-normal">(전체 자산)</span>
              </p>
              <p
                className={`text-sm sm:text-lg font-bold ${
                  data.cumulative_return_pct == null
                    ? "text-gray-400 dark:text-gray-500"
                    : pnlColor(data.cumulative_return_pct)
                }`}
              >
                {fmtPct(data.cumulative_return_pct)}
              </p>
            </div>
            <div>
              <p className="text-xs text-gray-500 dark:text-gray-400 font-medium">환율(USD/KRW)</p>
              <p className="text-sm font-semibold text-gray-800 dark:text-gray-200">
                {exchangeRate ? fmtFxRate(exchangeRate) : "—"}
              </p>
            </div>
          </div>
          {stockPnl && stockPnl.total_stock_krw > 0 && (
            <Link to={portfolioUrl()} className={`block ${TOUCH_HEIGHT_MIN_MOBILE_ONLY} pt-1.5`}>
              <span className="block text-xs text-gray-500 dark:text-gray-400 font-medium">
                주식 평가손익 <span className="font-normal">(매입원가 대비)</span>
              </span>
              <span
                className={`block text-sm font-semibold tabular-nums ${
                  stockPnl.unrealized_pnl_krw === 0
                    ? "text-gray-400 dark:text-gray-500"
                    : pnlColor(stockPnl.unrealized_pnl_krw)
                }`}
              >
                {amountVisible ? `${fmtSigned(stockPnl.unrealized_pnl_krw, fmtKrw)}` : "••••••"} (
                {fmtPct(stockPnl.return_pct, 1)})
              </span>
            </Link>
          )}
          {data.fx_gain && (
            <Link
              to={investPlanUrl("환전")}
              className={`block ${TOUCH_HEIGHT_MIN_MOBILE_ONLY} pt-1.5`}
            >
              <span className="block text-xs text-gray-500 dark:text-gray-400 font-medium">
                환차손익 <span className="font-normal">(평균 환전 환율 대비)</span>
              </span>
              <span
                className={`block text-sm font-semibold tabular-nums ${pnlColor(data.fx_gain.total_gain_krw)}`}
              >
                {amountVisible ? fmtSigned(data.fx_gain.total_gain_krw, fmtKrw) : "••••••"} (
                {fmtPct(data.fx_gain.gain_pct, 1)})
              </span>
            </Link>
          )}
        </div>

        {/* 우: 도넛 */}
        <div className="w-32 h-32 sm:w-[180px] sm:h-44 lg:w-[196px] lg:h-48 xl:w-[208px]">
          {allocationChartData.length > 0 ? (
            <MiniDonut data={allocationChartData} hideValues={!amountVisible} />
          ) : (
            <div className="flex items-center justify-center w-full h-full text-gray-400 dark:text-gray-500 text-xs text-center">
              자산 데이터 없음
            </div>
          )}
        </div>

        {updatedLabel && (
          <p className="text-xs text-gray-400 dark:text-gray-500 sm:self-end">{updatedLabel}</p>
        )}

        {/* 범례: 비중만 표시 — 금액은 자산 탭과 중복이라 sm+에서만 (67 P1-2).
            모바일 max-w-40: 2항목은 한 줄, 그 이상은 도넛 폭 근처에서 줄바꿈(지표 열을 밀어내지 않게) */}
        {allocationChartData.length > 0 && (
          <ul className="col-start-2 justify-self-center max-w-40 flex flex-wrap justify-center gap-x-2 gap-y-1 sm:max-w-none sm:justify-self-stretch sm:grid sm:grid-cols-2 sm:gap-x-1.5 sm:gap-y-0.5">
            {allocationChartData.map((item, i) => (
              <li key={i} className="flex items-center gap-1 min-w-0">
                <span
                  className="inline-block w-2.5 h-2.5 rounded-xs shrink-0"
                  style={{ backgroundColor: PIE_COLORS[i % PIE_COLORS.length] }}
                />
                <span className="text-xs text-gray-600 dark:text-gray-400 leading-tight truncate min-w-0">
                  {item.name} {item.pct.toFixed(0)}%
                  {amountVisible && (
                    <span className="hidden sm:inline text-gray-500 ml-0.5">
                      · {fmtKrwShort(item.value)}
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
});
