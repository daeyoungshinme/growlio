import type { AssetAccount } from "@/api/assets";
import type { ExecutionOrderItem } from "@/api/rebalancing";
import { isOverseasMarket } from "@/constants/markets";
import { orderKey } from "@/components/rebalancing/rebalancingTradeMath";
import type { CashAnalysis, ExecutionState, GlobalCashSummary, OrderType } from "./types";
import {
  effectiveQty,
  getLimitPriceNative as getLimitPriceNativeOf,
  KRW_ORDER_FX_MARGIN,
  referencePriceNative,
  sumSelectedEstimates,
  sumSelectedOverseasBuyUsd,
  type PriceInput,
  type TradeRow,
} from "./rows";

/** 리밸런싱 실행 확인 화면의 주문 조립·현금 계산(순수) — `useRebalancingExecution`이 화면 상태를 넘겨 부른다 */

/** 고른 행과 가격 — 주문 목록과 현금 계산이 같은 입력을 본다 */
export interface ExecutionSelection {
  tradableAccounts: AssetAccount[];
  prices: PriceInput;
  sellRowsByAccount: Record<string, TradeRow[]>;
  buyRowsByAccount: Record<string, TradeRow[]>;
  selected: Set<string>;
  qtyOverrides: Record<string, number>;
}

export type BalanceSnapshot = Pick<
  ExecutionState,
  "balanceState" | "depositKrw" | "orderableKrw" | "depositUsd" | "globalUsdRate"
>;

/** 고른 매도·매수 행 → 주문(수량 0은 뺀다) */
export function buildExecutionOrders(
  selection: ExecutionSelection,
  orderType: OrderType,
): ExecutionOrderItem[] {
  const { tradableAccounts, prices, sellRowsByAccount, buyRowsByAccount, selected, qtyOverrides } =
    selection;
  const orders: ExecutionOrderItem[] = [];
  tradableAccounts.forEach((acc) => {
    (sellRowsByAccount[acc.id] ?? []).forEach((row) => {
      const { item } = row;
      const key = orderKey("sell", item.ticker, acc.id);
      if (!selected.has(key)) return;
      const qty = effectiveQty("sell", row, qtyOverrides[key]);
      if (qty > 0)
        orders.push({
          ticker: item.ticker,
          name: item.name,
          market: item.market,
          side: "SELL",
          quantity: qty,
          account_id: acc.id,
          order_type: orderType,
          limit_price:
            orderType === "LIMIT"
              ? getLimitPriceNativeOf(prices, key, item.ticker, item.market) || null
              : null,
          reference_price: referencePriceNative(prices, item.ticker, item.market),
        });
    });
    (buyRowsByAccount[acc.id] ?? []).forEach((row) => {
      const { item } = row;
      const key = orderKey("buy", item.ticker, acc.id);
      if (!selected.has(key)) return;
      const qty = effectiveQty("buy", row, qtyOverrides[key]);
      if (qty > 0)
        orders.push({
          ticker: item.ticker,
          name: item.name,
          market: item.market,
          side: "BUY",
          quantity: qty,
          account_id: acc.id,
          order_type: orderType,
          limit_price:
            orderType === "LIMIT"
              ? getLimitPriceNativeOf(prices, key, item.ticker, item.market) || null
              : null,
          reference_price: referencePriceNative(prices, item.ticker, item.market),
        });
    });
  });
  return orders;
}

/** 계좌 하나의 현금 — 키움·메리츠는 원화·달러를 따로, 그 외는 원화 환산 합계 */
export function computeCashAnalysis(
  selection: ExecutionSelection,
  state: BalanceSnapshot,
  accountId: string,
): CashAnalysis {
  const { tradableAccounts, prices, sellRowsByAccount, buyRowsByAccount, selected, qtyOverrides } =
    selection;
  const globalUsdRate = state.globalUsdRate;
  const isOrderableKnown = accountId in state.orderableKrw;
  const krwCash = isOrderableKnown
    ? (state.orderableKrw[accountId] ?? null)
    : (state.depositKrw[accountId] ?? null);
  const account = tradableAccounts.find((a) => a.id === accountId);
  const krwOverseasOrder =
    account?.asset_type === "STOCK_KIWOOM" && account.krw_overseas_order === true;
  const depositUsd = state.depositUsd[accountId] ?? null;
  const sum = (side: "sell" | "buy", filter?: (market: string) => boolean) =>
    sumSelectedEstimates(
      prices,
      (side === "sell" ? sellRowsByAccount : buyRowsByAccount)[accountId] ?? [],
      side,
      accountId,
      selected,
      qtyOverrides,
      filter,
    );
  const isDomestic = (m: string) => !isOverseasMarket(m);

  // 키움은 해외 주문 결제통화를 API로 고를 수 없어 실행기가 달러 우선 → 원화주문 계좌만 원화로 판정한다(plans/140).
  // 메리츠는 달러로만 판정한다(plans/166). 화면도 같은 기준으로 원화·달러를 따로 본다. 달러·환율·시세 중 하나라도 모르면 예전처럼 원화 환산 합계로.
  const overseasBuyUsd = sumSelectedOverseasBuyUsd(
    prices,
    buyRowsByAccount[accountId] ?? [],
    accountId,
    selected,
    qtyOverrides,
  );
  const overseasSellKrw = sum("sell", isOverseasMarket);
  const rate = globalUsdRate;
  if (
    (account?.asset_type === "STOCK_KIWOOM" || account?.asset_type === "STOCK_MERITZ") &&
    depositUsd !== null &&
    rate != null &&
    rate > 0 &&
    overseasBuyUsd !== null &&
    overseasSellKrw !== null
  ) {
    const usdAvailable = depositUsd + overseasSellKrw / rate;
    const shortfall = Math.max(0, overseasBuyUsd - usdAvailable);
    const krwForUsdShortfall = krwOverseasOrder ? shortfall * rate * KRW_ORDER_FX_MARGIN : 0;
    const sellProceeds = sum("sell", isDomestic);
    const domesticBuy = sum("buy", isDomestic);
    const buyCost = domesticBuy !== null ? domesticBuy + krwForUsdShortfall : null;
    const totalAvailable =
      krwCash !== null && sellProceeds !== null ? krwCash + sellProceeds : null;
    const surplus = totalAvailable !== null && buyCost !== null ? totalAvailable - buyCost : null;
    return {
      deposit: krwCash,
      isOrderableKnown,
      sellProceeds,
      totalAvailable,
      buyCost,
      surplus,
      depositUsd,
      krwOverseasOrder,
      usd: {
        available: usdAvailable,
        required: overseasBuyUsd,
        shortfall,
        krwForUsdShortfall,
        krwOrderSupported: account.asset_type === "STOCK_KIWOOM",
      },
    };
  }

  const sellProceeds = sum("sell");
  const buyCost = sum("buy");
  const totalAvailable = krwCash !== null && sellProceeds !== null ? krwCash + sellProceeds : null;
  const surplus = totalAvailable !== null && buyCost !== null ? totalAvailable - buyCost : null;
  return {
    deposit: krwCash,
    isOrderableKnown,
    sellProceeds,
    totalAvailable,
    buyCost,
    surplus,
    depositUsd,
    krwOverseasOrder,
    usd: null,
  };
}

/** 전체 현금 요약 — 잔고를 하나도 못 받았으면 모름 */
export function computeGlobalCashSummary(
  selection: ExecutionSelection,
  state: BalanceSnapshot,
): GlobalCashSummary {
  const { tradableAccounts, prices, sellRowsByAccount, buyRowsByAccount, selected, qtyOverrides } =
    selection;
  const globalUsdRate = state.globalUsdRate;
  const balancesLoaded = tradableAccounts.some((acc) => state.balanceState[acc.id] === "loaded");
  if (!balancesLoaded) {
    return {
      totalDeposit: null,
      totalSellProceeds: null,
      totalBuyCost: null,
      totalAvailable: null,
      surplus: null,
      isInsufficient: false,
      balancesLoaded: false,
    };
  }

  let totalDeposit = 0;
  for (const acc of tradableAccounts) {
    const useOrderable = acc.id in state.orderableKrw;
    totalDeposit += useOrderable
      ? (state.orderableKrw[acc.id] ?? 0)
      : (state.depositKrw[acc.id] ?? 0);
    // 달러 예수금도 매수에 쓰는 현금이다 — 빼면 해외 매수가 원화 예수금과만 비교돼 거짓 "부족"이 뜬다(plans/140)
    const usd = state.depositUsd[acc.id];
    if (usd != null && globalUsdRate != null && globalUsdRate > 0) {
      totalDeposit += usd * globalUsdRate;
    }
  }

  // 계좌별 합 — 한 계좌라도 시세를 모르면 전체도 모름(null)
  const sumAll = (byAccount: Record<string, TradeRow[]>, side: "sell" | "buy") => {
    let total = 0;
    for (const acc of tradableAccounts) {
      const sub = sumSelectedEstimates(
        prices,
        byAccount[acc.id] ?? [],
        side,
        acc.id,
        selected,
        qtyOverrides,
      );
      if (sub === null) return null;
      total += sub;
    }
    return total;
  };
  const totalSellProceeds = sumAll(sellRowsByAccount, "sell");
  const totalBuyCost = sumAll(buyRowsByAccount, "buy");

  const totalAvailable = totalSellProceeds !== null ? totalDeposit + totalSellProceeds : null;
  const surplus =
    totalAvailable !== null && totalBuyCost !== null ? totalAvailable - totalBuyCost : null;
  return {
    totalDeposit,
    totalSellProceeds,
    totalBuyCost,
    totalAvailable,
    surplus,
    isInsufficient: surplus !== null && surplus < 0,
    balancesLoaded: true,
  };
}
