import { useState } from "react";
import { ChevronDown } from "lucide-react";
import type { PeriodPurchaseItem, PeriodTrade } from "@/api/trades";
import { TOUCH_TARGET_COMPACT_MOBILE_ONLY } from "@/constants/uiSizes";
import { marketLabel } from "@/constants/markets";
import { fmtKrw, fmtKrwPrice, fmtPct, fmtSigned } from "@/utils/format";
import { pnlColor } from "@/utils/colors";
import { tradeKey } from "@/utils/periodTrades";
import SourceBadge from "./SourceBadge";
import TradeRow, { type TradeRowActions } from "./TradeRow";

/** 기간 매수 종목 카드 — 펼치면 개별 매수(추정 확정·기록 수정)가 보인다 */
export default function PurchaseCard({
  item,
  trades,
  showAccount,
  onRecord,
  ...actions
}: TradeRowActions & {
  item: PeriodPurchaseItem;
  trades: PeriodTrade[];
  showAccount: boolean;
  onRecord: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <li className="card">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-sm font-semibold text-gray-900 dark:text-gray-50 truncate">
              {item.name || item.ticker}
            </span>
            <SourceBadge source={item.source} />
            {item.partially_sold && (
              <span className="px-1.5 py-0.5 rounded-sm text-xs bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300">
                {item.held_qty > 0 ? "일부 매도" : "전량 매도"}
              </span>
            )}
          </div>
          <p className="text-xs text-gray-400 dark:text-gray-500 mt-0.5">
            {item.ticker} · {marketLabel(item.market)}
            {showAccount && ` · ${item.account_name}`}
            {item.first_buy_date && ` · 첫 매수 ${item.first_buy_date}`}
          </p>
        </div>
        <div className="text-right shrink-0">
          <p
            className={`text-sm font-bold ${item.return_pct != null ? pnlColor(item.return_pct) : ""}`}
          >
            {fmtPct(item.return_pct)}
          </p>
          <p className={`text-xs ${pnlColor(item.total_pnl_krw)}`}>
            {fmtSigned(item.total_pnl_krw, fmtKrw)}
          </p>
        </div>
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
        <dt className="text-gray-500 dark:text-gray-400">매수</dt>
        <dd className="text-right text-gray-900 dark:text-gray-50">
          {item.bought_qty.toLocaleString("ko-KR")}주 × {fmtKrwPrice(item.avg_buy_price_krw)}
          {item.price_estimated && " (추정)"}
        </dd>
        <dt className="text-gray-500 dark:text-gray-400">매수 금액</dt>
        <dd className="text-right text-gray-900 dark:text-gray-50">
          {fmtKrw(item.bought_amount_krw)}
        </dd>
        {item.held_qty > 0 && (
          <>
            <dt className="text-gray-500 dark:text-gray-400">현재 보유</dt>
            <dd className="text-right text-gray-900 dark:text-gray-50">
              {item.held_qty.toLocaleString("ko-KR")}주
              {item.current_price_krw != null && ` × ${fmtKrwPrice(item.current_price_krw)}`}
            </dd>
          </>
        )}
        {item.realized_pnl_krw !== 0 && (
          <>
            <dt className="text-gray-500 dark:text-gray-400">실현 손익</dt>
            <dd className={`text-right ${pnlColor(item.realized_pnl_krw)}`}>
              {fmtSigned(item.realized_pnl_krw, fmtKrw)}
            </dd>
          </>
        )}
      </dl>
      <div className="mt-2 flex justify-end gap-3">
        <button
          type="button"
          onClick={onRecord}
          className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline`}
        >
          기록 추가
        </button>
        {trades.length > 0 && (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} gap-1 text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline`}
          >
            매수 {trades.length}건
            <ChevronDown size={14} className={`transition-transform ${open ? "rotate-180" : ""}`} />
          </button>
        )}
      </div>
      {open && (
        <ul className="mt-2 border-t border-gray-100 dark:border-gray-700 divide-y divide-gray-100 dark:divide-gray-700">
          {trades.map((t) => (
            <TradeRow key={tradeKey(t)} trade={t} {...actions} />
          ))}
        </ul>
      )}
    </li>
  );
}
