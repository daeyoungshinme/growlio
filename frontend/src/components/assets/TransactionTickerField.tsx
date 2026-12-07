import { useId, useState } from "react";
import type { StockSuggestion } from "@/api/assets";
import type { TransactionCreate } from "@/api/transactions";
import { SEARCH_DROPDOWN_HIDE_DELAY } from "@/constants/timers";
import { INPUT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_COMPACT_MOBILE_ONLY } from "@/constants/uiSizes";
import { useForm } from "@/hooks/useForm";
import { useTimeout } from "@/hooks/useTimeout";

interface AccountPosition {
  ticker: string;
  name: string;
  qty: number;
}

interface Props {
  set: ReturnType<typeof useForm<TransactionCreate>>["set"];
  ticker: string;
  accountPositions: AccountPosition[];
  tickerDirect: boolean;
  setTickerDirect: (v: boolean) => void;
  tickerQuery: string;
  tickerSuggestions: StockSuggestion[];
  tickerSearchLoading: boolean;
  showTickerSuggestions: boolean;
  setShowTickerSuggestions: (v: boolean) => void;
  clearTickerSuggestions: () => void;
  onTickerQueryChange: (v: string) => void;
}

// 보유 종목 참고 목록은 처음 몇 개만 — 페이지 안 중첩 스크롤 대신 "N개 더 보기"
const HOLDINGS_PREVIEW_COUNT = 5;

// 배당 거래 전용 종목 선택 — 보유종목 드롭다운 또는 직접 검색
export default function TransactionTickerField({
  set,
  ticker,
  accountPositions,
  tickerDirect,
  setTickerDirect,
  tickerQuery,
  tickerSuggestions,
  tickerSearchLoading,
  showTickerSuggestions,
  setShowTickerSuggestions,
  clearTickerSuggestions,
  onTickerQueryChange,
}: Props) {
  const uid = useId();
  const scheduleTimeout = useTimeout();
  const [showAllHoldings, setShowAllHoldings] = useState(false);
  const visibleHoldings = showAllHoldings
    ? accountPositions
    : accountPositions.slice(0, HOLDINGS_PREVIEW_COUNT);
  const hiddenHoldings = accountPositions.length - visibleHoldings.length;
  const selectSuggestion = (s: StockSuggestion) => {
    onTickerQueryChange(s.name);
    // 종목코드를 저장하고 이름은 표시용으로 따로 — 이름만 저장하면 집계·중복 방지가 코드 기록과 갈린다(plans/186)
    set("ticker", s.ticker);
    set("ticker_name", s.name);
    clearTickerSuggestions();
    setShowTickerSuggestions(false);
  };
  const pickHolding = (p: AccountPosition) => {
    set("ticker", p.ticker);
    set("ticker_name", p.name);
    setTickerDirect(false);
    onTickerQueryChange("");
  };
  return (
    <>
      <div>
        <label
          htmlFor={`${uid}-ticker`}
          className="text-xs font-medium text-gray-600 dark:text-gray-400"
        >
          종목 (선택)
        </label>
        {accountPositions.length > 0 && !tickerDirect ? (
          <select
            id={`${uid}-ticker`}
            className={`mt-1 w-full ${INPUT_SM}`}
            value={ticker || ""}
            onChange={(e) => {
              if (e.target.value === "__direct__") {
                setTickerDirect(true);
                set("ticker", "");
                set("ticker_name", "");
              } else {
                const picked = accountPositions.find((p) => p.ticker === e.target.value);
                set("ticker", e.target.value);
                set("ticker_name", picked?.name ?? "");
              }
            }}
          >
            <option value="">종목 선택</option>
            {accountPositions.map((p) => (
              <option key={p.ticker} value={p.ticker}>
                {p.name}
              </option>
            ))}
            <option value="__direct__">기타 종목 직접 입력...</option>
          </select>
        ) : (
          <div className="flex gap-1 mt-1">
            <div className="relative w-full">
              <input
                id={`${uid}-ticker`}
                value={tickerQuery}
                onChange={(e) => onTickerQueryChange(e.target.value)}
                onFocus={() => tickerSuggestions.length > 0 && setShowTickerSuggestions(true)}
                onBlur={() =>
                  scheduleTimeout(() => setShowTickerSuggestions(false), SEARCH_DROPDOWN_HIDE_DELAY)
                }
                placeholder="종목명 또는 코드 검색"
                className={`w-full ${INPUT_SM}`}
              />
              {tickerSearchLoading && (
                <span className="absolute right-2 top-1/2 -translate-y-1/2 text-xs text-gray-400">
                  검색 중...
                </span>
              )}
              {showTickerSuggestions && tickerSuggestions.length > 0 && (
                <ul
                  role="listbox"
                  aria-label="종목 검색 결과"
                  className="absolute z-20 left-0 right-0 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg shadow-lg mt-0.5 max-h-40 overflow-y-auto"
                >
                  {tickerSuggestions.map((s) => (
                    <li
                      key={s.ticker}
                      role="option"
                      aria-selected={false}
                      tabIndex={0}
                      className="px-3 py-2 hover:bg-blue-50 dark:hover:bg-blue-950 cursor-pointer text-sm flex items-center gap-2 focus:bg-blue-50 dark:focus:bg-blue-950 focus:outline-hidden"
                      onMouseDown={() => selectSuggestion(s)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          selectSuggestion(s);
                        }
                      }}
                    >
                      <span className="font-medium text-blue-700 dark:text-blue-400">
                        {s.ticker}
                      </span>
                      <span className="text-gray-700 dark:text-gray-300">{s.name}</span>
                      <span className="text-xs text-gray-400 dark:text-gray-500 ml-auto">
                        {s.market}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {accountPositions.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setTickerDirect(false);
                  onTickerQueryChange("");
                }}
                className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} shrink-0 px-2 text-xs text-blue-500 hover:text-blue-700 whitespace-nowrap`}
              >
                ← 목록
              </button>
            )}
          </div>
        )}
      </div>

      {/* 보유 종목 참고 */}
      {accountPositions.length > 0 && (
        <div className="bg-gray-50 dark:bg-gray-800 rounded-lg border border-gray-200 dark:border-gray-700 p-3">
          <p className="text-xs font-medium text-gray-500 dark:text-gray-400 mb-1.5">
            보유 종목 참고
          </p>
          {/* 모바일 카드 뷰 */}
          <div className="sm:hidden divide-y divide-gray-100 dark:divide-gray-700">
            {visibleHoldings.map((p) => (
              <button
                key={p.ticker}
                type="button"
                onClick={() => pickHolding(p)}
                className="w-full flex items-center justify-between gap-2 py-1.5 text-left hover:bg-white dark:hover:bg-gray-700 transition-colors"
              >
                <span className="text-xs text-gray-700 dark:text-gray-300">{p.name}</span>
                <span className="text-xs text-gray-500 dark:text-gray-400 shrink-0">
                  {p.qty?.toLocaleString("ko-KR") ?? "—"}
                </span>
              </button>
            ))}
          </div>

          {/* 데스크탑 테이블 뷰 */}
          <div className="hidden sm:block">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-gray-400 dark:text-gray-500">
                  <th className="text-left pb-1">종목명</th>
                  <th className="text-right pb-1">수량</th>
                </tr>
              </thead>
              <tbody>
                {visibleHoldings.map((p) => (
                  // 행 전체 클릭은 마우스 편의, 키보드는 종목명 셀의 버튼으로
                  <tr
                    key={p.ticker}
                    className="border-t border-gray-100 dark:border-gray-700 cursor-pointer hover:bg-white dark:hover:bg-gray-700 transition-colors"
                    onClick={() => pickHolding(p)}
                  >
                    <td className="py-1 text-gray-700 dark:text-gray-300">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          pickHolding(p);
                        }}
                        className="text-left rounded-sm"
                      >
                        {p.name}
                      </button>
                    </td>
                    <td className="py-1 text-right text-gray-500 dark:text-gray-400">
                      {p.qty?.toLocaleString("ko-KR") ?? "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {hiddenHoldings > 0 && (
            <button
              type="button"
              onClick={() => setShowAllHoldings(true)}
              className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} mt-1 text-xs text-blue-600 dark:text-blue-400 hover:underline`}
            >
              {hiddenHoldings}개 더 보기
            </button>
          )}
        </div>
      )}
    </>
  );
}
