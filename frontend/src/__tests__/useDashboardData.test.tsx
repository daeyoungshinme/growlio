import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { createDashboardRefetchInterval, useDashboardData } from "@/hooks/useDashboardData";
import { REFETCH_INTERVAL } from "@/constants/queryConfig";
import { ExchangeRateProvider } from "@/context/ExchangeRateContext";
import type { DashboardData } from "../api/dashboard";
import type { PortfolioOverview } from "@/types";
import type { DCAAnalysisData } from "../api/invest";

vi.mock("../api/dashboard", () => ({
  fetchDashboard: vi.fn(),
}));

vi.mock("../api/portfolios", () => ({
  fetchPortfolioOverview: vi.fn(),
  fetchPortfolioOverviewLite: vi.fn(),
}));

vi.mock("../api/invest", () => ({
  fetchDCAAnalysis: vi.fn(),
}));

vi.mock("../api/assets", () => ({
  fetchAccounts: vi.fn(),
  fetchExchangeRate: vi.fn(),
}));

const mockDashboardData = {
  total_asset_krw: 100000000,
  total_invested_krw: 80000000,
  total_pnl_krw: 20000000,
  annual_deposit_goal: 24000000,
  ytd_deposit_amount: 12000000,
  estimated_annual_dividends: 2000000,
};

const mockOverview = {
  total_invested_krw: 80000000,
  total_value_krw: 100000000,
  total_pnl_krw: 20000000,
  stock_allocation: [],
};

function createWrapper() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={qc}>
      <ExchangeRateProvider>{children}</ExchangeRateProvider>
    </QueryClientProvider>
  );
}

describe("useDashboardData", () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    const { fetchDashboard } = await import("../api/dashboard");
    const { fetchPortfolioOverview, fetchPortfolioOverviewLite } =
      await import("../api/portfolios");
    const { fetchDCAAnalysis } = await import("../api/invest");
    const { fetchAccounts, fetchExchangeRate } = await import("../api/assets");
    vi.mocked(fetchDashboard).mockResolvedValue(mockDashboardData as unknown as DashboardData);
    vi.mocked(fetchPortfolioOverview).mockResolvedValue(
      mockOverview as unknown as PortfolioOverview,
    );
    vi.mocked(fetchPortfolioOverviewLite).mockResolvedValue(
      mockOverview as unknown as PortfolioOverview,
    );
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(null as unknown as DCAAnalysisData);
    vi.mocked(fetchAccounts).mockResolvedValue([]);
    vi.mocked(fetchExchangeRate).mockResolvedValue({ usd_krw: 1350 });
  });

  it("초기 로딩 상태에서 isLoading이 true다", () => {
    const { result } = renderHook(() => useDashboardData(), {
      wrapper: createWrapper(),
    });
    expect(result.current.isLoading).toBe(true);
  });

  it("데이터 로드 완료 후 dashboard 데이터를 반환한다", async () => {
    const { result } = renderHook(() => useDashboardData(), {
      wrapper: createWrapper(),
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.data).toEqual(mockDashboardData);
  });

  it("데이터 로드 완료 후 exchangeRate를 반환한다", async () => {
    const { result } = renderHook(() => useDashboardData(), {
      wrapper: createWrapper(),
    });
    await waitFor(() => expect(result.current.exchangeRate).toBe(1350));
  });

  it("API 오류 시 error 상태가 설정된다", async () => {
    const { fetchDashboard } = await import("../api/dashboard");
    vi.mocked(fetchDashboard).mockRejectedValueOnce(new Error("API 오류"));

    const { result } = renderHook(() => useDashboardData(), {
      wrapper: createWrapper(),
    });
    await waitFor(() => expect(result.current.error).toBeTruthy());
    expect(result.current.data).toBeUndefined();
  });

  it("accounts가 기본적으로 빈 배열이다", async () => {
    const { result } = renderHook(() => useDashboardData(), {
      wrapper: createWrapper(),
    });
    await waitFor(() => expect(result.current.accountsLoading).toBe(false));
    expect(result.current.accounts).toEqual([]);
  });
});

describe("createDashboardRefetchInterval (plans/213 A2, 215 A2)", () => {
  const pending = { state: { data: { dividend_pending: true }, dataUpdateCount: 100 } };
  const ready = { state: { data: {}, dataUpdateCount: 101 } };

  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("누적 갱신 횟수가 많아도 새 대기는 짧게 다시 받는다", () => {
    expect(createDashboardRefetchInterval()(pending)).toBe(REFETCH_INTERVAL.DIVIDEND_PENDING);
  });

  it("대기가 아니면 평소 주기다", () => {
    expect(createDashboardRefetchInterval()(ready)).toBe(REFETCH_INTERVAL.DASHBOARD);
  });

  it("대기가 5분을 넘으면 평소 주기로 돌아가고, 풀렸다 다시 시작하면 새로 잰다", () => {
    const interval = createDashboardRefetchInterval();
    interval(pending);
    vi.advanceTimersByTime(5 * 60_000 - 1);
    expect(interval(pending)).toBe(REFETCH_INTERVAL.DIVIDEND_PENDING);
    vi.advanceTimersByTime(1);
    expect(interval(pending)).toBe(REFETCH_INTERVAL.DASHBOARD);
    interval(ready);
    expect(interval(pending)).toBe(REFETCH_INTERVAL.DIVIDEND_PENDING);
  });
});
