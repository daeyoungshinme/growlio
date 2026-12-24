import { useId, useState } from "react";
import { FORM_LABEL, INPUT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_COMPACT_MOBILE_ONLY, TOUCH_TARGET_ROW } from "@/constants/uiSizes";
import { marketLabel } from "@/constants/markets";
import { useStockSearch } from "@/hooks/useStockSearch";
import { fmtNativePrice } from "@/utils/format";
import { isOrderableMarket, type OrderStock } from "./directOrder";

interface Props {
  stock: OrderStock | null;
  /** 보유 행에서 연 주문 — 종목을 바꿀 수 없다 */
  locked: boolean;
  onSelect: (stock: OrderStock) => void;
  onClear: () => void;
  nativePrice: number | null;
  priceError: boolean;
  onRetryPrice: () => void;
  avgPriceText: string | null;
  heldQty: number;
  pendingSold: number;
}

/** 직접 주문의 종목 칸 — 검색(국내·미국만)과 고른 종목의 현재가·평단가·보유 수량 */
export default function DirectOrderStockField({
  stock,
  locked,
  onSelect,
  onClear,
  nativePrice,
  priceError,
  onRetryPrice,
  avgPriceText,
  heldQty,
  pendingSold,
}: Props) {
  const inputId = useId();
  const [query, setQuery] = useState("");
  const { suggestions, isSearching, search, clearSuggestions } = useStockSearch();
  const filteredSuggestions = suggestions.filter((s) => isOrderableMarket(s.market));

  function select(s: OrderStock) {
    setQuery("");
    clearSuggestions();
    onSelect(s);
  }

  return (
    <div>
      <label htmlFor={inputId} className={FORM_LABEL}>
        종목
      </label>
      {stock ? (
        <div className="flex items-center justify-between gap-2 rounded-lg border border-gray-200 dark:border-gray-700 px-3 py-2">
          <span className="text-sm text-gray-900 dark:text-gray-50 truncate">
            {stock.name || stock.ticker}{" "}
            <span className="text-xs text-gray-400 dark:text-gray-500">
              {stock.ticker} · {marketLabel(stock.market)}
            </span>
          </span>
          {!locked && (
            <button
              type="button"
              onClick={onClear}
              className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} text-xs text-blue-600 dark:text-blue-400`}
            >
              변경
            </button>
          )}
          {/* 라벨이 가리킬 컨트롤 — 종목이 정해진 뒤엔 읽기 전용 값 */}
          <input id={inputId} type="hidden" value={stock.ticker} readOnly />
        </div>
      ) : (
        <>
          <input
            id={inputId}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              search(e.target.value);
            }}
            placeholder="종목명 또는 티커 검색 (국내·미국)"
            autoComplete="off"
            className={`${INPUT_SM} w-full`}
          />
          {isSearching && (
            <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">검색 중...</p>
          )}
          {filteredSuggestions.length > 0 && (
            <ul className="mt-1 rounded-lg border border-gray-200 dark:border-gray-700 divide-y divide-gray-100 dark:divide-gray-700">
              {filteredSuggestions.map((s) => (
                <li key={`${s.ticker}-${s.market}`}>
                  <button
                    type="button"
                    onClick={() => select({ ticker: s.ticker, name: s.name, market: s.market })}
                    className={`${TOUCH_TARGET_ROW} w-full px-3 py-2 text-left text-sm hover:bg-gray-50 dark:hover:bg-gray-800`}
                  >
                    {s.name}{" "}
                    <span className="text-xs text-gray-400 dark:text-gray-500">
                      {s.ticker} · {marketLabel(s.market)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {stock && (
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-400 tabular-nums">
          현재가{" "}
          {nativePrice != null
            ? fmtNativePrice(nativePrice, stock.market)
            : priceError
              ? "불러오지 못함"
              : "조회 중…"}
          {avgPriceText && ` · 평단가 ${avgPriceText}`}
          {" · "}보유 {heldQty.toLocaleString("ko-KR")}주
          {pendingSold > 0 && ` (방금 매도 접수 ${pendingSold.toLocaleString("ko-KR")}주 제외)`}
          {nativePrice == null && priceError && (
            <button
              type="button"
              onClick={onRetryPrice}
              className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} ml-1 text-blue-600 dark:text-blue-400`}
            >
              다시 시도
            </button>
          )}
        </p>
      )}
      {stock && nativePrice == null && priceError && (
        <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
          현재가 없이도 지정가를 직접 입력해 주문할 수 있어요.
        </p>
      )}
    </div>
  );
}
