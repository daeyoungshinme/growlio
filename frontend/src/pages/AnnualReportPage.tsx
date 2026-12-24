import { useId } from "react";
import { ArrowLeft } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fetchAnnualReport, type AnnualReport } from "@/api/reports";
import EmptyState from "@/components/common/EmptyState";
import PageLoadError from "@/components/common/PageLoadError";
import SkeletonCard from "@/components/common/SkeletonCard";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";
import { LABEL_SM, SELECT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_ROW } from "@/constants/uiSizes";
import { useThemeStore } from "@/stores/themeStore";
import { chartTickStyle, chartTooltipStyle } from "@/utils/chart";
import { pnlColor } from "@/utils/colors";
import { fmtKrw, fmtKrwOrDash, fmtKrwShort, fmtPct } from "@/utils/format";
import { assetManagementUrl } from "@/utils/tabUrl";
import {
  annualReportYears,
  defaultAnnualReportYear,
  monthLabel,
  signedKrw,
} from "@/utils/annualReport";

function StatRow({
  label,
  value,
  className,
}: {
  label: string;
  value: string;
  className?: string;
}) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-2">
      <span className="text-sm text-gray-500 dark:text-gray-400">{label}</span>
      <span
        className={`text-sm font-semibold tabular-nums ${className ?? "text-gray-900 dark:text-gray-100"}`}
      >
        {value}
      </span>
    </div>
  );
}

function SummaryCard({ report }: { report: AnnualReport }) {
  const gain = report.market_gain_krw;
  return (
    <section className="card divide-y divide-gray-100 dark:divide-gray-700/60">
      <div className="pb-3">
        <p className={LABEL_SM}>
          {report.start_month ? monthLabel(report.start_month) : "—"} →{" "}
          {report.end_month ? monthLabel(report.end_month) : "—"}
          {report.is_partial ? " (진행 중)" : ""}
        </p>
        <p className="mt-1 text-lg font-bold text-gray-900 dark:text-gray-100 tabular-nums">
          {fmtKrwOrDash(report.start_total_krw)} → {fmtKrwOrDash(report.end_total_krw)}
        </p>
      </div>
      <div>
        <StatRow label="순입금(입금 − 출금)" value={signedKrw(report.net_deposit_krw)} />
        <StatRow
          label="시장 손익(자산 변화 − 순입금)"
          value={gain == null ? "—" : signedKrw(gain)}
          className={gain == null ? undefined : pnlColor(gain)}
        />
        <StatRow
          label="기간 수익률"
          value={fmtPct(report.return_pct)}
          className={report.return_pct == null ? undefined : pnlColor(report.return_pct)}
        />
      </div>
      <div>
        <StatRow label="배당 수령" value={fmtKrw(report.dividend_krw)} />
        <StatRow label="이자 수령" value={fmtKrw(report.interest_krw)} />
        <StatRow label="매도 금액" value={fmtKrw(report.sold_amount_krw)} />
        <StatRow
          label="실현손익"
          value={report.realized_pnl_krw == null ? "—" : signedKrw(report.realized_pnl_krw)}
          className={
            report.realized_pnl_krw == null ? undefined : pnlColor(report.realized_pnl_krw)
          }
        />
        {report.unknown_pnl_count > 0 && (
          <p className={`${LABEL_SM} pb-2`}>
            매도 {report.unknown_pnl_count}건은 매수 단가를 몰라 실현손익에서 뺐습니다.
          </p>
        )}
      </div>
      <p className={`${LABEL_SM} pt-3`}>
        월별 값은 그달 마지막 동기화 값입니다(월말 값이 아님). 수익률은 입출금 시점을 반영한 기간
        수익률로, 연환산하지 않았습니다.
      </p>
    </section>
  );
}

function MonthlyChart({ report }: { report: AnnualReport }) {
  const isDark = useThemeStore((s) => s.isDark);
  const data = report.months.map((m) => ({
    name: `${Number(m.month.slice(5))}월`,
    gain: m.market_gain_krw ?? 0,
    missing: m.market_gain_krw == null,
  }));
  const known = report.months.filter((m) => m.market_gain_krw != null);
  const summary = known.length
    ? `${report.year}년 월별 시장 손익: ${known.map((m) => `${monthLabel(m.month)} ${signedKrw(m.market_gain_krw ?? 0)}`).join(", ")}`
    : `${report.year}년 월별 시장 손익: 데이터 없음`;
  return (
    <section className="card">
      <h2 className="font-semibold text-gray-800 dark:text-gray-200 mb-1">월별 시장 손익</h2>
      <p className={`${LABEL_SM} mb-3`}>
        {report.best_month && report.worst_month
          ? `가장 좋았던 달 ${monthLabel(report.best_month)} · 가장 나빴던 달 ${monthLabel(report.worst_month)}`
          : "전월 기록이 있는 달만 계산합니다."}
      </p>
      <div role="img" aria-label={summary}>
        <ResponsiveContainer width="100%" height={200}>
          <BarChart
            accessibilityLayer={false}
            data={data}
            margin={{ top: 4, right: 8, left: 0, bottom: 0 }}
          >
            <XAxis dataKey="name" tick={chartTickStyle(isDark)} axisLine={false} tickLine={false} />
            <YAxis
              tickFormatter={(v: number) => fmtKrwShort(v)}
              tick={chartTickStyle(isDark)}
              axisLine={false}
              tickLine={false}
              width={48}
            />
            <Tooltip
              formatter={(value, _name, item) =>
                item?.payload?.missing
                  ? ["기록 없음", "시장 손익"]
                  : [signedKrw(Number(value ?? 0)), "시장 손익"]
              }
              cursor={{ fill: isDark ? "rgba(255,255,255,0.05)" : "rgba(0,0,0,0.04)" }}
              {...chartTooltipStyle(isDark)}
            />
            <Bar dataKey="gain" radius={[4, 4, 0, 0]}>
              {data.map((d) => (
                // 한국 관례: 이익 빨강·손실 파랑(pnlColor와 같은 색)
                <Cell key={d.name} fill={d.gain >= 0 ? "#EF4444" : "#3B82F6"} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function MonthlyTable({ report }: { report: AnnualReport }) {
  return (
    <section className="card overflow-x-auto">
      <h2 className="font-semibold text-gray-800 dark:text-gray-200 mb-3">월별 내역</h2>
      <table className="w-full text-sm tabular-nums">
        <thead>
          <tr className="text-xs text-gray-500 dark:text-gray-400">
            <th className="text-left font-medium py-1">월</th>
            <th className="text-right font-medium py-1">자산</th>
            <th className="text-right font-medium py-1">순입금</th>
            <th className="text-right font-medium py-1">시장 손익</th>
            <th className="text-right font-medium py-1">배당·이자</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100 dark:divide-gray-700/60">
          {report.months.map((m) => (
            <tr key={m.month}>
              <td className="py-1.5 text-gray-700 dark:text-gray-300">
                {Number(m.month.slice(5))}월
              </td>
              <td className="py-1.5 text-right text-gray-900 dark:text-gray-100">
                {fmtKrwOrDash(m.total_krw)}
              </td>
              <td className="py-1.5 text-right text-gray-700 dark:text-gray-300">
                {m.net_deposit_krw ? signedKrw(m.net_deposit_krw) : "—"}
              </td>
              <td
                className={`py-1.5 text-right ${m.market_gain_krw == null ? "text-gray-400" : pnlColor(m.market_gain_krw)}`}
              >
                {m.market_gain_krw == null ? "—" : signedKrw(m.market_gain_krw)}
              </td>
              <td className="py-1.5 text-right text-gray-700 dark:text-gray-300">
                {m.dividend_krw + m.interest_krw ? fmtKrw(m.dividend_krw + m.interest_krw) : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export default function AnnualReportPage() {
  const selectId = useId();
  const [searchParams, setSearchParams] = useSearchParams();
  const today = new Date();
  const years = annualReportYears(today);
  const requested = Number(searchParams.get("year"));
  const year = years.includes(requested) ? requested : defaultAnnualReportYear(today);

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: QUERY_KEYS.annualReport(year),
    queryFn: () => fetchAnnualReport(year),
    staleTime: STALE_TIME.MEDIUM,
  });

  const hasData = data != null && data.end_total_krw != null;

  return (
    <div className="space-y-4 max-w-xl">
      <Link
        to={assetManagementUrl("내역")}
        className={`gap-2 -ml-1 px-1 text-sm text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-300 ${TOUCH_TARGET_ROW} w-auto inline-flex`}
      >
        <ArrowLeft size={18} />
        자산
      </Link>
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-xl font-bold text-gray-900 dark:text-gray-100">연간 투자 결산</h1>
        <div className="flex items-center gap-2">
          <label htmlFor={selectId} className="sr-only">
            연도
          </label>
          <select
            id={selectId}
            className={SELECT_SM}
            value={year}
            onChange={(e) =>
              setSearchParams(
                (prev) => {
                  prev.set("year", e.target.value);
                  return prev;
                },
                { replace: true },
              )
            }
          >
            {years.map((y) => (
              <option key={y} value={y}>
                {y}년
              </option>
            ))}
          </select>
        </div>
      </div>

      {isLoading ? (
        <SkeletonCard rows={4} />
      ) : isError ? (
        <PageLoadError message="결산을 불러오지 못했습니다." onRetry={() => void refetch()} />
      ) : !hasData ? (
        <EmptyState
          title={`${year}년 자산 기록이 없습니다`}
          description="계좌를 동기화하면 그달부터 쌓입니다."
        />
      ) : (
        <>
          <SummaryCard report={data} />
          <MonthlyChart report={data} />
          <MonthlyTable report={data} />
        </>
      )}
    </div>
  );
}
