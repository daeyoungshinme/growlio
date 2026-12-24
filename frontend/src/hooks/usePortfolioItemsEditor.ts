import { useEffect, useRef, useState } from "react";
import type { StockSuggestion } from "@/api/assets";
import type { PortfolioItem } from "@/api/portfolios";
import type { PortfolioOverview } from "@/types";
import {
  CASH_EQUIVALENT_MARKET,
  CASH_EQUIVALENT_NAME,
  CASH_EQUIVALENT_TICKER,
  CASH_TICKER,
  KR_PROPERTY_MARKET,
  REAL_ESTATE_ASSET_TYPE,
} from "@/constants/assets";
import { isDomesticMarket } from "@/constants/markets";
import { PORTFOLIO_WEIGHT_TOLERANCE } from "@/constants/validation";
import { FOCUS_SETTLE_DELAY } from "@/constants/timers";
import { useStockSearch } from "./useStockSearch";
import { useTimeout } from "./useTimeout";
import { toast } from "@/utils/toast";

const EMPTY_ITEM: PortfolioItem = { ticker: "", name: "", market: "KOSPI", weight: 0 };

/** 합계 외의 행 검증 — 백엔드 `validate_portfolio_weights`와 같은 규칙. 합계만 보면 110% + -10%가 통과한다. */
export function getPortfolioItemsError(items: PortfolioItem[]): string | null {
  const weights = items.map((i) => Number(i.weight) || 0);
  if (weights.some((w) => w < 0 || w > 100)) return "각 종목 비중은 0~100% 사이여야 합니다";
  if (items.some((i, idx) => !i.ticker.trim() && (weights[idx] ?? 0) > 0))
    return "종목을 선택하지 않은 행에 비중이 입력돼 있습니다";
  return null;
}

/** 저장할 행 — 종목을 고르지 않은 빈 행(기본 추가 행)은 보내지 않는다. */
export function submittablePortfolioItems(items: PortfolioItem[]): PortfolioItem[] {
  return items.filter((i) => i.ticker.trim());
}

/**
 * 보유 종목 → 목표 항목(평가액 비중, 소수 1자리, 합계 100). 같은 종목은 **종목코드 + 국내/해외**로 묶는다 —
 * 키움 해외는 거래소 미확정 날 NASDAQ으로 저장돼 같은 종목이 NYSE·NASDAQ 두 행이 되면, 분석의 시장 맞춤
 * (같은 종목 목표가 하나일 때만, plans/256)이 안 돼 한 행이 거짓 전량 매수로 보인다. 시장·이름은 평가액이 큰 쪽(plans/261 A3).
 */
export function holdingsToPortfolioItems(
  positions: { ticker: string; name: string; market: string; value_krw: number }[],
): PortfolioItem[] {
  const grouped = new Map<
    string,
    { ticker: string; name: string; market: string; totalValue: number; topValue: number }
  >();
  for (const p of positions) {
    if (!p.ticker || p.value_krw <= 0) continue;
    const key = `${p.ticker}-${isDomesticMarket(p.market) ? "D" : "O"}`;
    const existing = grouped.get(key);
    if (!existing) {
      grouped.set(key, { ...p, totalValue: p.value_krw, topValue: p.value_krw });
      continue;
    }
    existing.totalValue += p.value_krw;
    if (p.value_krw > existing.topValue) {
      existing.topValue = p.value_krw;
      existing.market = p.market;
      existing.name = p.name;
    }
  }

  const entries = [...grouped.values()].sort((a, b) => b.totalValue - a.totalValue);
  const totalValue = entries.reduce((s, e) => s + e.totalValue, 0);
  const items: PortfolioItem[] = entries.map((e) => ({
    ticker: e.ticker,
    name: e.name,
    market: e.market,
    weight: Math.round((e.totalValue / totalValue) * 1000) / 10,
  }));
  // 반올림 오차 보정: 마지막 항목에 나머지 비중 합산(다시 반올림 — 12.3 + 0.1 같은 부동소수 꼬리 방지)
  const diff = Math.round((100 - items.reduce((s, i) => s + i.weight, 0)) * 10) / 10;
  const last = items[items.length - 1];
  if (last && diff !== 0) last.weight = Math.round((last.weight + diff) * 10) / 10;
  return items;
}

export function usePortfolioItemsEditor(initialItems: PortfolioItem[]) {
  const [items, setItems] = useState<PortfolioItem[]>(
    initialItems.length ? initialItems : [{ ...EMPTY_ITEM }],
  );
  const { suggestions, search: runStockSearch, clearSuggestions } = useStockSearch();
  const [activeRow, setActiveRow] = useState<number | null>(null);
  const [editingRows, setEditingRows] = useState<Set<number>>(new Set());
  const searchInputRefs = useRef<Map<number, HTMLInputElement>>(new Map());
  const schedule = useTimeout();

  const totalWeight = items.reduce((s, i) => s + (Number(i.weight) || 0), 0);
  const weightOk = Math.abs(totalWeight - 100) < PORTFOLIO_WEIGHT_TOLERANCE;
  const itemsError = getPortfolioItemsError(items);

  function addItem() {
    setItems((prev) => [...prev, { ...EMPTY_ITEM }]);
  }

  function updateItem(idx: number, patch: Partial<PortfolioItem>) {
    setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, ...patch } : it)));
  }

  function removeItem(idx: number) {
    setItems((prev) => prev.filter((_, i) => i !== idx));
    // 편집·활성 상태도 행 인덱스로 들고 있다 — 같이 당기지 않으면 아래 행이 검색 모드로 바뀌고, 거기서 고른
    // 티커가 옛 이름과 짝지어 저장된다(plans/156 B2)
    const shift = (i: number) => (i > idx ? i - 1 : i);
    setEditingRows((prev) => new Set([...prev].filter((i) => i !== idx).map(shift)));
    if (activeRow === idx) clearSuggestions();
    setActiveRow((prev) => (prev === null || prev === idx ? null : shift(prev)));
  }

  function addCash() {
    if (items.some((i) => i.ticker === CASH_TICKER)) return;
    setItems((prev) => [...prev, { ticker: CASH_TICKER, name: "현금", market: "KRW", weight: 0 }]);
  }

  function addRealEstate() {
    if (items.some((i) => i.market === KR_PROPERTY_MARKET)) return;
    setItems((prev) => [
      ...prev,
      { ticker: REAL_ESTATE_ASSET_TYPE, name: "부동산", market: KR_PROPERTY_MARKET, weight: 0 },
    ]);
  }

  function addCashEquivalent() {
    if (items.some((i) => i.ticker === CASH_EQUIVALENT_TICKER)) return;
    setItems((prev) => [
      ...prev,
      {
        ticker: CASH_EQUIVALENT_TICKER,
        name: CASH_EQUIVALENT_NAME,
        market: CASH_EQUIVALENT_MARKET,
        weight: 0,
      },
    ]);
  }

  function fillFromHoldings(overview: PortfolioOverview | undefined) {
    const hasData = items.some((i) => i.ticker && i.name);
    if (hasData && !confirm("입력된 종목을 현재 보유 비중으로 교체하시겠습니까?")) return;

    if (!overview?.all_positions.length) {
      toast("보유 종목 데이터가 없습니다. 계좌 동기화 후 다시 시도해주세요.", "error");
      return;
    }

    const newItems = holdingsToPortfolioItems(overview.all_positions);
    if (!newItems.length) {
      toast("보유 종목이 없습니다.", "error");
      return;
    }
    setItems(newItems);
  }

  function handleTickerInput(idx: number, value: string) {
    updateItem(idx, { ticker: value });
    if (value.length < 1) {
      clearSuggestions();
      return;
    }
    setActiveRow(idx);
    runStockSearch(value);
  }

  function selectSuggestion(idx: number, s: StockSuggestion) {
    updateItem(idx, { ticker: s.ticker, name: s.name, market: s.market });
    clearSuggestions();
    setActiveRow(null);
    setEditingRows((prev) => {
      const next = new Set(prev);
      next.delete(idx);
      return next;
    });
  }

  function startEditing(idx: number) {
    updateItem(idx, { ticker: "", name: "" });
    setEditingRows((prev) => new Set(prev).add(idx));
    clearSuggestions();
    schedule(() => searchInputRefs.current.get(idx)?.focus(), FOCUS_SETTLE_DELAY);
  }

  function registerInputRef(idx: number, el: HTMLInputElement | null) {
    if (el) searchInputRefs.current.set(idx, el);
    else searchInputRefs.current.delete(idx);
  }

  useEffect(() => {
    const handler = () => {
      clearSuggestions();
      setActiveRow(null);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [clearSuggestions]);

  return {
    items,
    setItems,
    totalWeight,
    weightOk,
    itemsError,
    suggestions,
    activeRow,
    setActiveRow,
    editingRows,
    addItem,
    updateItem,
    removeItem,
    addCash,
    addRealEstate,
    addCashEquivalent,
    fillFromHoldings,
    handleTickerInput,
    selectSuggestion,
    startEditing,
    registerInputRef,
  };
}
