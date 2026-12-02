import React, { memo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChevronDown, ChevronRight, ChartNoAxesColumn } from "lucide-react";
import { useThemeStore } from "@/stores/themeStore";
import {
  CHART_TICK_FONT_SIZE,
  chartTickStyle,
  chartTooltipStyle,
  legendOrder,
  stackedTotal,
} from "@/utils/chart";
import { fmtKrw, fmtKrwShort, fmtMonth, fmtPct } from "@/utils/format";
import { pnlColor } from "@/utils/colors";
import { summarizeAllocationHistory } from "@/utils/chartSummary";
import { REAL_ESTATE_ASSET_TYPE } from "@/constants/assets";
import { useAllocationHistory } from "@/hooks/useAllocationHistory";
import { useCollapsible } from "@/hooks/useCollapsible";
import CollapsibleCard from "@/components/common/CollapsibleCard";
import EmptyState from "@/components/common/EmptyState";
import {
  TOUCH_HEIGHT_MIN,
  TOUCH_TARGET_COMPACT_MOBILE_ONLY,
  TOUCH_TARGET_ROW,
} from "@/constants/uiSizes";

const TYPE_COLORS: Record<string, string> = {
  STOCK_DOMESTIC: "#2563EB",
  STOCK_FOREIGN: "#7C3AED",
  STOCK_KIS: "#2563EB",
  STOCK_KIWOOM: "#3B82F6",
  STOCK_TOSS: "#6366F1",
  STOCK_MERITZ: "#818CF8",
  STOCK_OTHER: "#60A5FA",
  BANK_ACCOUNT: "#16A34A",
  DEPOSIT: "#4ADE80",
  [REAL_ESTATE_ASSET_TYPE]: "#D97706",
  CASH_OTHER: "#6B7280",
  CASH_STOCK: "#9CA3AF",
  OTHER: "#A855F7",
};

const DEFAULT_COLOR = "#94A3B8";

/** 전월 대비 증감률(%) — 이전 달이 없거나 0이면 null. 요약 줄과 월별 상세 표가 같이 쓴다 */
function monthOverMonthPct(
  row: { total_krw: number },
  prev: { total_krw: number } | undefined,
): number | null {
  return prev && prev.total_krw > 0
    ? ((row.total_krw - prev.total_krw) / prev.total_krw) * 100
    : null;
}

interface AllocationHistoryChartProps {
  /** 특정 계좌만 필터링해 조회 (미지정 시 전체 계좌 통합) */
  accountId?: string | null;
  /** 접기/펼치기 상태 localStorage 키 (같은 페이지에 여러 인스턴스를 둘 때 충돌 방지용) */
  storageKey?: string;
  /** 접힘 상태를 바깥(AllocationHistoryCard)이 관리할 때 — 펼쳐진 뒤에만 이 청크(recharts)가 로드된다 */
  onCollapse?: () => void;
  title?: string;
}

function AllocationHistoryChart({
  accountId,
  storageKey = "growlio:dashboard:allocationHistoryOpen",
  onCollapse,
  title = "자산 추이",
}: AllocationHistoryChartProps) {
  const isDark = useThemeStore((s) => s.isDark);
  const [ownOpen, toggleOwnOpen] = useCollapsible(() => window.innerWidth >= 1024, storageKey);
  const controlled = onCollapse !== undefined;
  const isOpen = controlled ? true : ownOpen;
  const toggleOpen = controlled ? onCollapse : toggleOwnOpen;
  const [showDetail, setShowDetail] = useState(false);
  const [expandedMonth, setExpandedMonth] = useState<string | null>(null);
  const [months, setMonths] = useState(12);
  const { isLoading, isError, refetch, chartData, allTypes, labelMap, reversedMonthly } =
    useAllocationHistory(months, accountId);

  const { contentStyle, labelStyle, itemStyle } = chartTooltipStyle(isDark);

  if (isLoading) {
    return (
      <div className="card">
        <div className="h-4 w-40 bg-gray-100 dark:bg-gray-800 rounded-sm animate-pulse mb-4" />
        <div className="h-52 bg-gray-50 dark:bg-gray-800 rounded-sm animate-pulse" />
      </div>
    );
  }

  if (isError && !chartData.length) {
    // 조회 실패를 "데이터 없음"으로 보이지 않게 한다(plans/146 C4)
    return (
      <CollapsibleCard icon={ChartNoAxesColumn} title={title} isOpen onToggle={toggleOpen}>
        <EmptyState
          title="자산 추이를 불러오지 못했습니다."
          action={{ label: "다시 시도", onClick: () => void refetch() }}
          compact
        />
      </CollapsibleCard>
    );
  }

  if (!chartData.length) {
    // 사용자가 직접 펼친 경우엔 카드가 사라지지 않게 빈 상태를 보여준다
    if (!controlled) return null;
    return (
      <CollapsibleCard icon={ChartNoAxesColumn} title={title} isOpen onToggle={toggleOpen}>
        <p className="py-6 text-center text-xs text-gray-400 dark:text-gray-500">
          아직 자산 추이 데이터가 없습니다
        </p>
      </CollapsibleCard>
    );
  }

  return (
    <CollapsibleCard
      icon={ChartNoAxesColumn}
      title={title}
      isOpen={isOpen}
      onToggle={toggleOpen}
      collapsedHint={`탭하여 ${months}개월 추이 보기`}
      headerRight={
        isOpen ? (
          <div className="flex gap-1">
            {[3, 6, 12].map((m) => (
              <button
                key={m}
                onClick={() => setMonths(m)}
                className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} text-xs px-2 py-0.5 rounded-md transition-colors ${
                  months === m
                    ? "bg-blue-100 text-blue-600 dark:bg-blue-900/40 dark:text-blue-300"
                    : "text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
                }`}
              >
                {m}개월
              </button>
            ))}
          </div>
        ) : undefined
      }
    >
      <>
        <div
          className="h-[180px] sm:h-[220px]"
          role="img"
          aria-label={summarizeAllocationHistory(reversedMonthly)}
        >
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              accessibilityLayer={false}
              data={chartData}
              margin={{ top: 4, right: 8, left: 0, bottom: 0 }}
            >
              <CartesianGrid
                strokeDasharray="3 3"
                stroke={isDark ? "#374151" : "#F3F4F6"}
                vertical={false}
              />
              <XAxis
                dataKey="month"
                tick={chartTickStyle(isDark)}
                tickLine={false}
                axisLine={false}
                interval="preserveStartEnd"
              />
              <YAxis
                tickFormatter={(v: number) => fmtKrwShort(v)}
                tick={chartTickStyle(isDark)}
                tickLine={false}
                axisLine={false}
                width={52}
              />
              <Tooltip
                contentStyle={contentStyle}
                labelStyle={labelStyle}
                itemStyle={itemStyle}
                cursor={{ fill: isDark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.04)" }}
                labelFormatter={(label, payload) =>
                  `${String(label)} · 합계 ${fmtKrwShort(stackedTotal(payload))}`
                }
                formatter={(value, rawKey) => {
                  const key = String(rawKey ?? "");
                  return [fmtKrwShort(Number(value ?? 0)), labelMap[key] ?? key];
                }}
              />
              <Legend
                itemSorter={legendOrder(allTypes)}
                formatter={(value: string) => labelMap[value] ?? value}
                wrapperStyle={{ fontSize: CHART_TICK_FONT_SIZE }}
              />
              {allTypes.map((type, idx) => (
                <Bar
                  key={type}
                  dataKey={type}
                  stackId="1"
                  fill={TYPE_COLORS[type] ?? DEFAULT_COLOR}
                  radius={idx === allTypes.length - 1 ? [3, 3, 0, 0] : undefined}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>

        <button
          onClick={() => setShowDetail((v) => !v)}
          aria-expanded={showDetail}
          className={`mt-4 w-full flex items-center justify-between ${TOUCH_HEIGHT_MIN} px-3 text-xs text-gray-500 dark:text-gray-400 font-medium hover:bg-gray-50 dark:hover:bg-gray-800 rounded-lg transition-colors`}
        >
          <span>월별 상세</span>
          <ChevronDown
            className={`w-4 h-4 transition-transform duration-200 ${showDetail ? "rotate-180" : ""}`}
          />
        </button>

        {showDetail && (
          // 최대 12개월이라 페이지 안 중첩 스크롤(max-h-96) 없이 펼친다 (docs/plans/67 Phase 3)
          <div className="mt-2 overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-100 dark:border-gray-700">
                  <th className="py-1.5 px-1 sm:px-2 text-left text-xs font-medium text-gray-400 dark:text-gray-500 uppercase whitespace-nowrap">
                    월
                  </th>
                  <th className="py-1.5 px-1 sm:px-2 text-right text-xs font-medium text-gray-400 dark:text-gray-500 uppercase whitespace-nowrap">
                    자산 합계
                  </th>
                  <th className="py-1.5 px-1 sm:px-2 text-right text-xs font-medium text-gray-400 dark:text-gray-500 uppercase whitespace-nowrap">
                    전월 대비
                  </th>
                  <th className="py-1.5 px-1 w-6" />
                </tr>
              </thead>
              <tbody>
                {reversedMonthly.length === 0 ? (
                  <tr>
                    <td
                      colSpan={4}
                      className="py-8 text-center text-gray-300 dark:text-gray-600 text-xs"
                    >
                      데이터 없음
                    </td>
                  </tr>
                ) : (
                  reversedMonthly.map((row, i, arr) => {
                    const prev = arr[i + 1];
                    const change = monthOverMonthPct(row, prev);
                    const isExpanded = expandedMonth === row.month;
                    const toggle = () => setExpandedMonth(isExpanded ? null : row.month);
                    return (
                      <React.Fragment key={row.month}>
                        {/* 행 전체 클릭은 마우스 편의, 키보드·스크린리더는 월 셀의 버튼으로 */}
                        <tr
                          onClick={toggle}
                          className="border-b border-gray-50 dark:border-gray-800 hover:bg-gray-50 dark:hover:bg-gray-800 cursor-pointer"
                        >
                          <td className="px-1 sm:px-2 text-xs text-gray-800 dark:text-gray-200 whitespace-nowrap">
                            <button
                              type="button"
                              aria-expanded={isExpanded}
                              onClick={(e) => {
                                e.stopPropagation();
                                toggle();
                              }}
                              className={`${TOUCH_TARGET_ROW} w-full text-left`}
                            >
                              {fmtMonth(row.month)}
                            </button>
                          </td>
                          <td className="py-2 px-1 sm:px-2 text-xs text-right font-medium text-gray-900 dark:text-gray-50 whitespace-nowrap">
                            {fmtKrw(row.total_krw)}
                          </td>
                          <td className="py-2 px-1 sm:px-2 text-xs text-right whitespace-nowrap">
                            {change != null ? (
                              <span className={`${pnlColor(change)} font-medium`}>
                                {fmtPct(change, 2)}
                              </span>
                            ) : (
                              <span className="text-gray-300 dark:text-gray-600">—</span>
                            )}
                          </td>
                          <td className="py-2 px-1 text-gray-400 dark:text-gray-500">
                            <ChevronRight
                              className={`w-3.5 h-3.5 transition-transform duration-200 ${isExpanded ? "rotate-90" : ""}`}
                            />
                          </td>
                        </tr>
                        {isExpanded && row.allocations.length > 0 && (
                          <tr
                            key={`${row.month}-detail`}
                            className="border-b border-gray-50 dark:border-gray-800 bg-gray-50 dark:bg-gray-800/50"
                          >
                            <td colSpan={4} className="px-3 pt-2 pb-3">
                              <div className="space-y-1.5 pl-2 border-l-2 border-gray-200 dark:border-gray-600 ml-1">
                                {[...row.allocations]
                                  .sort((a, b) => b.amount_krw - a.amount_krw)
                                  .map((alloc) => (
                                    <div
                                      key={alloc.asset_type}
                                      className="flex items-center justify-between gap-2 text-xs"
                                    >
                                      <div className="flex items-center gap-1.5">
                                        <span
                                          className="w-2 h-2 rounded-full shrink-0"
                                          style={{
                                            backgroundColor:
                                              TYPE_COLORS[alloc.asset_type] ?? DEFAULT_COLOR,
                                          }}
                                        />
                                        <span className="text-gray-500 dark:text-gray-400">
                                          {alloc.label}
                                        </span>
                                      </div>
                                      <div className="flex items-center gap-3">
                                        <span className="text-gray-700 dark:text-gray-200 font-medium">
                                          {fmtKrw(alloc.amount_krw)}
                                        </span>
                                        <span className="text-gray-400 dark:text-gray-500 w-11 text-right">
                                          {alloc.weight_pct.toFixed(1)}%
                                        </span>
                                      </div>
                                    </div>
                                  ))}
                              </div>
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        )}
      </>
    </CollapsibleCard>
  );
}

export default memo(AllocationHistoryChart);
