import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";

// ── mocks ────────────────────────────────────────────────────────────────────

vi.mock("@/api/client", () => {
  const mockApi = { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn(), patch: vi.fn() };
  return {
    api: mockApi,
    apiGet: (url: string, ...args: unknown[]) =>
      mockApi.get(url, ...args).then((r: { data: unknown }) => r.data),
    apiPost: (url: string, ...args: unknown[]) =>
      mockApi.post(url, ...args).then((r: { data: unknown }) => r.data),
    apiPut: (url: string, ...args: unknown[]) =>
      mockApi.put(url, ...args).then((r: { data: unknown }) => r.data),
    apiPatch: (url: string, ...args: unknown[]) =>
      mockApi.patch(url, ...args).then((r: { data: unknown }) => r.data),
    apiDelete: (url: string, ...args: unknown[]) =>
      mockApi.delete(url, ...args).then((r: { data: unknown }) => r.data),
  };
});

vi.mock("@/api/rebalancing", () => ({
  fetchBrokerBalance: vi.fn(),
  fetchAllBrokerBalances: vi.fn(),
  executeRebalancing: vi.fn(),
  analyzePortfolio: vi.fn(),
}));

vi.mock("@/api/assets", () => ({
  fetchStockPrice: vi.fn(),
  fetchStockPricesBatch: vi.fn().mockResolvedValue({}),
  fetchAccounts: vi.fn().mockResolvedValue([]),
  fetchExchangeRate: vi.fn().mockResolvedValue({ usd_krw: 1350 }),
}));

vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));

vi.mock("@/utils/queryInvalidation", () => ({
  invalidateSyncData: vi.fn().mockResolvedValue(undefined),
  invalidateRebalancingHistoryData: vi.fn().mockResolvedValue(undefined),
  invalidateAccountData: vi.fn(),
}));

vi.mock("../hooks/useHaptic", () => ({ triggerHaptic: vi.fn().mockResolvedValue(undefined) }));
vi.mock("@/hooks/useHaptic", () => ({ triggerHaptic: vi.fn().mockResolvedValue(undefined) }));

// ── imports ───────────────────────────────────────────────────────────────────

import { useRebalancingBalances } from "@/hooks/useRebalancingBalances";
import { useRebalancingPrices } from "@/hooks/useRebalancingPrices";
import { useRebalancingExecution, getActionableItems } from "@/hooks/rebalancingExecution/index";
import { executionReducer } from "@/hooks/rebalancingExecution/reducer";
import type { ExecutionState, ExecutionAction } from "@/hooks/rebalancingExecution/types";
import type { RebalancingAnalysis } from "@/api/rebalancing";
import type { AssetAccount } from "@/api/assets";

// ── helpers ───────────────────────────────────────────────────────────────────

function createWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return ({ children }: { children: React.ReactNode }) =>
    React.createElement(QueryClientProvider, { client: qc }, children);
}

const mockAnalysis: RebalancingAnalysis = {
  portfolio_id: "p1",
  portfolio_name: "Test Portfolio",
  base_type: "STOCK",
  base_value_krw: 10000000,
  items: [
    {
      ticker: "005930",
      name: "삼성전자",
      market: "KRX",
      target_weight_pct: 50,
      current_weight_pct: 40,
      weight_diff_pct: 10,
      current_value_krw: 4000000,
      target_value_krw: 5000000,
      diff_krw: 1000000,
      shares_to_trade: 10,
      current_price_krw: 70000,
    },
    {
      ticker: "AAPL",
      name: "Apple Inc.",
      market: "NASDAQ",
      target_weight_pct: 50,
      current_weight_pct: 60,
      weight_diff_pct: -10,
      current_value_krw: 6000000,
      target_value_krw: 5000000,
      diff_krw: -1000000,
      shares_to_trade: -5,
      current_price_krw: 180000,
    },
  ],
  analyzed_at: "2024-01-01T00:00:00Z",
  current_portfolio_annual_dividend: 0,
  target_portfolio_annual_dividend: 0,
  ticker_account_map: {
    "005930": [
      {
        account_id: "acc1",
        account_name: "KIS 계좌",
        asset_type: "STOCK_KIS",
        quantity: 10,
        value_krw: 700000,
        is_mock_mode: false,
      },
    ],
    AAPL: [
      {
        account_id: "acc1",
        account_name: "KIS 계좌",
        asset_type: "STOCK_KIS",
        quantity: 5,
        value_krw: 900000,
        is_mock_mode: false,
      },
    ],
  },
};

const mockKisAccounts: AssetAccount[] = [
  {
    id: "acc1",
    name: "KIS 계좌",
    asset_type: "STOCK_KIS",
    balance: 5000000,
    data_source: "KIS_API",
    deposit_krw: 5000000,
    deposit_usd: null,
    is_mock_mode: false,
    target_portfolio_id: null,
  } as unknown as AssetAccount,
];

const baseState: ExecutionState = {
  liveBalances: {},
  overseasUnknown: {},
  balanceState: {},
  depositKrw: {},
  orderableKrw: {},
  depositUsd: {},
  priceState: "idle",
  priceLoadProgress: { loaded: 0, total: 0 },
  livePricesKrw: {},
  livePricesUsd: {},
  priceRetrying: new Set(),
  globalUsdRate: null,
  orderType: "MARKET",
  strategy: "FULL",
  limitPriceOverrides: {},
  qtyOverrides: {},
  buyAccounts: {},
  selected: new Set(),
  phase: "confirm",
  results: [],
  errorMsg: null,
  executionUncertain: false,
  confirmed: false,
};

// ── executionReducer ──────────────────────────────────────────────────────────

describe("executionReducer", () => {
  it("BALANCES_START — accountId들의 상태를 loading으로 설정한다", () => {
    const action: ExecutionAction = { type: "BALANCES_START", accountIds: ["acc1", "acc2"] };
    const result = executionReducer(baseState, action);
    expect(result.balanceState["acc1"]).toBe("loading");
    expect(result.balanceState["acc2"]).toBe("loading");
  });

  it("BALANCES_LOADED — 잔고와 입금을 업데이트한다", () => {
    const action: ExecutionAction = {
      type: "BALANCES_LOADED",
      balances: {
        acc1: [
          {
            ticker: "005930",
            quantity: 10,
            value_krw: 700000,
            avg_price: 70000,
            current_price: 70000,
            name: "삼성전자",
            market: "KRX",
          },
        ],
      },
      deposits: { acc1: 1000000 },
      orderables: { acc1: 800000 },
      depositsUsd: { acc1: 12.5 },
      overseasUnknown: { acc1: false },
      states: { acc1: "loaded" },
    };
    const result = executionReducer(baseState, action);
    expect(result.liveBalances["acc1"]).toHaveLength(1);
    expect(result.depositKrw["acc1"]).toBe(1000000);
    expect(result.orderableKrw["acc1"]).toBe(800000);
    expect(result.depositUsd["acc1"]).toBe(12.5);
    expect(result.balanceState["acc1"]).toBe("loaded");
  });

  it("BALANCES_ERROR — accountId들의 상태를 error로 설정한다", () => {
    const action: ExecutionAction = { type: "BALANCES_ERROR", accountIds: ["acc1"] };
    const result = executionReducer(baseState, action);
    expect(result.balanceState["acc1"]).toBe("error");
  });

  it("BALANCE_LOADING — 단일 계좌 상태를 loading으로 설정한다", () => {
    const action: ExecutionAction = { type: "BALANCE_LOADING", accountId: "acc1" };
    const result = executionReducer(baseState, action);
    expect(result.balanceState["acc1"]).toBe("loading");
  });

  it("BALANCE_LOADED — 단일 계좌 잔고를 업데이트한다", () => {
    const action: ExecutionAction = {
      type: "BALANCE_LOADED",
      accountId: "acc1",
      positions: [],
      deposit: 2000000,
      orderable: 1500000,
      depositUsd: null,
      overseasUnknown: true,
    };
    const result = executionReducer(baseState, action);
    expect(result.depositKrw["acc1"]).toBe(2000000);
    expect(result.overseasUnknown["acc1"]).toBe(true);
    expect(result.orderableKrw["acc1"]).toBe(1500000);
    expect(result.balanceState["acc1"]).toBe("loaded");
  });

  it("BALANCE_ERROR — is404=true이면 not_found로 설정한다", () => {
    const action: ExecutionAction = { type: "BALANCE_ERROR", accountId: "acc1", is404: true };
    const result = executionReducer(baseState, action);
    expect(result.balanceState["acc1"]).toBe("not_found");
  });

  it("BALANCE_ERROR — is404=false이면 error로 설정한다", () => {
    const action: ExecutionAction = { type: "BALANCE_ERROR", accountId: "acc1", is404: false };
    const result = executionReducer(baseState, action);
    expect(result.balanceState["acc1"]).toBe("error");
  });

  it("PRICES_START — priceState를 loading으로 설정한다", () => {
    const action: ExecutionAction = { type: "PRICES_START", total: 5 };
    const result = executionReducer(baseState, action);
    expect(result.priceState).toBe("loading");
    expect(result.priceLoadProgress).toEqual({ loaded: 0, total: 5 });
  });

  it("PRICES_PROGRESS — loaded 카운트를 업데이트한다", () => {
    const state = { ...baseState, priceLoadProgress: { loaded: 0, total: 5 } };
    const action: ExecutionAction = { type: "PRICES_PROGRESS", loaded: 3 };
    const result = executionReducer(state, action);
    expect(result.priceLoadProgress.loaded).toBe(3);
  });

  it("PRICES_DONE — 가격 데이터를 설정하고 priceState를 loaded로 설정한다", () => {
    const action: ExecutionAction = {
      type: "PRICES_DONE",
      krw: { "005930": 70000 },
      usd: { AAPL: 150 },
      usdRate: 1350,
    };
    const result = executionReducer(baseState, action);
    expect(result.livePricesKrw["005930"]).toBe(70000);
    expect(result.livePricesUsd["AAPL"]).toBe(150);
    expect(result.globalUsdRate).toBe(1350);
    expect(result.priceState).toBe("loaded");
  });

  it("PRICES_DONE — krw가 비어있으면 priceState를 error로 설정한다", () => {
    const action: ExecutionAction = { type: "PRICES_DONE", krw: {}, usd: {}, usdRate: null };
    const result = executionReducer(baseState, action);
    expect(result.priceState).toBe("error");
  });

  it("PRICE_RETRY_START — priceRetrying에 ticker를 추가한다", () => {
    const action: ExecutionAction = { type: "PRICE_RETRY_START", ticker: "005930" };
    const result = executionReducer(baseState, action);
    expect(result.priceRetrying.has("005930")).toBe(true);
  });

  it("PRICE_RETRY_DONE — 해당 ticker만 병합하고 다른 값은 보존하며 priceState를 loaded로 전환한다", () => {
    const state: ExecutionState = {
      ...baseState,
      priceState: "error",
      livePricesKrw: { AAPL: 100 },
      priceRetrying: new Set(["005930"]),
    };
    const action: ExecutionAction = {
      type: "PRICE_RETRY_DONE",
      ticker: "005930",
      krw: 70000,
      usdRate: 1350,
    };
    const result = executionReducer(state, action);
    expect(result.livePricesKrw["005930"]).toBe(70000);
    expect(result.livePricesKrw["AAPL"]).toBe(100);
    expect(result.priceRetrying.has("005930")).toBe(false);
    expect(result.globalUsdRate).toBe(1350);
    expect(result.priceState).toBe("loaded");
  });

  it("PRICE_RETRY_ERROR — priceRetrying에서 제거하고 priceState는 변경하지 않는다", () => {
    const state: ExecutionState = {
      ...baseState,
      priceState: "error",
      priceRetrying: new Set(["005930"]),
    };
    const action: ExecutionAction = { type: "PRICE_RETRY_ERROR", ticker: "005930" };
    const result = executionReducer(state, action);
    expect(result.priceRetrying.has("005930")).toBe(false);
    expect(result.priceState).toBe("error");
  });

  it("SET_ORDER_TYPE — 주문 유형을 업데이트한다", () => {
    const action: ExecutionAction = { type: "SET_ORDER_TYPE", orderType: "LIMIT" };
    const result = executionReducer(baseState, action);
    expect(result.orderType).toBe("LIMIT");
  });

  it("SET_STRATEGY — 실행 전략을 업데이트한다", () => {
    const action: ExecutionAction = { type: "SET_STRATEGY", strategy: "TWO_PHASE" };
    const result = executionReducer(baseState, action);
    expect(result.strategy).toBe("TWO_PHASE");
  });

  it("TOGGLE_SELECTED — 선택되지 않은 키를 추가한다", () => {
    const action: ExecutionAction = { type: "TOGGLE_SELECTED", key: "buy_005930_acc1" };
    const result = executionReducer(baseState, action);
    expect(result.selected.has("buy_005930_acc1")).toBe(true);
  });

  it("TOGGLE_SELECTED — 이미 선택된 키를 제거한다", () => {
    const state = { ...baseState, selected: new Set(["buy_005930_acc1"]) };
    const action: ExecutionAction = { type: "TOGGLE_SELECTED", key: "buy_005930_acc1" };
    const result = executionReducer(state, action);
    expect(result.selected.has("buy_005930_acc1")).toBe(false);
  });

  it("EXECUTE_START — phase를 executing으로 설정한다", () => {
    const action: ExecutionAction = { type: "EXECUTE_START" };
    const result = executionReducer(baseState, action);
    expect(result.phase).toBe("executing");
    expect(result.errorMsg).toBeNull();
  });

  it("EXECUTE_SUCCESS — phase를 result로 설정한다", () => {
    const action: ExecutionAction = { type: "EXECUTE_SUCCESS", results: [] };
    const result = executionReducer(baseState, action);
    expect(result.phase).toBe("result");
  });

  it("EXECUTE_ERROR — phase를 confirm으로 되돌리고 에러 메시지를 설정한다", () => {
    const state = { ...baseState, phase: "executing" as const };
    const action: ExecutionAction = { type: "EXECUTE_ERROR", msg: "오류 발생" };
    const result = executionReducer(state, action);
    expect(result.phase).toBe("confirm");
    expect(result.errorMsg).toBe("오류 발생");
  });

  it("ADD_BUY_ACCOUNT — 매수 계좌를 추가한다", () => {
    const action: ExecutionAction = {
      type: "ADD_BUY_ACCOUNT",
      ticker: "005930",
      accountId: "acc2",
    };
    const result = executionReducer(baseState, action);
    expect(result.buyAccounts["005930"]).toContain("acc2");
  });

  it("REMOVE_BUY_ACCOUNT — 매수 계좌를 제거한다", () => {
    const state = {
      ...baseState,
      buyAccounts: { "005930": ["acc1", "acc2"] },
      selected: new Set(["buy_005930_acc1"]),
    };
    const action: ExecutionAction = {
      type: "REMOVE_BUY_ACCOUNT",
      ticker: "005930",
      accountId: "acc1",
    };
    const result = executionReducer(state, action);
    expect(result.buyAccounts["005930"]).not.toContain("acc1");
    expect(result.selected.has("buy_005930_acc1")).toBe(false);
  });

  it("CONFIRM_CLICK — confirmed를 true로 설정한다", () => {
    const action: ExecutionAction = { type: "CONFIRM_CLICK" };
    const result = executionReducer(baseState, action);
    expect(result.confirmed).toBe(true);
  });

  it("SET_QTY — 수량을 업데이트한다", () => {
    const action: ExecutionAction = { type: "SET_QTY", key: "buy_005930_acc1", qty: 5 };
    const result = executionReducer(baseState, action);
    expect(result.qtyOverrides["buy_005930_acc1"]).toBe(5);
  });

  it("SET_QTY — max(보유 수량)를 넘는 입력은 max로 자른다", () => {
    const action: ExecutionAction = { type: "SET_QTY", key: "sell_AAPL_acc1", qty: 100, max: 5 };
    const result = executionReducer(baseState, action);
    expect(result.qtyOverrides["sell_AAPL_acc1"]).toBe(5);
  });

  it("SET_QTY_AND_SELECT — qty > 0이면 selected에 추가한다", () => {
    const action: ExecutionAction = { type: "SET_QTY_AND_SELECT", key: "buy_005930_acc1", qty: 3 };
    const result = executionReducer(baseState, action);
    expect(result.qtyOverrides["buy_005930_acc1"]).toBe(3);
    expect(result.selected.has("buy_005930_acc1")).toBe(true);
  });

  it("SET_QTY_AND_SELECT — qty === 0이면 selected에서 제거한다", () => {
    const state = { ...baseState, selected: new Set(["buy_005930_acc1"]) };
    const action: ExecutionAction = { type: "SET_QTY_AND_SELECT", key: "buy_005930_acc1", qty: 0 };
    const result = executionReducer(state, action);
    expect(result.selected.has("buy_005930_acc1")).toBe(false);
  });
});

// ── getActionableItems ────────────────────────────────────────────────────────

describe("getActionableItems", () => {
  it("shares_to_trade가 null인 아이템을 필터링한다", () => {
    const analysis = {
      ...mockAnalysis,
      items: [
        ...mockAnalysis.items,
        { ...mockAnalysis.items[0]!, ticker: "CASH", shares_to_trade: null },
      ],
    };
    const result = getActionableItems(analysis);
    expect(result.every((i) => i.shares_to_trade !== null)).toBe(true);
  });

  it("shares_to_trade가 1 미만인 아이템을 필터링한다", () => {
    const analysis = {
      ...mockAnalysis,
      items: [
        { ...mockAnalysis.items[0]!, shares_to_trade: 0 },
        { ...mockAnalysis.items[1]!, shares_to_trade: 5 },
      ],
    };
    const result = getActionableItems(analysis);
    expect(result).toHaveLength(1);
    expect(result[0]!.ticker).toBe("AAPL");
  });

  it("매수·매도 아이템을 모두 반환한다", () => {
    const result = getActionableItems(mockAnalysis);
    expect(result).toHaveLength(2);
  });
});

// ── useRebalancingBalances ────────────────────────────────────────────────────

describe("useRebalancingBalances", () => {
  beforeEach(() => vi.clearAllMocks());

  it("loadLiveBalance — 성공 시 BALANCE_LOADED를 dispatch한다", async () => {
    const { fetchBrokerBalance } = await import("@/api/rebalancing");
    vi.mocked(fetchBrokerBalance).mockResolvedValue({
      account_id: "acc1",
      account_name: "KIS 계좌",
      is_mock: false,
      positions: [
        {
          ticker: "005930",
          quantity: 10,
          value_krw: 700000,
          avg_price: 70000,
          current_price: 70000,
          name: "삼성전자",
          market: "KRX",
        },
      ],
      deposit_krw: 1000000,
      orderable_krw: 800000,
      error: null,
    });

    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingBalances(dispatch, mockKisAccounts), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.loadLiveBalance("acc1");
    });

    expect(dispatch).toHaveBeenCalledWith({ type: "BALANCE_LOADING", accountId: "acc1" });
    expect(dispatch).toHaveBeenCalledWith(
      expect.objectContaining({ type: "BALANCE_LOADED", accountId: "acc1" }),
    );
  });

  it("loadLiveBalance — 에러 시 BALANCE_ERROR를 dispatch한다", async () => {
    const { fetchBrokerBalance } = await import("@/api/rebalancing");
    vi.mocked(fetchBrokerBalance).mockRejectedValue(new Error("네트워크 오류"));

    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingBalances(dispatch, mockKisAccounts), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.loadLiveBalance("acc1");
    });

    expect(dispatch).toHaveBeenCalledWith({ type: "BALANCE_LOADING", accountId: "acc1" });
    expect(dispatch).toHaveBeenCalledWith(
      expect.objectContaining({ type: "BALANCE_ERROR", accountId: "acc1" }),
    );
  });

  it("loadAllLiveBalances — tradableAccounts가 비어있으면 아무 것도 하지 않는다", async () => {
    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingBalances(dispatch, []), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.loadAllLiveBalances();
    });

    expect(dispatch).not.toHaveBeenCalled();
  });

  it("loadAllLiveBalances — 성공 시 BALANCES_LOADED를 dispatch한다", async () => {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([
      {
        account_id: "acc1",
        account_name: "KIS 계좌",
        is_mock: false,
        positions: [],
        deposit_krw: 1000000,
        orderable_krw: 800000,
        error: null,
      },
    ]);

    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingBalances(dispatch, mockKisAccounts), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.loadAllLiveBalances();
    });

    expect(dispatch).toHaveBeenCalledWith(expect.objectContaining({ type: "BALANCES_START" }));
    expect(dispatch).toHaveBeenCalledWith(expect.objectContaining({ type: "BALANCES_LOADED" }));
  });

  it("loadAllLiveBalances — 에러 응답 시 states에 error를 설정한다", async () => {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([
      {
        account_id: "acc1",
        account_name: "KIS 계좌",
        is_mock: false,
        positions: [],
        deposit_krw: 0,
        orderable_krw: null,
        error: "Failed",
      },
    ]);

    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingBalances(dispatch, mockKisAccounts), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.loadAllLiveBalances();
    });

    const loadedCall = dispatch.mock.calls.find((c) => c[0].type === "BALANCES_LOADED");
    expect(loadedCall).toBeDefined();
    expect(loadedCall![0].states["acc1"]).toBe("error");
  });
});

// ── useRebalancingPrices ──────────────────────────────────────────────────────

describe("useRebalancingPrices", () => {
  beforeEach(() => vi.clearAllMocks());

  it("loadAllPrices — 아이템이 없으면 아무 것도 하지 않는다", async () => {
    const emptyAnalysis = { ...mockAnalysis, items: [] };
    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingPrices(dispatch, emptyAnalysis));

    await act(async () => {
      await result.current.loadAllPrices();
    });

    expect(dispatch).not.toHaveBeenCalled();
  });

  it("loadAllPrices — 성공 시 PRICES_DONE을 dispatch한다", async () => {
    const { fetchStockPricesBatch } = await import("@/api/assets");
    vi.mocked(fetchStockPricesBatch).mockResolvedValue({
      "005930": { price_krw: 70000, price_usd: null, usd_rate: null },
    });

    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingPrices(dispatch, mockAnalysis));

    await act(async () => {
      await result.current.loadAllPrices();
    });

    expect(dispatch).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "PRICES_DONE",
        krw: expect.objectContaining({ "005930": 70000 }),
      }),
    );
  });

  it("loadAllPrices — PRICES_DONE 또는 PRICES_START를 dispatch한다", async () => {
    const { fetchStockPricesBatch } = await import("@/api/assets");
    vi.mocked(fetchStockPricesBatch).mockResolvedValue({
      FRESH1: { price_krw: 80000, price_usd: null, usd_rate: null },
    });

    const dispatch = vi.fn();
    // Use a fresh analysis with unique tickers to avoid price cache
    const freshAnalysis: RebalancingAnalysis = {
      ...mockAnalysis,
      items: [{ ...mockAnalysis.items[0]!, ticker: "FRESH1" }],
      ticker_account_map: {},
    };
    const { result } = renderHook(() => useRebalancingPrices(dispatch, freshAnalysis));

    await act(async () => {
      await result.current.loadAllPrices();
    });

    const types = dispatch.mock.calls.map((c) => c[0].type);
    // At least PRICES_DONE should have been called
    expect(types).toContain("PRICES_DONE");
  });

  it("loadAllPrices — 실패 결과는 세션 캐시에 저장하지 않아 재호출 시 다시 요청한다", async () => {
    const { fetchStockPricesBatch } = await import("@/api/assets");
    const freshAnalysis: RebalancingAnalysis = {
      ...mockAnalysis,
      items: [{ ...mockAnalysis.items[0]!, ticker: "RETRY_CACHE_TEST" }],
      ticker_account_map: {},
    };
    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingPrices(dispatch, freshAnalysis));

    vi.mocked(fetchStockPricesBatch).mockResolvedValueOnce({
      RETRY_CACHE_TEST: { price_krw: null, price_usd: null, usd_rate: null },
    });
    await act(async () => {
      await result.current.loadAllPrices();
    });

    vi.mocked(fetchStockPricesBatch).mockResolvedValueOnce({
      RETRY_CACHE_TEST: { price_krw: 90000, price_usd: null, usd_rate: null },
    });
    await act(async () => {
      await result.current.loadAllPrices();
    });

    expect(fetchStockPricesBatch).toHaveBeenCalledTimes(2);
    const pricesDoneCalls = dispatch.mock.calls
      .map((c) => c[0])
      .filter((a) => a.type === "PRICES_DONE");
    const lastPricesDone = pricesDoneCalls[pricesDoneCalls.length - 1];
    expect(lastPricesDone.krw["RETRY_CACHE_TEST"]).toBe(90000);
  });

  it("loadAllPrices — STOCK_KIS 계좌 보유 티커는 account_id를 함께 전달한다", async () => {
    const { fetchStockPricesBatch } = await import("@/api/assets");
    vi.mocked(fetchStockPricesBatch).mockResolvedValue({
      KIS_TICKER: { price_krw: 12345, price_usd: null, usd_rate: null },
    });

    const freshAnalysis: RebalancingAnalysis = {
      ...mockAnalysis,
      items: [{ ...mockAnalysis.items[0]!, ticker: "KIS_TICKER" }],
      ticker_account_map: {
        KIS_TICKER: [
          {
            account_id: "acc-kis-1",
            account_name: "KIS 계좌",
            asset_type: "STOCK_KIS",
            quantity: 1,
            value_krw: 12345,
            is_mock_mode: false,
          },
        ],
      },
    };
    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingPrices(dispatch, freshAnalysis));

    await act(async () => {
      await result.current.loadAllPrices();
    });

    expect(fetchStockPricesBatch).toHaveBeenCalledWith([
      expect.objectContaining({ ticker: "KIS_TICKER", account_id: "acc-kis-1" }),
    ]);
  });

  it("retryPrice — 성공 시 PRICE_RETRY_START 후 PRICE_RETRY_DONE을 dispatch한다", async () => {
    const { fetchStockPrice } = await import("@/api/assets");
    vi.mocked(fetchStockPrice).mockResolvedValue({
      price_krw: 71000,
      price_usd: null,
      usd_rate: null,
    });

    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingPrices(dispatch, mockAnalysis));

    await act(async () => {
      await result.current.retryPrice("005930", "KRX");
    });

    const types = dispatch.mock.calls.map((c) => c[0].type);
    expect(types).toEqual(["PRICE_RETRY_START", "PRICE_RETRY_DONE"]);
    expect(dispatch).toHaveBeenCalledWith(
      expect.objectContaining({ type: "PRICE_RETRY_DONE", ticker: "005930", krw: 71000 }),
    );
  });

  it("retryPrice — STOCK_KIS 계좌 보유 티커는 account_id를 함께 전달한다", async () => {
    const { fetchStockPrice } = await import("@/api/assets");
    vi.mocked(fetchStockPrice).mockResolvedValue({
      price_krw: 71000,
      price_usd: null,
      usd_rate: null,
    });

    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingPrices(dispatch, mockAnalysis));

    await act(async () => {
      await result.current.retryPrice("005930", "KRX");
    });

    expect(fetchStockPrice).toHaveBeenCalledWith("005930", "KRX", "acc1");
  });

  it("retryPrice — 가격이 둘 다 null이면 PRICE_RETRY_ERROR를 dispatch하고 toast를 띄운다", async () => {
    const { fetchStockPrice } = await import("@/api/assets");
    const { toast } = await import("@/utils/toast");
    vi.mocked(fetchStockPrice).mockResolvedValue({
      price_krw: null,
      price_usd: null,
      usd_rate: null,
    });

    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingPrices(dispatch, mockAnalysis));

    await act(async () => {
      await result.current.retryPrice("005930", "KRX");
    });

    expect(dispatch).toHaveBeenCalledWith({ type: "PRICE_RETRY_ERROR", ticker: "005930" });
    expect(toast).toHaveBeenCalled();
  });

  it("retryPrice — 예외 발생 시 PRICE_RETRY_ERROR를 dispatch하고 toast를 띄운다", async () => {
    const { fetchStockPrice } = await import("@/api/assets");
    const { toast } = await import("@/utils/toast");
    vi.mocked(fetchStockPrice).mockRejectedValue(new Error("network error"));

    const dispatch = vi.fn();
    const { result } = renderHook(() => useRebalancingPrices(dispatch, mockAnalysis));

    await act(async () => {
      await result.current.retryPrice("005930", "KRX");
    });

    expect(dispatch).toHaveBeenCalledWith({ type: "PRICE_RETRY_ERROR", ticker: "005930" });
    expect(toast).toHaveBeenCalled();
  });
});

// ── useRebalancingExecution ───────────────────────────────────────────────────

describe("useRebalancingExecution", () => {
  beforeEach(() => vi.clearAllMocks());

  it("초기 상태가 올바르게 설정된다", async () => {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    const { fetchStockPrice } = await import("@/api/assets");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);
    vi.mocked(fetchStockPrice).mockResolvedValue({
      price_krw: 70000,
      price_usd: null,
      usd_rate: null,
    });

    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: mockAnalysis,
          accounts: mockKisAccounts,
        }),
      { wrapper: createWrapper() },
    );

    expect(result.current.state.phase).toBe("confirm");
    expect(result.current.state.orderType).toBe("MARKET");
    expect(result.current.tradableAccounts).toHaveLength(1);
  });

  it("handleExecute — 주문 실행 후 동기화 데이터와 실행 이력을 함께 무효화한다", async () => {
    const { fetchAllBrokerBalances, executeRebalancing } = await import("@/api/rebalancing");
    const { invalidateSyncData, invalidateRebalancingHistoryData } =
      await import("@/utils/queryInvalidation");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);
    vi.mocked(executeRebalancing).mockResolvedValue([]);

    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: mockAnalysis,
          accounts: mockKisAccounts,
        }),
      { wrapper: createWrapper() },
    );
    expect(result.current.orders.length).toBeGreaterThan(0);

    await act(async () => {
      await result.current.handleExecute();
    });

    expect(executeRebalancing).toHaveBeenCalledTimes(1);
    expect(invalidateSyncData).toHaveBeenCalledTimes(1);
    expect(invalidateRebalancingHistoryData).toHaveBeenCalledTimes(1);
  });

  describe("handleExecute 실패 분류 (plans/109 A3)", () => {
    async function runFailure(error: unknown) {
      const { fetchAllBrokerBalances, executeRebalancing } = await import("@/api/rebalancing");
      vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);
      vi.mocked(executeRebalancing).mockReset();
      vi.mocked(executeRebalancing).mockRejectedValueOnce(error);
      vi.mocked(executeRebalancing).mockResolvedValue([]);
      const { result } = renderHook(
        () =>
          useRebalancingExecution({
            portfolioId: "p1",
            analysis: mockAnalysis,
            accounts: mockKisAccounts,
          }),
        { wrapper: createWrapper() },
      );
      await act(async () => {
        await result.current.handleExecute();
      });
      return { result, executeRebalancing: vi.mocked(executeRebalancing) };
    }
    const keyOf = (call: unknown[]) => (call[1] as { idempotency_key: string }).idempotency_key;

    it("타임아웃(응답 없음)이면 재실행을 막아 두 번째 주문이 나가지 않는다", async () => {
      const { result, executeRebalancing } = await runFailure(new Error("timeout"));
      expect(result.current.state.executionUncertain).toBe(true);
      expect(result.current.state.errorMsg).toContain("확인하지 못했습니다");

      await act(async () => {
        await result.current.handleExecute();
      });
      expect(executeRebalancing).toHaveBeenCalledTimes(1);
    });

    it("5xx도 접수 여부를 모르므로 재실행을 막는다", async () => {
      const { result } = await runFailure({ response: { status: 502 } });
      expect(result.current.state.executionUncertain).toBe(true);
    });

    it("409(이미 접수)는 서버 문구를 보여주고 재실행을 막는다", async () => {
      const { result } = await runFailure({
        response: { status: 409, data: { detail: "이미 접수된 주문입니다." } },
      });
      expect(result.current.state.executionUncertain).toBe(true);
      expect(result.current.state.errorMsg).toBe("이미 접수된 주문입니다.");
    });

    it("검증 거절(4xx)은 새 키로 다시 실행할 수 있다", async () => {
      const { result, executeRebalancing } = await runFailure({
        response: { status: 422, data: { detail: "수량 오류" } },
      });
      expect(result.current.state.executionUncertain).toBe(false);

      await act(async () => {
        await result.current.handleExecute();
      });
      expect(executeRebalancing).toHaveBeenCalledTimes(2);
      const [first, second] = executeRebalancing.mock.calls;
      expect(keyOf(first!)).toBeTruthy();
      expect(keyOf(first!)).not.toBe(keyOf(second!));
    });
  });

  it("시장가 주문에도 조회한 현재가를 reference_price로 실어 결과·이력 가격이 비지 않는다 (plans/90 B7)", async () => {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    const { fetchStockPricesBatch } = await import("@/api/assets");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);
    vi.mocked(fetchStockPricesBatch).mockResolvedValue({
      "005930": { price_krw: 70000, price_usd: null, usd_rate: null },
    });

    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: mockAnalysis,
          accounts: mockKisAccounts,
        }),
      { wrapper: createWrapper() },
    );
    await act(async () => {
      await result.current.loadAllPrices();
    });

    const buy = result.current.orders.find((o) => o.ticker === "005930");
    expect(buy?.order_type).toBe("MARKET");
    expect(buy?.limit_price).toBeNull();
    // 모듈 가격 캐시가 앞 테스트 값을 줄 수 있어 고정값 대신 화면이 쓰는 실시간 가격과 비교한다
    const live = result.current.state.livePricesKrw["005930"];
    expect(live).toBeGreaterThan(0);
    expect(buy?.reference_price).toBe(live);
  });

  it("매수만(BUY_ONLY)을 고르면 매도 주문이 빠지고 매수만 남는다 (plans/63 P0-1)", async () => {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);

    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: mockAnalysis,
          accounts: mockKisAccounts,
        }),
      { wrapper: createWrapper() },
    );
    expect(result.current.orders.some((o) => o.side === "SELL")).toBe(true);

    act(() => {
      result.current.dispatch({ type: "SET_STRATEGY", strategy: "BUY_ONLY" });
    });

    expect(result.current.orders.length).toBeGreaterThan(0);
    expect(result.current.orders.every((o) => o.side === "BUY")).toBe(true);
    expect(result.current.getSellRows("acc1")).toEqual([]);
  });

  it("actionableItems에서 거래 가능한 아이템만 반환한다", async () => {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);

    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: mockAnalysis,
          accounts: mockKisAccounts,
        }),
      { wrapper: createWrapper() },
    );

    expect(result.current.actionableItems).toHaveLength(2);
  });

  it("dispatch를 통해 orderType을 변경할 수 있다", async () => {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);

    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: mockAnalysis,
          accounts: mockKisAccounts,
        }),
      { wrapper: createWrapper() },
    );

    act(() => {
      result.current.dispatch({ type: "SET_ORDER_TYPE", orderType: "LIMIT" });
    });

    expect(result.current.state.orderType).toBe("LIMIT");
  });

  it("getLimitPriceNative — 해외종목은 소수점 2자리로 반올림해 반환한다", async () => {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);

    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: mockAnalysis,
          accounts: mockKisAccounts,
        }),
      { wrapper: createWrapper() },
    );

    act(() => {
      result.current.dispatch({
        type: "PRICES_DONE",
        krw: {},
        usd: { AAPL: 180.336789 },
        usdRate: 1350,
      });
    });

    expect(result.current.getLimitPriceNative("sell_AAPL_acc1", "AAPL", "NASDAQ")).toBe(180.34);
  });

  it("getLimitPriceNative — 사용자가 직접 입력한 해외 지정가도 소수점 2자리로 반올림한다", async () => {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);

    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: mockAnalysis,
          accounts: mockKisAccounts,
        }),
      { wrapper: createWrapper() },
    );

    act(() => {
      result.current.dispatch({
        type: "SET_LIMIT_PRICE",
        key: "sell_AAPL_acc1",
        price: 233.34 - 1e-14, // 부동소수점 오차로 소수점이 길어진 값 시뮬레이션
      });
    });

    expect(result.current.getLimitPriceNative("sell_AAPL_acc1", "AAPL", "NASDAQ")).toBe(233.34);
  });
});

describe("useRebalancingExecution — 해외 잔고 조회 실패 (계획 57 B5)", () => {
  beforeEach(() => vi.clearAllMocks());

  async function ordersAfterLiveBalance(overseasUnknown: boolean) {
    const { fetchAllBrokerBalances } = await import("@/api/rebalancing");
    vi.mocked(fetchAllBrokerBalances).mockResolvedValue([]);
    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: mockAnalysis,
          accounts: mockKisAccounts,
        }),
      { wrapper: createWrapper() },
    );
    // 실시간 잔고에 국내 종목만 있다(해외 잔고 조회 실패 시의 응답 형태)
    act(() => {
      result.current.dispatch({
        type: "BALANCE_LOADED",
        accountId: "acc1",
        positions: [
          {
            ticker: "005930",
            name: "삼성전자",
            market: "KRX",
            quantity: 10,
            avg_price: 70000,
            current_price: 70000,
            value_krw: 700000,
          },
        ],
        deposit: 5000000,
        orderable: null,
        depositUsd: null,
        overseasUnknown,
      });
    });
    return result.current.orders;
  }

  it("해외 잔고를 모르면 해외 매도 행을 마지막 동기화 수량으로 유지한다", async () => {
    const orders = await ordersAfterLiveBalance(true);
    expect(orders.some((o) => o.ticker === "AAPL" && o.side === "SELL")).toBe(true);
  });

  it("해외 잔고를 알고 실제로 없으면 해외 매도 행을 만들지 않는다", async () => {
    const orders = await ordersAfterLiveBalance(false);
    expect(orders.some((o) => o.ticker === "AAPL" && o.side === "SELL")).toBe(false);
  });
});

// ── 매도 수량 보유량 상한 (계획 59 B3) ─────────────────────────────────────────

describe("useRebalancingExecution — 매도 수량은 실행 계좌 보유량을 넘지 않는다", () => {
  // 주문 불가(수동) 계좌 보유분까지 합친 매도 권장량(-50)이 KIS 계좌 보유량(5)보다 크다
  const analysis: RebalancingAnalysis = {
    ...mockAnalysis,
    items: [{ ...mockAnalysis.items[1]!, shares_to_trade: -50 }],
    ticker_account_map: {
      AAPL: [
        { ...mockAnalysis.ticker_account_map.AAPL![0]!, quantity: 5 },
        {
          account_id: "manual1",
          account_name: "수동 계좌",
          asset_type: "STOCK_OTHER",
          quantity: 100,
          value_krw: 18000000,
          is_mock_mode: false,
        },
      ],
    },
  };

  it("권장 매도 수량과 주문 수량을 보유량으로 자른다", () => {
    const { result } = renderHook(
      () => useRebalancingExecution({ portfolioId: "p1", analysis, accounts: mockKisAccounts }),
      { wrapper: createWrapper() },
    );
    expect(result.current.getSellRows("acc1")[0]?.suggestedQty).toBe(5);

    act(() => {
      // max 없이 들어온 과거 입력값도 주문 생성 시 잘린다
      result.current.dispatch({ type: "SET_QTY", key: "sell_AAPL_acc1", qty: 100 });
    });
    if (!result.current.state.selected.has("sell_AAPL_acc1")) {
      act(() => result.current.dispatch({ type: "TOGGLE_SELECTED", key: "sell_AAPL_acc1" }));
    }
    const sell = result.current.orders.find((o) => o.side === "SELL" && o.ticker === "AAPL");
    expect(sell?.quantity).toBe(5);
  });

  // 계좌 현금 바만 상한 없이 override 수량으로 매도 대금을 잡아 전체 요약·실제 주문보다 크게 보였다(plans/98 C)
  it("계좌별 매도 예상 대금도 보유량 기준으로 잡는다", async () => {
    const { result } = renderHook(
      () => useRebalancingExecution({ portfolioId: "p1", analysis, accounts: mockKisAccounts }),
      { wrapper: createWrapper() },
    );
    await waitFor(() => expect(result.current.state.priceState).not.toBe("loading"));
    act(() => {
      result.current.dispatch({
        type: "PRICES_DONE",
        krw: { AAPL: 200000 },
        usd: {},
        usdRate: null,
      });
      result.current.dispatch({ type: "SET_QTY_AND_SELECT", key: "sell_AAPL_acc1", qty: 100 });
    });
    expect(result.current.getCashAnalysis("acc1").sellProceeds).toBe(5 * 200000);
  });
});

// plans/140: 키움 계좌는 원화·달러를 따로 보고, 달러 부족분은 원화주문 계좌만 원화로 메운다
describe("useRebalancingExecution — 키움 통화별 현금 분석", () => {
  const usAnalysis: RebalancingAnalysis = {
    ...mockAnalysis,
    items: [
      {
        ticker: "AAPL",
        name: "Apple Inc.",
        market: "NASDAQ",
        target_weight_pct: 100,
        current_weight_pct: 90,
        weight_diff_pct: 10,
        current_value_krw: 900000,
        target_value_krw: 1000000,
        diff_krw: 100000,
        shares_to_trade: 2,
        current_price_krw: 100000,
      },
    ],
    ticker_account_map: {},
  };

  function kiwoomAccount(krwOrder: boolean): AssetAccount {
    return {
      id: "kw1",
      name: "키움 계좌",
      asset_type: "STOCK_KIWOOM",
      data_source: "KIWOOM_API",
      deposit_krw: 0,
      deposit_usd: null,
      is_mock_mode: true,
      krw_overseas_order: krwOrder,
      target_portfolio_id: null,
    } as unknown as AssetAccount;
  }

  async function setup(krwOrder: boolean, depositUsd: number | null, assetType = "STOCK_KIWOOM") {
    const { result } = renderHook(
      () =>
        useRebalancingExecution({
          portfolioId: "p1",
          analysis: usAnalysis,
          accounts: [{ ...kiwoomAccount(krwOrder), asset_type: assetType } as AssetAccount],
        }),
      { wrapper: createWrapper() },
    );
    await waitFor(() => expect(result.current.state.priceState).not.toBe("loading"));
    act(() => {
      result.current.dispatch({
        type: "BALANCE_LOADED",
        accountId: "kw1",
        positions: [],
        deposit: 500000,
        orderable: 500000,
        depositUsd,
        overseasUnknown: depositUsd === null,
      });
      result.current.dispatch({
        type: "PRICES_DONE",
        krw: { AAPL: 100000 },
        usd: { AAPL: 100 },
        usdRate: 1000,
      });
      result.current.dispatch({ type: "SET_ORDER_TYPE", orderType: "LIMIT" });
      if (!result.current.state.selected.has("buy_AAPL_kw1")) {
        result.current.dispatch({ type: "SET_QTY_AND_SELECT", key: "buy_AAPL_kw1", qty: 2 });
      }
    });
    return result;
  }

  it("달러로 충분하면 원화 매수필요에 해외 몫을 넣지 않는다", async () => {
    const result = await setup(false, 1000);
    const cash = result.current.getCashAnalysis("kw1");
    expect(cash.usd?.required).toBeCloseTo(2 * 100 * 1.003);
    expect(cash.usd?.shortfall).toBe(0);
    expect(cash.buyCost).toBe(0);
    expect(cash.surplus).toBe(500000);
  });

  it("일반 계좌의 달러 부족은 원화로 메우지 않는다(건너뜀 예정)", async () => {
    const result = await setup(false, 50);
    const cash = result.current.getCashAnalysis("kw1");
    expect(cash.usd?.shortfall).toBeCloseTo(200.6 - 50);
    expect(cash.usd?.krwForUsdShortfall).toBe(0);
    expect(cash.buyCost).toBe(0);
  });

  it("메리츠는 달러로만 판정한다 — 원화주문 표시가 있어도 원화로 메우지 않는다", async () => {
    const result = await setup(true, 50, "STOCK_MERITZ");
    const cash = result.current.getCashAnalysis("kw1");
    expect(cash.usd?.shortfall).toBeCloseTo(200.6 - 50);
    expect(cash.usd?.krwOrderSupported).toBe(false);
    expect(cash.krwOverseasOrder).toBe(false);
    expect(cash.buyCost).toBe(0);
  });

  it("원화주문 계좌는 달러 부족분의 원화 환산을 원화 매수필요에 더한다", async () => {
    const result = await setup(true, 50);
    const cash = result.current.getCashAnalysis("kw1");
    expect(cash.krwOverseasOrder).toBe(true);
    const expectedKrw = (200.6 - 50) * 1000 * 1.03;
    expect(cash.usd?.krwForUsdShortfall).toBeCloseTo(expectedKrw);
    expect(cash.buyCost).toBeCloseTo(expectedKrw);
  });

  it("달러를 모르면 예전처럼 원화 환산 합계로 본다", async () => {
    const result = await setup(true, null);
    const cash = result.current.getCashAnalysis("kw1");
    expect(cash.usd).toBeNull();
    expect(cash.buyCost).toBeCloseTo(2 * 100 * 1000);
  });

  it("전체 예수금에 달러 예수금의 원화 환산을 더한다", async () => {
    const result = await setup(false, 100);
    expect(result.current.globalCashSummary.totalDeposit).toBe(500000 + 100 * 1000);
  });
});
