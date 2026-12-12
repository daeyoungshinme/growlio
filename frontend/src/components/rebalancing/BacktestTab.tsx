import { useId, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { BacktestResult, runBacktest } from "@/api/backtest";
import BacktestResultChart from "@/components/backtest/BacktestResultChart";
import BacktestMetricsTable from "@/components/backtest/BacktestMetricsTable";
import SkeletonCard from "@/components/common/SkeletonCard";
import InfoTip from "@/components/common/InfoTip";
import BacktestDataNotes from "@/components/backtest/BacktestDataNotes";
import { toast } from "@/utils/toast";
import { extractErrorMessage } from "@/utils/error";
import { backtestDefaultEndDate } from "@/constants/defaults";
import { useBacktestDateRange } from "@/hooks/useBacktestDateRange";
import { portfoliosQuery } from "@/api/queryOptions";
import {
  TOUCH_HEIGHT_MIN_MOBILE_ONLY,
  TOUCH_TARGET_COMPACT_MOBILE_ONLY,
} from "@/constants/uiSizes";

const REAL_PORTFOLIO_TIP =
  "지금 보유 종목의 비중(최신 동기화 기준)을 시작일부터 그대로 들고 있었다고 가정한 결과예요. 실제 매매 이력이나 입출금은 반영하지 않고, 합산 제외 계좌는 빠져요. 예수금은 고른 목표에 현금 항목이 있을 때만 현금으로 넣어 비교해요.";

interface Props {
  /** 처음 체크해 둘 포트폴리오 — 분석 패널에서 열면 지금 보는 포트폴리오(plans/64 S3) */
  defaultPortfolioIds?: string[];
}

export default function BacktestTab({ defaultPortfolioIds }: Props = {}) {
  const uid = useId();
  const { data: portfoliosRaw, isLoading } = useQuery(portfoliosQuery);
  const portfolios = useMemo(
    () => (Array.isArray(portfoliosRaw) ? portfoliosRaw : []),
    [portfoliosRaw],
  );

  const { startDate, endDate, activePreset, setStartDate, setEndDate, setPreset } =
    useBacktestDateRange();

  const [backtestSelectedIds, setBacktestSelectedIds] = useState<Set<string>>(
    () => new Set(defaultPortfolioIds),
  );
  const [lastRun, setLastRun] = useState<{ key: string; result: BacktestResult } | null>(null);
  const [includeSpy, setIncludeSpy] = useState(true);
  const [includeReal, setIncludeReal] = useState(true);
  const [reinvestDividends, setReinvestDividends] = useState(true);

  // 결과는 실행한 조건에만 붙인다 — 조건을 바꾸면 옛 결과가 새 조건의 결과처럼 남지 않게(plans/119 C6)
  const paramsKey = JSON.stringify([
    [...backtestSelectedIds].sort(),
    startDate,
    endDate,
    includeSpy,
    includeReal,
    reinvestDividends,
  ]);
  const backtestResult = lastRun?.key === paramsKey ? lastRun.result : null;

  const runMut = useMutation({
    mutationFn: (_key: string) =>
      runBacktest({
        portfolio_ids: Array.from(backtestSelectedIds),
        start_date: startDate,
        end_date: endDate,
        include_spy: includeSpy,
        include_real_portfolio: includeReal,
        reinvest_dividends: reinvestDividends,
      }),
    onSuccess: (data, key) => setLastRun({ key, result: data }),
    onError: (e) => toast(extractErrorMessage(e, "백테스트 실행에 실패했습니다"), "error"),
  });

  // 날짜 칸을 비우면 ""라 `"" < endDate`가 참이 돼 422로 실패했다(plans/119 C6)
  const canRunBacktest =
    startDate !== "" &&
    endDate !== "" &&
    startDate < endDate &&
    (backtestSelectedIds.size > 0 || includeSpy || includeReal);

  if (isLoading) {
    return <SkeletonCard />;
  }

  return (
    <div className="space-y-4">
      <div className="card">
        <div className="space-y-3">
          {portfolios.length > 0 && (
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-xs text-gray-400 dark:text-gray-500 font-medium">
                  포트폴리오 선택
                </span>
                <div className="flex gap-2">
                  <button
                    onClick={() => setBacktestSelectedIds(new Set(portfolios.map((p) => p.id)))}
                    className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} px-1 text-xs text-blue-500 hover:text-blue-700 dark:text-blue-400 dark:hover:text-blue-300`}
                  >
                    전체 선택
                  </button>
                  <button
                    onClick={() => setBacktestSelectedIds(new Set())}
                    className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} px-1 text-xs text-gray-400 hover:text-gray-600 dark:text-gray-500 dark:hover:text-gray-300`}
                  >
                    전체 해제
                  </button>
                </div>
              </div>
              <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                {portfolios.map((p) => (
                  <label
                    key={p.id}
                    className={`${TOUCH_HEIGHT_MIN_MOBILE_ONLY} flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300 cursor-pointer`}
                  >
                    <input
                      type="checkbox"
                      checked={backtestSelectedIds.has(p.id)}
                      onChange={(e) => {
                        const next = new Set(backtestSelectedIds);
                        if (e.target.checked) next.add(p.id);
                        else next.delete(p.id);
                        setBacktestSelectedIds(next);
                      }}
                      className="rounded-sm text-blue-600"
                    />
                    {p.name}
                  </label>
                ))}
              </div>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs text-gray-400 dark:text-gray-500 font-medium mr-1">기간</span>
            {([1, 3, 5, 10] as const).map((y) => (
              <button
                key={y}
                onClick={() => setPreset(y)}
                className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} px-2.5 py-1 text-xs rounded-lg font-medium transition-colors ${
                  activePreset === y
                    ? "bg-blue-600 text-white"
                    : "bg-gray-100 dark:bg-gray-800 text-gray-500 dark:text-gray-400 hover:bg-gray-200 dark:hover:bg-gray-700"
                }`}
              >
                {y}년
              </button>
            ))}
            <button
              onClick={() => setPreset(30)}
              className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} px-2.5 py-1 text-xs rounded-lg font-medium transition-colors ${
                activePreset === 30
                  ? "bg-blue-600 text-white"
                  : "bg-gray-100 dark:bg-gray-800 text-gray-500 dark:text-gray-400 hover:bg-gray-200 dark:hover:bg-gray-700"
              }`}
            >
              최대
            </button>
          </div>
          <div className="flex flex-wrap gap-3">
            <div>
              <label
                htmlFor={`${uid}-start`}
                className="block text-xs text-gray-400 dark:text-gray-500 font-medium mb-1"
              >
                시작일
              </label>
              <input
                id={`${uid}-start`}
                type="date"
                value={startDate}
                max={endDate}
                onChange={(e) => setStartDate(e.target.value)}
                className={`${TOUCH_HEIGHT_MIN_MOBILE_ONLY} border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-3 py-1.5 text-sm focus:outline-hidden focus:ring-2 focus:ring-blue-500`}
              />
            </div>
            <div>
              <label
                htmlFor={`${uid}-end`}
                className="block text-xs text-gray-400 dark:text-gray-500 font-medium mb-1"
              >
                종료일
              </label>
              <input
                id={`${uid}-end`}
                type="date"
                value={endDate}
                min={startDate}
                max={backtestDefaultEndDate()}
                onChange={(e) => setEndDate(e.target.value)}
                className={`${TOUCH_HEIGHT_MIN_MOBILE_ONLY} border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-3 py-1.5 text-sm focus:outline-hidden focus:ring-2 focus:ring-blue-500`}
              />
            </div>
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-2">
            <label
              className={`${TOUCH_HEIGHT_MIN_MOBILE_ONLY} flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300 cursor-pointer`}
            >
              <input
                type="checkbox"
                checked={includeSpy}
                onChange={(e) => setIncludeSpy(e.target.checked)}
                className="rounded-sm text-blue-600"
              />
              S&P 500 포함
            </label>
            <label
              className={`${TOUCH_HEIGHT_MIN_MOBILE_ONLY} flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300 cursor-pointer`}
            >
              <input
                type="checkbox"
                checked={includeReal}
                onChange={(e) => setIncludeReal(e.target.checked)}
                className="rounded-sm text-blue-600"
              />
              현재 보유 비중 그대로
              <InfoTip label="현재 보유 비중 그대로 설명" content={REAL_PORTFOLIO_TIP} />
            </label>
            <label
              className={`${TOUCH_HEIGHT_MIN_MOBILE_ONLY} flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300 cursor-pointer`}
            >
              <input
                type="checkbox"
                checked={reinvestDividends}
                onChange={(e) => setReinvestDividends(e.target.checked)}
                className="rounded-sm text-blue-600"
              />
              배당금 재투자
            </label>
          </div>
          <div className="flex justify-end">
            <button
              onClick={() => {
                setLastRun(null);
                runMut.mutate(paramsKey);
              }}
              disabled={!canRunBacktest || runMut.isPending}
              aria-busy={runMut.isPending}
              className="w-full md:w-auto px-5 py-2 bg-blue-600 text-white text-sm font-medium rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors"
            >
              {runMut.isPending ? "계산 중..." : "▶ 백테스팅 실행"}
            </button>
          </div>
        </div>
        {runMut.isError && (
          <p className="mt-2 text-xs text-red-500">
            백테스팅 중 오류가 발생했습니다. 잠시 후 다시 시도해주세요.
          </p>
        )}
      </div>

      {backtestResult && backtestResult.dates.length > 0 && (
        <div className="card space-y-6">
          <p className="text-xs text-gray-500 dark:text-gray-400">
            원화 기준이에요 — 미국 종목과 S&P 500은 그날 환율로 바꿨고, 목표의 현금 몫은 수익 0으로
            계산했어요.
          </p>
          <BacktestDataNotes result={backtestResult} />
          <BacktestResultChart dates={backtestResult.dates} series={backtestResult.series} />
          <div className="border-t border-gray-100 dark:border-gray-700 pt-4">
            <BacktestMetricsTable metrics={backtestResult.metrics} />
          </div>
        </div>
      )}
      {backtestResult && backtestResult.dates.length === 0 && (
        <div className="card text-center text-sm text-gray-400 dark:text-gray-600 py-8">
          해당 기간의 가격 데이터가 없습니다. 기간을 조정해보세요.
        </div>
      )}
    </div>
  );
}
