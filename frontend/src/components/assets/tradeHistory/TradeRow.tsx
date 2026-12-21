import { Check, Pencil, Trash2 } from "lucide-react";
import type { PeriodTrade } from "@/api/trades";
import { TOUCH_TARGET_COMPACT_MOBILE_ONLY, TOUCH_TARGET_MIN } from "@/constants/uiSizes";
import { marketLabel } from "@/constants/markets";
import { fmtKrw, fmtKrwPrice, fmtSigned, fmtUsdPrice } from "@/utils/format";
import { pnlColor } from "@/utils/colors";
import SourceBadge from "./SourceBadge";

export interface TradeRowActions {
  onConfirm: (t: PeriodTrade) => void;
  onEdit: (t: PeriodTrade) => void;
  onDelete: (t: PeriodTrade) => void;
  /** 확정 요청 중 — 두 번 눌리지 않게 */
  busy: boolean;
}

interface Props extends TradeRowActions {
  trade: PeriodTrade;
  /** 종목 카드 안이면 종목명을 다시 쓰지 않는다 */
  showStock?: boolean;
  showAccount?: boolean;
}

const LINK_BUTTON = `${TOUCH_TARGET_COMPACT_MOBILE_ONLY} gap-1 px-2 py-1 text-xs font-medium text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950 rounded-lg disabled:opacity-50 transition-colors`;
const ICON_BUTTON = `${TOUCH_TARGET_MIN} p-1.5 text-gray-400 rounded-lg transition-colors`;

/** 매수·매도 한 건 — 추정이면 확정, 기록이면 수정·삭제 */
export default function TradeRow({
  trade: t,
  showStock = false,
  showAccount = false,
  onConfirm,
  onEdit,
  onDelete,
  busy,
}: Props) {
  // 같은 이름의 버튼이 여러 줄이라 스크린리더용으로 거래를 밝힌다
  const label = `${t.trade_date} ${t.name || t.ticker} ${t.side === "BUY" ? "매수" : "매도"}`;
  const pnl = t.realized_pnl_krw;
  return (
    <li className="py-2.5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          {showStock && (
            <p className="text-sm font-semibold text-gray-900 dark:text-gray-50 truncate">
              {t.name || t.ticker}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-1.5 text-xs text-gray-500 dark:text-gray-400">
            <span>{t.trade_date}</span>
            <SourceBadge source={t.source} />
            {t.price_estimated && (
              <span className="px-1.5 py-0.5 rounded-sm bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300">
                단가 확인 필요
              </span>
            )}
          </div>
          {showStock && (
            <p className="text-xs text-gray-400 dark:text-gray-500 mt-0.5">
              {t.ticker} · {marketLabel(t.market)}
              {showAccount && ` · ${t.account_name}`}
            </p>
          )}
          {t.notes && (
            <p className="text-xs text-gray-400 dark:text-gray-500 mt-0.5 break-words">{t.notes}</p>
          )}
        </div>
        <div className="text-right shrink-0 text-xs">
          <p className="text-sm font-medium text-gray-900 dark:text-gray-50">
            {t.price_krw > 0 ? fmtKrw(t.amount_krw) : "금액 모름"}
          </p>
          <p className="text-gray-500 dark:text-gray-400">
            {t.qty.toLocaleString("ko-KR", { maximumFractionDigits: 4 })}주
            {t.price_krw > 0 && ` × ${fmtKrwPrice(t.price_krw)}`}
          </p>
          {t.price_usd != null && (
            <p className="text-gray-400 dark:text-gray-500">{fmtUsdPrice(t.price_usd)}</p>
          )}
          {t.side === "SELL" && (
            <p className={pnl != null ? pnlColor(pnl) : "text-gray-400 dark:text-gray-500"}>
              손익 {pnl != null ? fmtSigned(pnl, fmtKrw) : "알 수 없음"}
            </p>
          )}
        </div>
      </div>
      <div className="mt-1 flex justify-end gap-1">
        {t.trade_id ? (
          <>
            <button
              type="button"
              onClick={() => onEdit(t)}
              aria-label={`${label} 기록 수정`}
              className={`${ICON_BUTTON} hover:text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-950`}
            >
              <Pencil size={14} />
            </button>
            <button
              type="button"
              onClick={() => onDelete(t)}
              aria-label={`${label} 기록 삭제`}
              className={`${ICON_BUTTON} hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950`}
            >
              <Trash2 size={14} />
            </button>
          </>
        ) : (
          <>
            {!t.price_estimated && (
              <button
                type="button"
                disabled={busy}
                onClick={() => onConfirm(t)}
                aria-label={`${label} 확정`}
                className={LINK_BUTTON}
              >
                <Check size={14} />
                확정
              </button>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={() => onEdit(t)}
              aria-label={`${label} 수정 후 확정`}
              className={LINK_BUTTON}
            >
              <Pencil size={14} />
              수정 후 확정
            </button>
          </>
        )}
      </div>
    </li>
  );
}
