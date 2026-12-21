import { useMemo, useState } from "react";
import type { AccountPosition } from "@/hooks/useAccountPositions";
import { useStockSearch } from "@/hooks/useStockSearch";
import { FORM_LABEL, INPUT_SM } from "@/constants/inputStyles";
import { marketLabel } from "@/constants/markets";
import { TOUCH_TARGET_COMPACT_MOBILE_ONLY, TOUCH_TARGET_ROW } from "@/constants/uiSizes";

export interface TradeStock {
  ticker: string;
  market: string;
  name: string;
}

interface Props {
  stock: TradeStock | null;
  onChange: (stock: TradeStock | null) => void;
  /** 종목을 바꿀 수 없는 창(추정 확정·기록 수정·종목 카드에서 연 경우) */
  locked: boolean;
  /** 매도면 고른 계좌의 보유 종목에서 고른다. 매수는 새 종목일 수 있어 전체 검색 */
  fromHoldings: boolean;
  /** undefined면 아직 못 받음 */
  holdings: AccountPosition[] | undefined;
  holdingsFailed: boolean;
  onRetryHoldings: () => void;
}

const HINT = "text-xs text-gray-500 dark:text-gray-400";
const LINK = `${TOUCH_TARGET_COMPACT_MOBILE_ONLY} text-xs text-blue-600 dark:text-blue-400`;

const stockKey = (s: { ticker: string; market: string }) => `${s.ticker}|${s.market}`;

/** 매매 기록 창의 종목 칸 */
export default function TradeStockField({
  stock,
  onChange,
  locked,
  fromHoldings,
  holdings,
  holdingsFailed,
  onRetryHoldings,
}: Props) {
  // 전부 판 종목은 동기화 뒤 보유 목록에 없다 — 그때만 전체 검색을 연다
  const [searchAll, setSearchAll] = useState(false);
  const [query, setQuery] = useState("");
  const { suggestions, isSearching, search, clearSuggestions } = useStockSearch();
  const options = useMemo(
    () =>
      (holdings ?? [])
        .filter((p) => p.qty > 0)
        .sort((a, b) => (a.name || a.ticker).localeCompare(b.name || b.ticker, "ko")),
    [holdings],
  );

  const isHeld = !!stock && options.some((p) => stockKey(p) === stockKey(stock));
  if (stock && (locked || !fromHoldings || !isHeld)) {
    return (
      <div>
        <p className={FORM_LABEL}>종목</p>
        <div className="flex items-center justify-between gap-2 rounded-lg border border-gray-200 dark:border-gray-700 px-3 py-2">
          <span className="text-sm text-gray-900 dark:text-gray-50 truncate">
            {stock.name || stock.ticker}{" "}
            <span className="text-xs text-gray-400 dark:text-gray-500">
              {stock.ticker} · {marketLabel(stock.market)}
            </span>
          </span>
          {!locked && (
            <button type="button" onClick={() => onChange(null)} className={LINK}>
              변경
            </button>
          )}
        </div>
      </div>
    );
  }

  const leaveSearch = () => {
    setSearchAll(false);
    setQuery("");
    clearSuggestions();
  };

  if (fromHoldings && !searchAll) {
    return (
      <div>
        {options.length > 0 ? (
          <>
            <label htmlFor="trade-holding" className={FORM_LABEL}>
              종목
            </label>
            <select
              id="trade-holding"
              value={stock ? stockKey(stock) : ""}
              onChange={(e) => {
                const picked = options.find((p) => stockKey(p) === e.target.value);
                onChange(
                  picked
                    ? { ticker: picked.ticker, market: picked.market, name: picked.name }
                    : null,
                );
              }}
              className={`${INPUT_SM} w-full`}
            >
              <option value="">보유 종목 선택</option>
              {options.map((p) => (
                <option key={stockKey(p)} value={stockKey(p)}>
                  {`${p.name || p.ticker} (${p.ticker}) · ${p.qty.toLocaleString("ko-KR")}주`}
                </option>
              ))}
            </select>
          </>
        ) : (
          <>
            <p className={FORM_LABEL}>종목</p>
            {holdings ? (
              <p className={HINT}>이 계좌에 보유 종목이 없습니다.</p>
            ) : holdingsFailed ? (
              <p role="alert" className={HINT}>
                보유 종목을 불러오지 못했습니다.{" "}
                <button type="button" onClick={onRetryHoldings} className={LINK}>
                  다시 시도
                </button>
              </p>
            ) : (
              <p className={HINT}>보유 종목을 불러오는 중...</p>
            )}
          </>
        )}
        <button
          type="button"
          onClick={() => {
            if (stock) onChange(null);
            setSearchAll(true);
          }}
          className={`${LINK} mt-1`}
        >
          전부 판 종목 찾기
        </button>
      </div>
    );
  }

  return (
    <div>
      <label htmlFor="trade-stock" className={FORM_LABEL}>
        종목
      </label>
      <input
        id="trade-stock"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          search(e.target.value);
        }}
        placeholder="종목명 또는 티커 검색"
        autoComplete="off"
        className={`${INPUT_SM} w-full`}
      />
      {isSearching && <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">검색 중...</p>}
      {suggestions.length > 0 && (
        <ul className="mt-1 max-h-48 overflow-y-auto rounded-lg border border-gray-200 dark:border-gray-700 divide-y divide-gray-100 dark:divide-gray-700">
          {suggestions.map((s) => (
            <li key={`${s.ticker}-${s.market}`}>
              <button
                type="button"
                onClick={() => {
                  onChange({ ticker: s.ticker, market: s.market, name: s.name });
                  leaveSearch();
                }}
                className={`${TOUCH_TARGET_ROW} w-full px-3 py-2 text-left text-sm hover:bg-gray-50 dark:hover:bg-gray-800`}
              >
                {s.name}{" "}
                <span className="text-xs text-gray-400 dark:text-gray-500">
                  {s.ticker} · {s.market}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {fromHoldings && (
        <button type="button" onClick={leaveSearch} className={`${LINK} mt-1`}>
          보유 종목에서 고르기
        </button>
      )}
    </div>
  );
}
