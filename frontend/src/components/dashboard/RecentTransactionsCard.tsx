import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { fetchTransactions } from "@/api/transactions";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";
import { TX_COLORS, TX_LABELS, fmtTxAmount } from "@/constants/transaction";
import { TOUCH_TARGET_ROW } from "@/constants/uiSizes";
import { useInView } from "@/hooks/useInView";
import { fmtMonthDay } from "@/utils/format";
import { assetManagementUrl } from "@/utils/tabUrl";

const RECENT_LIMIT = 3;

/**
 * 홈 "최근 입출금" — 자산 › 계좌관리 › 내역(4단 깊이)으로 가는 한 줄 요약 + 링크(plans/158 D3).
 * 홈 첫 요청을 늘리지 않도록 화면 근처에 왔을 때만 3건을 받는다. 전체 목록·편집은 내역 탭이 주인.
 */
export default function RecentTransactionsCard() {
  // 여유 마진 없이 — 위쪽 카드가 스켈레톤인 첫 화면에선 기본 200px 안에 들어와 부팅 요청에 끼었다(plans/213 B5)
  const [ref, inView] = useInView<HTMLElement>("0px");
  const { data, isError } = useQuery({
    queryKey: QUERY_KEYS.recentTransactions,
    queryFn: () => fetchTransactions({ limit: RECENT_LIMIT }),
    staleTime: STALE_TIME.FIVE_MINUTES,
    enabled: inView,
  });
  const historyUrl = assetManagementUrl("내역", "현금 흐름");

  return (
    <section ref={ref} aria-labelledby="recent-transactions-title" className="card space-y-2">
      <div className="flex items-center justify-between">
        <h2
          id="recent-transactions-title"
          className="text-base font-semibold text-gray-800 dark:text-gray-200"
        >
          최근 입출금
        </h2>
        <Link
          to={historyUrl}
          className={`gap-1 text-xs text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200 ${TOUCH_TARGET_ROW} w-auto`}
        >
          내역 전체
          <ChevronRight size={14} aria-hidden="true" />
        </Link>
      </div>
      {isError ? (
        <p className="text-xs text-gray-400 dark:text-gray-500">입출금 내역을 불러오지 못했어요.</p>
      ) : !data ? (
        <div className="h-12" aria-hidden="true" />
      ) : data.length === 0 ? (
        <p className="text-xs text-gray-500 dark:text-gray-400 leading-relaxed">
          아직 기록한 입금·배당이 없어요. 기록하면 입금 대비 수익률이 정확해져요.
        </p>
      ) : (
        <ul className="divide-y divide-gray-100 dark:divide-gray-800">
          {data.map((tx) => (
            <li key={tx.id} className="flex items-center gap-3 py-2 text-sm">
              <span className="w-12 shrink-0 text-xs text-gray-400 dark:text-gray-500">
                {fmtMonthDay(tx.transaction_date)}
              </span>
              <span
                className={`shrink-0 text-xs font-medium ${TX_COLORS[tx.transaction_type] ?? ""}`}
              >
                {TX_LABELS[tx.transaction_type] ?? tx.transaction_type}
              </span>
              <span className="flex-1 truncate text-xs text-gray-500 dark:text-gray-400">
                {tx.ticker_name || tx.ticker || tx.notes || ""}
              </span>
              <span className="shrink-0 font-medium text-gray-800 dark:text-gray-200">
                {fmtTxAmount(tx)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
