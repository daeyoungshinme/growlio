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

vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));

vi.mock("@/utils/error", () => ({
  extractErrorMessage: vi.fn((e: unknown, fallback = "오류") =>
    e instanceof Error ? e.message : fallback,
  ),
  getHttpStatus: vi.fn((e: unknown) => (e as { status?: number })?.status ?? null),
}));

vi.mock("@/context/ExchangeRateContext", () => ({
  useExchangeRateContext: vi.fn(() => ({ rate: 1350, isLoading: false, error: null })),
  ExchangeRateProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock("@/api/rebalancing", () => ({
  analyzePortfolio: vi.fn(),
  fetchBrokerBalance: vi.fn(),
  fetchRebalancingAlerts: vi.fn(),
}));

vi.mock("@/utils/queryInvalidation", () => ({
  invalidateAccountData: vi.fn().mockResolvedValue(undefined),
  invalidateAccountListData: vi.fn().mockResolvedValue(undefined),
  invalidateBrokerCredentialData: vi.fn().mockResolvedValue(undefined),
  invalidateSyncData: vi.fn().mockResolvedValue(undefined),
  invalidateRebalancingHistoryData: vi.fn().mockResolvedValue(undefined),
  invalidatePortfolioData: vi.fn().mockResolvedValue(undefined),
  invalidateDcaData: vi.fn().mockResolvedValue(undefined),
  invalidateTransactionData: vi.fn().mockResolvedValue(undefined),
  invalidateAlertData: vi.fn().mockResolvedValue(undefined),
  invalidateRebalancingAlertData: vi.fn().mockResolvedValue(undefined),
}));

// ── imports ───────────────────────────────────────────────────────────────────

import { api } from "@/api/client";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { invalidateBrokerCredentialData } from "@/utils/queryInvalidation";
import { executionReducer } from "@/hooks/rebalancingExecution/reducer";
import { useAccountMutations } from "@/hooks/useAccountMutations";
import type { ExecutionState } from "@/hooks/rebalancingExecution/types";
import { useAccountPositions } from "@/hooks/useAccountPositions";
import { useOptimizationSuggestions } from "@/hooks/useOptimizationSuggestions";
import { useBacktestDateRange, yearsAgoLocal } from "@/hooks/useBacktestDateRange";
import { useAllocationHistory } from "@/hooks/useAllocationHistory";
import { useAlertCrud } from "@/hooks/useAlertCrud";
import { clearAnalysisCache, useAnalysisState } from "@/hooks/useAnalysisState";
import { useAssetManagementData } from "@/hooks/useAssetManagementData";

// ── helpers ───────────────────────────────────────────────────────────────────

function createWrapper() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  return ({ children }: { children: React.ReactNode }) =>
    React.createElement(QueryClientProvider, { client: qc }, children);
}

// ─── useAccountPositions ──────────────────────────────────────────────────────

describe("useAccountPositions", () => {
  beforeEach(() => vi.clearAllMocks());

  it("enabled=false이면 빈 배열을 반환하고 API를 호출하지 않는다", () => {
    const { result } = renderHook(() => useAccountPositions("acc-1", false), {
      wrapper: createWrapper(),
    });
    expect(result.current).toEqual([]);
    expect(vi.mocked(api.get)).not.toHaveBeenCalled();
  });

  it("accountId가 빈 문자열이면 조회하지 않는다", () => {
    const { result } = renderHook(() => useAccountPositions("", true), {
      wrapper: createWrapper(),
    });
    expect(result.current).toEqual([]);
  });

  it("데이터를 로드하면 positions 배열을 반환한다", async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: { positions: [{ ticker: "005930", name: "삼성전자", qty: 10 }] },
    });

    const { result } = renderHook(() => useAccountPositions("acc-1", true), {
      wrapper: createWrapper(),
    });

    await waitFor(() => expect(result.current).toHaveLength(1));
    expect(result.current[0]!.ticker).toBe("005930");
    expect(result.current[0]!.qty).toBe(10);
  });

  it("데이터 없으면 빈 배열을 반환한다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: { positions: [] } });

    const { result } = renderHook(() => useAccountPositions("acc-1", true), {
      wrapper: createWrapper(),
    });

    await waitFor(() => expect(vi.mocked(api.get)).toHaveBeenCalled());
    expect(result.current).toEqual([]);
  });
});

// ─── useOptimizationSuggestions ───────────────────────────────────────────────

describe("useOptimizationSuggestions", () => {
  beforeEach(() => vi.clearAllMocks());

  it("로딩 중 isLoading이 true다", () => {
    vi.mocked(api.get).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useOptimizationSuggestions(), { wrapper: createWrapper() });
    expect(result.current.isLoading).toBe(true);
    expect(result.current.suggestions).toBeUndefined();
  });

  it("데이터를 로드하면 suggestions를 반환한다", async () => {
    const mockData = [
      {
        month: 1,
        ticker: "005930",
        name: "삼성전자",
        market: "KOSPI",
        estimated_monthly_krw: 50000,
        current_monthly_total_krw: 30000,
      },
    ];
    vi.mocked(api.get).mockResolvedValue({ data: mockData });

    const { result } = renderHook(() => useOptimizationSuggestions(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.suggestions).toEqual(mockData);
  });
});

// ─── useBacktestDateRange ─────────────────────────────────────────────────────

describe("useBacktestDateRange", () => {
  it("2월 29일의 N년 전은 평년이면 2월 28일이다 (plans/113 B6)", () => {
    const leapDay = new Date(2028, 1, 29);
    expect(yearsAgoLocal(1, leapDay)).toBe("2027-02-28");
    expect(yearsAgoLocal(4, leapDay)).toBe("2024-02-29");
    expect(yearsAgoLocal(5, new Date(2026, 10, 6))).toBe("2021-11-06");
  });

  it("기본 preset이 5로 설정된다", () => {
    const { result } = renderHook(() => useBacktestDateRange());
    expect(result.current.activePreset).toBe(5);
    expect(typeof result.current.startDate).toBe("string");
    expect(typeof result.current.endDate).toBe("string");
  });

  it("setStartDate 호출 시 날짜가 변경되고 activePreset이 null이 된다", () => {
    const { result } = renderHook(() => useBacktestDateRange());
    act(() => {
      result.current.setStartDate("2020-01-01");
    });
    expect(result.current.startDate).toBe("2020-01-01");
    expect(result.current.activePreset).toBeNull();
  });

  it("setEndDate 호출 시 날짜가 변경되고 activePreset이 null이 된다", () => {
    const { result } = renderHook(() => useBacktestDateRange());
    act(() => {
      result.current.setEndDate("2024-12-31");
    });
    expect(result.current.endDate).toBe("2024-12-31");
    expect(result.current.activePreset).toBeNull();
  });

  it("setPreset(3) 호출 시 activePreset이 3이 된다", () => {
    const { result } = renderHook(() => useBacktestDateRange());
    act(() => {
      result.current.setPreset(3);
    });
    expect(result.current.activePreset).toBe(3);
    expect(result.current.startDate).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("setPreset(30) 호출 시 1월 1일로 시작 날짜가 설정된다", () => {
    const { result } = renderHook(() => useBacktestDateRange());
    act(() => {
      result.current.setPreset(30);
    });
    expect(result.current.startDate).toMatch(/^\d{4}-01-01$/);
    expect(result.current.activePreset).toBe(30);
  });

  it("setPreset 후 setStartDate 호출 시 activePreset이 null이 된다", () => {
    const { result } = renderHook(() => useBacktestDateRange());
    act(() => {
      result.current.setPreset(1);
    });
    expect(result.current.activePreset).toBe(1);
    act(() => {
      result.current.setStartDate("2023-06-01");
    });
    expect(result.current.activePreset).toBeNull();
  });
});

// ─── useAllocationHistory ─────────────────────────────────────────────────────

describe("useAllocationHistory", () => {
  beforeEach(() => vi.clearAllMocks());

  it("데이터 없을 때 빈 배열과 isLoading=true를 반환한다", () => {
    vi.mocked(api.get).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useAllocationHistory(), { wrapper: createWrapper() });
    expect(result.current.isLoading).toBe(true);
    expect(result.current.chartData).toEqual([]);
    expect(result.current.allTypes).toEqual([]);
  });

  it("데이터 로드 시 chartData와 allTypes를 변환한다", async () => {
    const mockData = [
      {
        month: "2024-01-01",
        total_krw: 1000000,
        allocations: [
          { asset_type: "STOCK_KIS", label: "KIS 주식", amount_krw: 700000, weight_pct: 70 },
          { asset_type: "BANK_ACCOUNT", label: "은행", amount_krw: 300000, weight_pct: 30 },
        ],
      },
    ];
    vi.mocked(api.get).mockResolvedValue({ data: mockData });

    const { result } = renderHook(() => useAllocationHistory(12), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.allTypes).toContain("STOCK_KIS");
    expect(result.current.allTypes).toContain("BANK_ACCOUNT");
    expect(result.current.chartData).toHaveLength(1);
    expect(result.current.chartData[0]!["STOCK_KIS"]).toBe(700000);
    expect(result.current.chartData[0]!["BANK_ACCOUNT"]).toBe(300000);
  });

  it("labelMap이 asset_type → label 매핑을 제공한다", async () => {
    const mockData = [
      {
        month: "2024-01-01",
        total_krw: 1000000,
        allocations: [
          { asset_type: "STOCK_KIS", label: "KIS 주식", amount_krw: 700000, weight_pct: 70 },
        ],
      },
    ];
    vi.mocked(api.get).mockResolvedValue({ data: mockData });

    const { result } = renderHook(() => useAllocationHistory(12), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.labelMap["STOCK_KIS"]).toBe("KIS 주식");
  });

  it("reversedMonthly가 역순으로 정렬된다", async () => {
    const mockData = [
      { month: "2024-01-01", total_krw: 100, allocations: [] },
      { month: "2024-02-01", total_krw: 200, allocations: [] },
    ];
    vi.mocked(api.get).mockResolvedValue({ data: mockData });

    const { result } = renderHook(() => useAllocationHistory(12), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.reversedMonthly[0]!.month).toBe("2024-02-01");
    expect(result.current.reversedMonthly[1]!.month).toBe("2024-01-01");
  });

  it("데이터가 빈 배열이면 labelMap이 빈 객체다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: [] });

    const { result } = renderHook(() => useAllocationHistory(12), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.labelMap).toEqual({});
  });
});

// ─── useAlertCrud ─────────────────────────────────────────────────────────────

describe("useAlertCrud", () => {
  beforeEach(() => vi.clearAllMocks());

  it("queryFn에서 items를 로드한다", async () => {
    const mockItems = [{ id: "1", label: "alert-1" }];
    const queryFn = vi.fn().mockResolvedValue(mockItems);

    const { result } = renderHook(
      () =>
        useAlertCrud({
          queryKey: ["coverage-alerts-1"],
          queryFn,
          reactivateFn: vi.fn(),
          deleteFn: vi.fn(),
          invalidateFn: vi.fn(),
        }),
      { wrapper: createWrapper() },
    );

    await waitFor(() => expect(result.current.items).toEqual(mockItems));
  });

  it("reactivateMutation 성공 시 invalidateFn과 toast를 호출한다", async () => {
    const invalidateFn = vi.fn();
    const reactivateFn = vi.fn().mockResolvedValue(undefined);
    const { toast } = await import("@/utils/toast");

    const { result } = renderHook(
      () =>
        useAlertCrud({
          queryKey: ["coverage-alerts-2"],
          queryFn: vi.fn().mockResolvedValue([]),
          reactivateFn,
          deleteFn: vi.fn(),
          invalidateFn,
        }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      await result.current.reactivateMutation.mutateAsync("alert-1");
    });

    expect(reactivateFn.mock.calls[0]![0]).toBe("alert-1");
    expect(invalidateFn).toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith("알림이 재활성화되었습니다", "success");
  });

  it("deleteMutation 성공 시 invalidateFn을 호출한다", async () => {
    const invalidateFn = vi.fn();
    const deleteFn = vi.fn().mockResolvedValue(undefined);

    const { result } = renderHook(
      () =>
        useAlertCrud({
          queryKey: ["coverage-alerts-3"],
          queryFn: vi.fn().mockResolvedValue([]),
          reactivateFn: vi.fn(),
          deleteFn,
          invalidateFn,
        }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      await result.current.deleteMutation.mutateAsync("alert-1");
    });

    expect(deleteFn.mock.calls[0]![0]).toBe("alert-1");
    expect(invalidateFn).toHaveBeenCalled();
  });

  it("reactivateMutation 실패 시 toast를 에러로 호출한다", async () => {
    const { toast } = await import("@/utils/toast");
    const reactivateFn = vi.fn().mockRejectedValue(new Error("서버 오류"));

    const { result } = renderHook(
      () =>
        useAlertCrud({
          queryKey: ["coverage-alerts-4"],
          queryFn: vi.fn().mockResolvedValue([]),
          reactivateFn,
          deleteFn: vi.fn(),
          invalidateFn: vi.fn(),
        }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      try {
        await result.current.reactivateMutation.mutateAsync("alert-1");
      } catch {
        // expected: mutation throws on error, toast assertion follows
      }
    });

    expect(toast).toHaveBeenCalledWith(expect.any(String), "error");
  });
});

// ─── useAnalysisState ────────────────────────────────────────────────────────

describe("useAnalysisState", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clearAnalysisCache();
  });

  it("초기 상태는 모두 null/false다", () => {
    const { result } = renderHook(() => useAnalysisState({ selectedIdStr: "" }), {
      wrapper: createWrapper(),
    });
    expect(result.current.mode).toBeNull();
    expect(result.current.analysis).toBeNull();
    expect(result.current.analyzing).toBe(false);
    expect(result.current.error).toBeNull();
  });

  it("setMode('strategy')가 mode를 설정한다", () => {
    const { result } = renderHook(() => useAnalysisState({ selectedIdStr: "1" }), {
      wrapper: createWrapper(),
    });
    act(() => {
      result.current.setMode("strategy");
    });
    expect(result.current.mode).toBe("strategy");
  });

  it("setMode('rebalancing')가 mode를 설정한다", () => {
    const { result } = renderHook(() => useAnalysisState({ selectedIdStr: "1" }), {
      wrapper: createWrapper(),
    });
    act(() => {
      result.current.setMode("rebalancing");
    });
    expect(result.current.mode).toBe("rebalancing");
    expect(result.current.analysis).toBeNull();
    expect(result.current.error).toBeNull();
  });

  it("triggerRebalancingAnalysis 성공 시 analysis가 설정된다", async () => {
    const { analyzePortfolio } = await import("@/api/rebalancing");
    const mockAnalysis = { portfolio_id: 1, items: [], drift_pct: 5 };
    vi.mocked(analyzePortfolio).mockResolvedValue(mockAnalysis as never);

    const { result } = renderHook(() => useAnalysisState({ selectedIdStr: "1" }), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.triggerRebalancingAnalysis("1");
    });

    expect(result.current.analysis).toEqual(mockAnalysis);
    expect(result.current.analyzing).toBe(false);
    expect(result.current.mode).toBe("rebalancing");
  });

  it("늦게 도착한 이전 요청 응답은 마지막 요청 결과를 덮어쓰지 않는다 (plans/62 B5)", async () => {
    const { analyzePortfolio } = await import("@/api/rebalancing");
    let resolveFirst: (v: unknown) => void = () => {};
    vi.mocked(analyzePortfolio)
      .mockImplementationOnce(() => new Promise((r) => (resolveFirst = r)) as never)
      .mockResolvedValueOnce({ portfolio_id: 2, items: [] } as never);

    const { result } = renderHook(() => useAnalysisState({ selectedIdStr: "2" }), {
      wrapper: createWrapper(),
    });

    let first: Promise<void> = Promise.resolve();
    // 첫 요청이 실시간 예수금 조회를 마치고 분석 API까지 나간 뒤에 두 번째 요청을 보낸다
    await act(async () => {
      first = result.current.triggerRebalancingAnalysis("1");
      await vi.waitFor(() => expect(analyzePortfolio).toHaveBeenCalledTimes(1));
    });
    await act(async () => {
      await result.current.triggerRebalancingAnalysis("2");
    });
    await act(async () => {
      resolveFirst({ portfolio_id: 1, items: [] });
      await first;
    });

    expect(result.current.analysis).toEqual({ portfolio_id: 2, items: [] });
    expect(result.current.analyzing).toBe(false);
  });

  it("자동 분석은 증권사를 호출하지 않고 동기화 기준 예수금으로 분석한다 (plans/72 2-5)", async () => {
    const { analyzePortfolio, fetchBrokerBalance } = await import("@/api/rebalancing");
    vi.mocked(analyzePortfolio).mockResolvedValue({ portfolio_id: 1, items: [] } as never);
    const accounts = [{ id: "a1", asset_type: "STOCK_KIS" }] as never[];

    const { result } = renderHook(
      () =>
        useAnalysisState({
          selectedIdStr: "1",
          autoAnalyzeId: "1",
          getDepositAccounts: () => accounts,
        }),
      { wrapper: createWrapper() },
    );

    await waitFor(() => expect(result.current.analysis).not.toBeNull());
    expect(fetchBrokerBalance).not.toHaveBeenCalled();
    expect(analyzePortfolio).toHaveBeenCalledWith("1", undefined, undefined);
    expect(result.current.cashIsLive).toBe(false);
  });

  it("live 옵션이면 조회한 계좌의 원화 예수금 변화분만 보낸다 — 실패 계좌는 동기화 값 유지 (plans/175 B)", async () => {
    const { analyzePortfolio, fetchBrokerBalance } = await import("@/api/rebalancing");
    vi.mocked(analyzePortfolio).mockResolvedValue({ portfolio_id: 1, items: [] } as never);
    vi.mocked(fetchBrokerBalance).mockReset();
    vi.mocked(fetchBrokerBalance)
      .mockResolvedValueOnce({ deposit_krw: 300_000, error: null } as never)
      .mockResolvedValueOnce({ deposit_krw: 0, error: "조회 실패" } as never)
      .mockRejectedValueOnce(new Error("timeout"));
    const accounts = [
      { id: "a1", asset_type: "STOCK_KIS", deposit_krw: 100_000 },
      { id: "a2", asset_type: "STOCK_KIWOOM", deposit_krw: 70_000 },
      { id: "t1", asset_type: "STOCK_TOSS", deposit_krw: 50_000 },
      { id: "m1", asset_type: "BANK", deposit_krw: 9_000_000 },
    ] as never[];

    const { result } = renderHook(
      () => useAnalysisState({ selectedIdStr: "1", getDepositAccounts: () => accounts }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      await result.current.triggerRebalancingAnalysis("1", { live: true });
    });
    expect(fetchBrokerBalance).toHaveBeenCalledTimes(3);
    expect(analyzePortfolio).toHaveBeenCalledWith("1", undefined, 200_000);
    expect(result.current.cashIsLive).toBe(true);
  });

  it("이 서버가 부르지 않는 계좌·합산 제외 계좌는 조회하지 않는다 (plans/174 B·175 B)", async () => {
    const { analyzePortfolio, fetchBrokerBalance } = await import("@/api/rebalancing");
    vi.mocked(analyzePortfolio).mockResolvedValue({ portfolio_id: 1, items: [] } as never);
    vi.mocked(fetchBrokerBalance).mockReset();
    vi.mocked(fetchBrokerBalance).mockResolvedValueOnce({
      deposit_krw: 80_000,
      error: null,
    } as never);
    const accounts = [
      { id: "a1", asset_type: "STOCK_KIS", deposit_krw: 100_000 },
      { id: "k1", asset_type: "STOCK_KIWOOM", deposit_krw: 200_000, sync_paused: true },
      { id: "x1", asset_type: "STOCK_KIS", deposit_krw: 10_000, include_in_total: false },
    ] as never[];

    const { result } = renderHook(
      () => useAnalysisState({ selectedIdStr: "1", getDepositAccounts: () => accounts }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      await result.current.triggerRebalancingAnalysis("1", { live: true });
    });
    expect(vi.mocked(fetchBrokerBalance).mock.calls).toEqual([["a1"]]);
    expect(analyzePortfolio).toHaveBeenCalledWith("1", undefined, -20_000);
  });

  it("다시 마운트되면 최근 자동 분석 결과를 재사용하고, 계좌 데이터가 무효화되면 다시 분석한다", async () => {
    const { analyzePortfolio } = await import("@/api/rebalancing");
    vi.mocked(analyzePortfolio).mockResolvedValue({ portfolio_id: 7, items: [] } as never);
    const qc = new QueryClient();
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const props = { selectedIdStr: "7", autoAnalyzeId: "7", portfolioItemsSignature: "[]" };

    const first = renderHook(() => useAnalysisState(props), { wrapper });
    await waitFor(() => expect(first.result.current.analysis).not.toBeNull());
    first.unmount();

    const second = renderHook(() => useAnalysisState(props), { wrapper });
    expect(second.result.current.analysis).toEqual({ portfolio_id: 7, items: [] });
    expect(analyzePortfolio).toHaveBeenCalledTimes(1);
    second.unmount();

    await act(async () => {
      qc.setQueryData(QUERY_KEYS.accounts, []); // 앱에선 계좌 쿼리가 항상 캐시에 있다
      await qc.invalidateQueries({ queryKey: QUERY_KEYS.accounts });
    });
    const third = renderHook(() => useAnalysisState(props), { wrapper });
    await waitFor(() => expect(analyzePortfolio).toHaveBeenCalledTimes(2));
    third.unmount();
  });

  it("계좌 목록 로딩 전에는 자동 분석을 미룬다", async () => {
    const { analyzePortfolio } = await import("@/api/rebalancing");
    vi.mocked(analyzePortfolio).mockResolvedValue({ portfolio_id: 1, items: [] } as never);
    const { rerender } = renderHook(
      ({ ready }) =>
        useAnalysisState({ selectedIdStr: "1", autoAnalyzeId: "1", accountsReady: ready }),
      { wrapper: createWrapper(), initialProps: { ready: false } },
    );
    expect(analyzePortfolio).not.toHaveBeenCalled();
    rerender({ ready: true });
    await waitFor(() => expect(analyzePortfolio).toHaveBeenCalledTimes(1));
  });

  it("triggerRebalancingAnalysis 실패 시 error가 설정된다", async () => {
    const { analyzePortfolio } = await import("@/api/rebalancing");
    vi.mocked(analyzePortfolio).mockRejectedValue(new Error("분석 실패"));

    const { result } = renderHook(() => useAnalysisState({ selectedIdStr: "1" }), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.triggerRebalancingAnalysis("1");
    });

    expect(result.current.error).toBe("분석 실패");
    expect(result.current.analyzing).toBe(false);
  });

  it("selectedIdStr 변경으로 다중 선택이 되면 mode가 null로 리셋된다", () => {
    const { result, rerender } = renderHook(
      ({ selectedIdStr }: { selectedIdStr: string }) => useAnalysisState({ selectedIdStr }),
      { wrapper: createWrapper(), initialProps: { selectedIdStr: "1" } },
    );

    act(() => {
      result.current.setMode("strategy");
    });
    expect(result.current.mode).toBe("strategy");

    rerender({ selectedIdStr: "1,2" });
    expect(result.current.mode).toBeNull();
  });
});

// ─── useAnalysisState — autoAnalyzeId & rebalancing ID reset (additional) ────

describe("useAnalysisState — additional coverage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("autoAnalyzeId와 selectedIdStr이 일치하면 자동 분석이 트리거된다", async () => {
    const { analyzePortfolio } = await import("@/api/rebalancing");
    vi.mocked(analyzePortfolio).mockResolvedValue({ portfolio_id: 5 } as never);

    const { result } = renderHook(
      () => useAnalysisState({ autoAnalyzeId: "5", selectedIdStr: "5" }),
      { wrapper: createWrapper() },
    );

    await waitFor(() => expect(result.current.analyzing).toBe(false));
    expect(analyzePortfolio).toHaveBeenCalledWith("5", undefined, undefined);
    expect(result.current.analysis).toBeDefined();
  });

  it("autoAnalyzeId가 없으면 자동 분석이 트리거되지 않는다", () => {
    const { result } = renderHook(() => useAnalysisState({ selectedIdStr: "5" }), {
      wrapper: createWrapper(),
    });
    expect(result.current.analyzing).toBe(false);
    expect(result.current.mode).toBeNull();
  });

  it("rebalancing 분석 후 selectedIdStr이 바뀌면 analysis가 리셋된다", async () => {
    const { analyzePortfolio } = await import("@/api/rebalancing");
    const mockAnalysis = { portfolio_id: 1, items: [] };
    vi.mocked(analyzePortfolio).mockResolvedValue(mockAnalysis as never);

    const { result, rerender } = renderHook(
      ({ selectedIdStr }: { selectedIdStr: string }) => useAnalysisState({ selectedIdStr }),
      { wrapper: createWrapper(), initialProps: { selectedIdStr: "1" } },
    );

    await act(async () => {
      await result.current.triggerRebalancingAnalysis("1");
    });
    expect(result.current.analysis).toEqual(mockAnalysis);

    rerender({ selectedIdStr: "2" });
    expect(result.current.analysis).toBeNull();
    expect(result.current.mode).toBeNull();
  });

  it("portfolioItemsSignature가 바뀌면 같은 포트폴리오를 자동 재분석한다", async () => {
    const { analyzePortfolio } = await import("@/api/rebalancing");
    vi.mocked(analyzePortfolio).mockResolvedValue({ portfolio_id: 5 } as never);

    const { result, rerender } = renderHook(
      ({ portfolioItemsSignature }: { portfolioItemsSignature: string }) =>
        useAnalysisState({ autoAnalyzeId: "5", selectedIdStr: "5", portfolioItemsSignature }),
      { wrapper: createWrapper(), initialProps: { portfolioItemsSignature: "sig-1" } },
    );

    await waitFor(() => expect(result.current.analyzing).toBe(false));
    expect(analyzePortfolio).toHaveBeenCalledTimes(1);

    // 시그니처가 바뀌지 않으면 재분석하지 않는다
    rerender({ portfolioItemsSignature: "sig-1" });
    await waitFor(() => expect(analyzePortfolio).toHaveBeenCalledTimes(1));

    // 비중이 저장되어 시그니처가 바뀌면 자동으로 재분석한다
    rerender({ portfolioItemsSignature: "sig-2" });
    await waitFor(() => expect(analyzePortfolio).toHaveBeenCalledTimes(2));
  });
});

// ─── useAssetManagementData ───────────────────────────────────────────────────

describe("useAssetManagementData", () => {
  beforeEach(() => vi.clearAllMocks());

  it("로딩 중 isLoading이 true다", () => {
    vi.mocked(api.get).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useAssetManagementData("은행계좌"), {
      wrapper: createWrapper(),
    });
    expect(result.current.isLoading).toBe(true);
  });

  it("accounts 데이터를 반환한다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: [{ id: "acc-1", name: "내 계좌" }] });
    const { result } = renderHook(() => useAssetManagementData("은행계좌"), {
      wrapper: createWrapper(),
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.accounts).toHaveLength(1);
    expect(result.current.accounts[0]!.id).toBe("acc-1");
  });

  it("usdRate를 ExchangeRateContext에서 제공받는다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: [] });
    const { result } = renderHook(() => useAssetManagementData("은행계좌"), {
      wrapper: createWrapper(),
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.usdRate).toBe(1350);
  });

  it("증권계좌 탭에서는 overview와 거래 합계(txTotals)도 조회한다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: [] });
    const { result } = renderHook(() => useAssetManagementData("증권계좌"), {
      wrapper: createWrapper(),
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.txTotals).toBeDefined();
  });
});

// ─── executionReducer — missing action types ──────────────────────────────────

const baseReducerState: ExecutionState = {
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

describe("executionReducer — missing actions", () => {
  it("SET_LIMIT_PRICE — 가격 오버라이드를 설정한다", () => {
    const result = executionReducer(baseReducerState, {
      type: "SET_LIMIT_PRICE",
      key: "buy_005930_acc1",
      price: 75000,
    });
    expect(result.limitPriceOverrides["buy_005930_acc1"]).toBe(75000);
  });

  it("SET_LIMIT_PRICE — 음수 가격은 0으로 클램프된다", () => {
    const result = executionReducer(baseReducerState, {
      type: "SET_LIMIT_PRICE",
      key: "sell_005930_acc1",
      price: -1000,
    });
    expect(result.limitPriceOverrides["sell_005930_acc1"]).toBe(0);
  });

  it("UNCONFIRM — confirmed를 false로 설정한다", () => {
    const state = { ...baseReducerState, confirmed: true };
    const result = executionReducer(state, { type: "UNCONFIRM" });
    expect(result.confirmed).toBe(false);
  });

  it("BULK_SET_QTY — 여러 항목의 수량을 한 번에 설정한다", () => {
    const result = executionReducer(baseReducerState, {
      type: "BULK_SET_QTY",
      entries: [
        { key: "buy_005930_acc1", qty: 5 },
        { key: "buy_000660_acc1", qty: 3 },
      ],
    });
    expect(result.qtyOverrides["buy_005930_acc1"]).toBe(5);
    expect(result.qtyOverrides["buy_000660_acc1"]).toBe(3);
  });

  it("BULK_SET_QTY — qty<=0이면 selected에서 제거한다", () => {
    const state = {
      ...baseReducerState,
      selected: new Set(["buy_005930_acc1"]),
      qtyOverrides: { buy_005930_acc1: 5 },
    };
    const result = executionReducer(state, {
      type: "BULK_SET_QTY",
      entries: [{ key: "buy_005930_acc1", qty: 0 }],
    });
    expect(result.selected.has("buy_005930_acc1")).toBe(false);
    expect(result.qtyOverrides["buy_005930_acc1"]).toBe(0);
  });

  it("unknown action — 상태를 그대로 반환한다 (default case)", () => {
    executionReducer(baseReducerState, { type: "CONFIRM_CLICK" });
    // CONFIRM_CLICK IS a valid action, just use a trick to test default:
    // Pass a genuinely unknown action type via type assertion
    const unknownResult = executionReducer(baseReducerState, { type: "UNKNOWN" } as never);
    expect(unknownResult).toBe(baseReducerState);
  });
});

// ─── useAccountMutations ──────────────────────────────────────────────────────

const mockCallbacks = {
  onBankModalClose: vi.fn(),
  onStockModalClose: vi.fn(),
  onEditBankClose: vi.fn(),
  onEditRealEstateClose: vi.fn(),
  onEditStockClose: vi.fn(),
};

describe("useAccountMutations", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.delete).mockResolvedValue({ data: undefined });
    vi.mocked(api.post).mockResolvedValue({ data: {} });
    vi.mocked(api.put).mockResolvedValue({ data: {} });
  });

  it("초기 상태를 반환한다", () => {
    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });
    expect(result.current.deletingId).toBeNull();
    expect(result.current.syncingStockIds.size).toBe(0);
  });

  it("deleteMutation 성공 시 toast를 호출한다", async () => {
    const { toast } = await import("@/utils/toast");

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.deleteMutation.mutateAsync("acc-1" as never);
    });

    expect(toast).toHaveBeenCalledWith("계좌가 삭제되었습니다", "success");
    // plans/128 C5 — 삭제는 자동 실행 알림·대기 매수도 바꾸므로 알림·플랜까지 다시 받는다
    expect(invalidateBrokerCredentialData).toHaveBeenCalled();
  });

  it("createMutation 성공 시 (MANUAL) toast와 onBankModalClose를 호출한다", async () => {
    const { toast } = await import("@/utils/toast");
    vi.mocked(api.post).mockResolvedValue({
      data: { id: "acc-1", data_source: "MANUAL", name: "test" },
    });

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.createMutation.mutateAsync({
        name: "test",
        asset_type: "BANK_ACCOUNT",
      } as never);
    });

    expect(toast).toHaveBeenCalledWith("계좌가 추가되었습니다", "success");
    expect(mockCallbacks.onBankModalClose).toHaveBeenCalled();
  });

  it("createMutation 성공 시 (KIS_API) syncAccount를 호출한다", async () => {
    const { toast } = await import("@/utils/toast");
    vi.mocked(api.post)
      .mockResolvedValueOnce({ data: { id: "acc-1", data_source: "KIS_API", name: "KIS" } })
      .mockResolvedValueOnce({ data: {} });

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.createMutation.mutateAsync({
        name: "KIS",
        asset_type: "STOCK_KIS",
      } as never);
    });

    expect(toast).toHaveBeenCalledWith("계좌가 추가되었습니다", "success");
  });

  it("createMutation KIS_API sync 실패 시 에러 toast를 호출한다", async () => {
    const { toast } = await import("@/utils/toast");
    vi.mocked(api.post)
      .mockResolvedValueOnce({ data: { id: "acc-1", data_source: "KIS_API", name: "KIS" } })
      .mockRejectedValueOnce(new Error("sync error"));

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.createMutation.mutateAsync({
        name: "KIS",
        asset_type: "STOCK_KIS",
      } as never);
    });

    expect(toast).toHaveBeenCalledWith(expect.stringContaining("동기화 실패"));
  });

  it("updateBankMutation 성공 시 onEditBankClose와 toast를 호출한다", async () => {
    const { toast } = await import("@/utils/toast");
    vi.mocked(api.put).mockResolvedValue({ data: { id: "acc-1", name: "updated" } });

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.updateBankMutation.mutateAsync({
        id: "acc-1",
        data: { name: "updated" },
      } as never);
    });

    expect(toast).toHaveBeenCalledWith("저장되었습니다", "success");
    expect(mockCallbacks.onEditBankClose).toHaveBeenCalled();
  });

  it("updateDepositMutation 성공 시 toast를 호출한다", async () => {
    const { toast } = await import("@/utils/toast");
    vi.mocked(api.put).mockResolvedValue({ data: {} });

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.updateDepositMutation.mutateAsync({
        id: "acc-1",
        deposit_krw: 500000,
      } as never);
    });

    expect(toast).toHaveBeenCalledWith("예수금이 업데이트되었습니다", "success");
  });

  it("updateNameMutation 성공 시 toast를 호출한다", async () => {
    const { toast } = await import("@/utils/toast");
    vi.mocked(api.put).mockResolvedValue({ data: {} });

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    await act(async () => {
      await result.current.updateNameMutation.mutateAsync({
        id: "acc-1",
        name: "새 이름",
      } as never);
    });

    expect(toast).toHaveBeenCalledWith("계좌명이 저장되었습니다", "success");
  });

  it("handleSyncKisAccount 성공 시 toast를 호출한다", async () => {
    const { toast } = await import("@/utils/toast");
    vi.mocked(api.post).mockResolvedValue({ data: {} });

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    const accounts = [{ id: "acc-1", asset_type: "STOCK_KIS", is_active: true }] as never[];

    await act(async () => {
      await result.current.handleSyncKisAccount("acc-1", accounts);
    });

    expect(toast).toHaveBeenCalledWith("동기화 완료", "success");
  });

  it("handleSyncKisAccount 실패 시 broker별 에러 toast를 호출한다 (KIS)", async () => {
    const { toast } = await import("@/utils/toast");
    vi.mocked(api.post).mockRejectedValue(new Error("sync error"));

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    const accounts = [{ id: "acc-1", asset_type: "STOCK_KIS", is_active: true }] as never[];

    await act(async () => {
      await result.current.handleSyncKisAccount("acc-1", accounts);
    });

    expect(toast).toHaveBeenCalledWith(expect.stringContaining("KIS"));
  });

  it("handleSyncKisAccount 실패 시 broker별 에러 toast를 호출한다 (키움)", async () => {
    const { toast } = await import("@/utils/toast");
    vi.mocked(api.post).mockRejectedValue(new Error("sync error"));

    const { result } = renderHook(() => useAccountMutations(mockCallbacks), {
      wrapper: createWrapper(),
    });

    const accounts = [{ id: "acc-1", asset_type: "STOCK_KIWOOM", is_active: true }] as never[];

    await act(async () => {
      await result.current.handleSyncKisAccount("acc-1", accounts);
    });

    expect(toast).toHaveBeenCalledWith(expect.stringContaining("키움"));
  });
});
