import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import React from "react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

// ── mocks ──
vi.mock("@/api/client", () => {
  const mockApi = {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
    patch: vi.fn(),
  };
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

vi.mock("@/api/assets", () => ({
  syncAllAccounts: vi.fn().mockResolvedValue({ total: 2, status: "started" }),
  syncAccount: vi.fn().mockResolvedValue({ detail: "동기화 완료" }),
  fetchAccounts: vi.fn().mockResolvedValue([]),
  INVESTMENT_HORIZON_LABELS: { SHORT_TERM: "단기", MID_TERM: "중기", LONG_TERM: "장기" },
}));

vi.mock("@/hooks/useRegisterRefresh", () => ({
  useRegisterRefresh: vi.fn(),
}));

vi.mock("@/utils/queryInvalidation", () => ({
  invalidateSyncData: vi.fn().mockResolvedValue(undefined),
  invalidateAccountListData: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("@/utils/toast", () => ({
  toast: vi.fn(),
}));

// Lazy loaded subcomponents
vi.mock("../components/portfolio/TreemapChart", () => ({
  default: () => <div data-testid="treemap-chart">TreemapChart</div>,
}));
vi.mock("../components/portfolio/AllocationCard", () => ({
  default: () => <div data-testid="allocation-card">AllocationCard</div>,
}));

vi.mock("@/components/assets/StockHoldingsTable", () => ({
  default: () => <div data-testid="stock-holdings-table">StockHoldingsTable</div>,
}));
vi.mock("@/components/portfolio/DividendTab", () => ({
  default: () => <div data-testid="dividend-tab">DividendTab</div>,
}));
vi.mock("@/components/ErrorBoundary", () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/components/common/SkeletonCard", () => ({
  default: () => <div data-testid="skeleton-card" />,
}));
vi.mock("@/components/common/SkeletonStatBox", () => ({
  default: () => <div data-testid="skeleton-stat-box" />,
}));

import PortfolioPage from "@/pages/PortfolioPage";
import { api } from "@/api/client";
import { toast } from "@/utils/toast";
import { fetchAccounts, syncAccount, syncAllAccounts } from "@/api/assets";
import { invalidateAccountListData, invalidateSyncData } from "@/utils/queryInvalidation";
import { useSyncStore } from "@/stores/syncStore";

const mockPortfolioData = {
  total_stock_krw: 50_000_000,
  total_invested_krw: 40_000_000,
  unrealized_pnl_krw: 10_000_000,
  stock_return_pct: 25,
  accounts: [
    { id: "acc-1", asset_type: "STOCK_KIS", name: "KIS 계좌" },
    { id: "acc-2", asset_type: "STOCK_KIWOOM", name: "키움 계좌" },
  ],
  all_positions: [
    {
      ticker: "005930",
      name: "삼성전자",
      market: "KOSPI",
      value_krw: 3_000_000,
      qty: 1,
      avg_price: 70000,
      current_price: 80000,
    },
    {
      ticker: "AAPL",
      name: "Apple",
      market: "NASDAQ",
      value_krw: 2_000_000,
      qty: 1,
      avg_price: 150000,
      current_price: 160000,
    },
  ],
  stock_allocation: [
    { ticker: "005930", name: "삼성전자", value_krw: 3_000_000, pct: 60 },
    { ticker: "AAPL", name: "Apple", value_krw: 2_000_000, pct: 40 },
  ],
};

function renderPortfolio(search = "") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/portfolio${search}`]}>
        <Routes>
          <Route path="/portfolio" element={<PortfolioPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("PortfolioPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useSyncStore.getState().reset();
  });

  it("로딩 중에도 머리말·하위 탭은 먼저 그리고 값 자리만 스켈레톤 (plans/213 C3)", async () => {
    // Make api.get hang forever (pending)
    vi.mocked(api.get).mockReturnValue(new Promise(() => {}));
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByRole("status", { name: "로딩 중" })).toBeInTheDocument();
    });
    expect(screen.getByText("주식 총평가액")).toBeInTheDocument();
    expect(screen.queryByTestId("stock-holdings-table")).not.toBeInTheDocument();
  });

  it("에러 시 오류 메시지와 재시도 버튼을 표시한다", async () => {
    vi.mocked(api.get).mockRejectedValue(new Error("network error"));
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByText("데이터를 불러오지 못했습니다")).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });

  it("정상 데이터일 때 포트폴리오 기본 요약 정보를 표시한다 (종목 현황 탭)", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      if (url === "/dividends/summary") return Promise.resolve({ data: {} });
      if (url === "/dividends/by-ticker") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    // 머리말은 로딩 중에도 보이므로 표가 그려질 때까지 기다린다
    await waitFor(() => {
      expect(screen.getByTestId("stock-holdings-table")).toBeInTheDocument();
    });
    expect(screen.getByText("주식 총평가액")).toBeInTheDocument();
  });

  it("unrealized_pnl_krw가 양수일 때 + 기호를 표시한다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByText(/평가손익/)).toBeInTheDocument();
    });
    // Positive pnl shows + sign
    expect(screen.getByText("+1,000만원")).toBeInTheDocument();
    expect(screen.getByText("+25.00%")).toBeInTheDocument();
  });

  it("요약 카드에 평가손익 문장과 전체 자산 중 비중·별도 자산을 보여준다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview")
        return Promise.resolve({
          data: {
            ...mockPortfolioData,
            total_assets_krw: 100_000_000,
            total_non_stock_krw: 50_000_000,
          },
        });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByText(/전체 자산 중 50\.0%/)).toBeInTheDocument();
    });
    expect(screen.getByText(/현금·부동산 등 5,000만원 별도/)).toBeInTheDocument();
    expect(screen.queryByText("투자원금")).not.toBeInTheDocument();
  });

  it("평가손익 아래에 환차손익과 평균 환전 환율을 보여준다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      if (url.startsWith("/invest/fx-gain"))
        return Promise.resolve({ data: { total_gain_krw: -2_130_000, avg_rate: 1354.43 } });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    expect(await screen.findByText(/환차손익/)).toBeInTheDocument();
    expect(screen.getByText(/1,354\.4/)).toBeInTheDocument();
  });

  it("환차손익을 계산할 수 없으면 줄을 숨긴다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      if (url.startsWith("/invest/fx-gain"))
        return Promise.resolve({ data: { total_gain_krw: null, avg_rate: 1354.43 } });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    expect(await screen.findByTestId("stock-holdings-table")).toBeInTheDocument();
    expect(screen.queryByText(/환차손익/)).not.toBeInTheDocument();
  });

  it("합산 제외 계좌가 있으면 전체 보기 요약에 빠졌다고 알린다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview")
        return Promise.resolve({
          data: {
            ...mockPortfolioData,
            total_assets_krw: 100_000_000,
            total_non_stock_krw: 50_000_000,
            accounts: [
              { id: "acc-1", asset_type: "STOCK_KIS", name: "KIS 계좌", include_in_total: true },
              {
                id: "acc-2",
                asset_type: "STOCK_KIWOOM",
                name: "키움 계좌",
                include_in_total: false,
              },
            ],
          },
        });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    expect(await screen.findByText(/합산 제외 계좌 1개는 빠짐/)).toBeInTheDocument();
  });

  it("unrealized_pnl_krw가 음수일 때 - 기호를 표시한다", async () => {
    const negativeData = {
      ...mockPortfolioData,
      unrealized_pnl_krw: -500_000,
      stock_return_pct: -1.25,
    };
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: negativeData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByText(/평가손익/)).toBeInTheDocument();
    });
    expect(screen.getByText("-1.25%")).toBeInTheDocument();
  });

  it("'배당' 탭을 선택하면 DividendTab이 렌더링된다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      if (url === "/dividends/summary") return Promise.resolve({ data: {} });
      if (url === "/dividends/by-ticker") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio("?portfolioTab=배당");
    await waitFor(() => {
      expect(screen.getByTestId("dividend-tab")).toBeInTheDocument();
    });
  });

  it("유효하지 않은 탭 파라미터는 '종목 현황' 기본 탭으로 폴백된다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio("?portfolioTab=invalid-tab");
    await waitFor(() => {
      expect(screen.getByTestId("stock-holdings-table")).toBeInTheDocument();
    });
  });

  it("종목 현황 탭에 비중 분석 카드를 렌더링한다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByTestId("allocation-card")).toBeInTheDocument();
    });
  });

  it("포지션이 없어도 여전히 렌더링된다", async () => {
    const emptyPositions = { ...mockPortfolioData, all_positions: [] };
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: emptyPositions });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByText("주식 총평가액")).toBeInTheDocument();
    });
  });

  it("계좌 수를 표시한다", async () => {
    vi.mocked(fetchAccounts).mockResolvedValueOnce([
      { id: "acc-1", asset_type: "STOCK_KIS", name: "KIS 계좌" },
      { id: "acc-2", asset_type: "STOCK_KIWOOM", name: "키움 계좌" },
    ] as never);
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByText("전체 계좌 (2개)")).toBeInTheDocument();
    });
  });

  it("계좌에 투자기간 태그가 있으면 투자기간별 자산현황이 표시된다", async () => {
    const horizonData = {
      ...mockPortfolioData,
      accounts: [
        {
          id: "acc-1",
          asset_type: "STOCK_KIS",
          name: "KIS 계좌",
          amount_krw: 30_000_000,
          invested_krw: 25_000_000,
          unrealized_pnl: 3_000_000,
          investment_horizon: "LONG_TERM",
        },
        {
          id: "acc-2",
          asset_type: "STOCK_KIWOOM",
          name: "키움 계좌",
          amount_krw: 20_000_000,
          invested_krw: 18_000_000,
          unrealized_pnl: 0,
          investment_horizon: "SHORT_TERM",
        },
      ],
    };
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: horizonData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByText("투자기간별 자산현황")).toBeInTheDocument();
    });
  });

  it("투자기간별 금액은 예수금을 빼고 종목 평가액만, 증권 계좌만 합산한다", async () => {
    const horizonData = {
      ...mockPortfolioData,
      accounts: [
        {
          id: "acc-1",
          asset_type: "STOCK_KIS",
          name: "KIS 계좌",
          // 예수금 500만원 포함 — 평가액은 2,500만원
          amount_krw: 30_000_000,
          invested_krw: 22_000_000,
          unrealized_pnl: 3_000_000,
          investment_horizon: "LONG_TERM",
        },
        {
          id: "bank-1",
          asset_type: "BANK_ACCOUNT",
          name: "은행 계좌",
          amount_krw: 40_000_000,
          invested_krw: 0,
          unrealized_pnl: 0,
          investment_horizon: "SHORT_TERM",
        },
      ],
    };
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: horizonData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByLabelText(/^장기 2,500만원, 1개 계좌, 100%$/)).toBeInTheDocument();
    });
    expect(screen.queryByLabelText(/^단기 /)).not.toBeInTheDocument();
  });

  it("투자기간 태그가 은행 계좌에만 있으면 투자기간별 자산현황을 표시하지 않는다", async () => {
    const horizonData = {
      ...mockPortfolioData,
      accounts: [
        {
          id: "bank-1",
          asset_type: "BANK_ACCOUNT",
          name: "은행 계좌",
          amount_krw: 40_000_000,
          invested_krw: 0,
          unrealized_pnl: 0,
          investment_horizon: "SHORT_TERM",
        },
      ],
    };
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: horizonData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByText("주식 총평가액")).toBeInTheDocument();
    });
    expect(screen.queryByText("투자기간별 자산현황")).not.toBeInTheDocument();
  });

  it("특정 계좌를 선택하면 투자기간 태그가 있어도 투자기간별 자산현황을 표시하지 않는다", async () => {
    const horizonData = {
      ...mockPortfolioData,
      accounts: [
        {
          id: "acc-1",
          asset_type: "STOCK_KIS",
          name: "KIS 계좌",
          amount_krw: 30_000_000,
          investment_horizon: "LONG_TERM",
        },
      ],
    };
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: horizonData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio("?account=acc-1");
    await waitFor(() => {
      expect(screen.getByText("주식 총평가액")).toBeInTheDocument();
    });
    expect(screen.queryByText("투자기간별 자산현황")).not.toBeInTheDocument();
  });

  it("계좌에 투자기간 태그가 없으면 투자기간별 자산현황을 표시하지 않는다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByText("주식 총평가액")).toBeInTheDocument();
    });
    expect(screen.queryByText("투자기간별 자산현황")).not.toBeInTheDocument();
  });

  it("전체 갱신 버튼을 클릭하면 백그라운드 동기화를 시작하고 진행 상태를 표시한다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    vi.mocked(syncAllAccounts).mockResolvedValue({ total: 2, status: "started" });
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /전체 갱신/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /전체 갱신/ }));
    await waitFor(() => {
      expect(syncAllAccounts).toHaveBeenCalledTimes(1);
    });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /0\/2 갱신 중/ })).toBeInTheDocument();
    });
  });

  it("계좌를 선택하고 갱신하면 해당 계좌만 동기화한다", async () => {
    vi.mocked(fetchAccounts).mockResolvedValueOnce([
      { id: "acc-1", asset_type: "STOCK_KIS", name: "KIS 계좌", data_source: "KIS_API" },
      { id: "acc-2", asset_type: "STOCK_KIWOOM", name: "키움 계좌", data_source: "KIWOOM_API" },
    ] as never);
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio("?account=acc-1");
    const syncBtn = await screen.findByRole("button", { name: /선택 계좌 갱신/ });
    fireEvent.click(syncBtn);
    await waitFor(() => {
      expect(syncAccount).toHaveBeenCalledWith("acc-1");
    });
    expect(syncAccount).toHaveBeenCalledTimes(1);
    expect(syncAllAccounts).not.toHaveBeenCalled();
    expect(invalidateSyncData).toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith("동기화 완료", "success");
  });

  it("계좌를 고르면 그 계좌 추이 카드가 접힌 채 나오고, 전체 보기에선 두지 않는다", async () => {
    vi.mocked(fetchAccounts).mockResolvedValue([
      { id: "acc-1", asset_type: "STOCK_KIS", name: "KIS 계좌", data_source: "KIS_API" },
    ] as never);
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    const { unmount } = renderPortfolio("?account=acc-1");
    expect(await screen.findByText("KIS 계좌 추이")).toBeInTheDocument();
    // 접힌 동안은 배분 이력을 조회하지 않는다
    expect(
      vi.mocked(api.get).mock.calls.some(([u]) => String(u).includes("allocation-history")),
    ).toBe(false);
    unmount();

    renderPortfolio();
    await screen.findByText("주식 총평가액");
    expect(screen.queryByText(/추이$/)).not.toBeInTheDocument();
    vi.mocked(fetchAccounts).mockResolvedValue([]);
  });

  it("수동(비연동) 계좌를 선택하면 갱신 버튼은 비활성 표시되고, 누르면 사유를 토스트로 알린다", async () => {
    vi.mocked(fetchAccounts).mockResolvedValueOnce([
      { id: "acc-3", asset_type: "STOCK_OTHER", name: "타증권사 계좌", data_source: "MANUAL" },
    ] as never);
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPortfolio("?account=acc-3");
    const syncBtn = await screen.findByRole("button", { name: /선택 계좌 갱신/ });
    expect(syncBtn).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(syncBtn);
    expect(syncAccount).not.toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith(expect.stringContaining("수동 계좌"), "info");
  });

  it("동기화 시작 요청이 실패하면 에러 토스트를 표시한다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    vi.mocked(syncAllAccounts).mockRejectedValue(new Error("sync failed"));
    renderPortfolio();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /전체 갱신/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /전체 갱신/ }));
    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith(expect.any(String), "error");
    });
  });

  it("실패 계좌가 있으면 배너에 계좌명·사유를 표시하고 다시 시도로 제거할 수 있다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    vi.mocked(syncAccount).mockResolvedValue({ detail: "동기화 완료" } as never);
    useSyncStore.setState({
      failedAccounts: [
        { account_id: "acc-1", account_name: "KIS 계좌", error: "인증에 실패했습니다" },
      ],
    });
    renderPortfolio();

    await waitFor(() => {
      expect(screen.getByText("1개 계좌 동기화 실패")).toBeInTheDocument();
    });
    expect(screen.getByText("KIS 계좌")).toBeInTheDocument();
    expect(screen.getByText("인증에 실패했습니다")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    await waitFor(() => {
      expect(syncAccount).toHaveBeenCalledWith("acc-1");
    });
    await waitFor(() => {
      expect(screen.queryByText("1개 계좌 동기화 실패")).not.toBeInTheDocument();
    });
    expect(useSyncStore.getState().failedAccounts).toEqual([]);
  });

  describe("서버에 기록된 동기화 실패", () => {
    const failedKiwoom = {
      id: "acc-2",
      asset_type: "STOCK_KIWOOM",
      name: "해외 키움",
      data_source: "KIWOOM_API",
      last_sync_error: "IP가 등록되지 않았습니다",
    };

    beforeEach(() => {
      useSyncStore.getState().reset();
      vi.mocked(fetchAccounts).mockResolvedValue([failedKiwoom] as never);
      vi.mocked(api.get).mockImplementation((url: string) => {
        if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
        if (url === "/dividends/positions") return Promise.resolve({ data: [] });
        return Promise.resolve({ data: {} });
      });
    });

    afterEach(() => {
      useSyncStore.getState().reset();
      vi.mocked(fetchAccounts).mockResolvedValue([]);
    });

    it("전체 갱신을 누르지 않았어도 배너에 보이고 닫을 수 있다", async () => {
      renderPortfolio();
      expect(await screen.findByText("1개 계좌 동기화 실패")).toBeInTheDocument();
      expect(screen.getByText("IP가 등록되지 않았습니다")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "닫기" }));
      expect(screen.queryByText("1개 계좌 동기화 실패")).not.toBeInTheDocument();
    });

    it("이 서버가 동기화하지 않는 키움 계좌는 실패 대신 안내를 보인다", async () => {
      vi.mocked(fetchAccounts).mockResolvedValue([
        { ...failedKiwoom, sync_paused: true, last_synced_at: null },
      ] as never);
      renderPortfolio("?account=acc-2");
      expect(await screen.findByText(/로컬 PC에서만 동기화해요/)).toBeInTheDocument();
      expect(screen.getByText(/동기화 기록 없음/)).toBeInTheDocument();
      expect(screen.queryByText("1개 계좌 동기화 실패")).not.toBeInTheDocument();
      vi.mocked(syncAccount).mockClear();
      fireEvent.click(screen.getByRole("button", { name: /선택 계좌 갱신/ }));
      expect(syncAccount).not.toHaveBeenCalled();
      expect(toast).toHaveBeenCalledWith(expect.stringContaining("로컬 PC"), "info");
    });

    it("다시 시도에 성공해 계좌 목록을 다시 받으면 사라진다", async () => {
      vi.mocked(syncAccount).mockResolvedValueOnce({ detail: "동기화 완료" } as never);
      vi.mocked(invalidateSyncData).mockImplementationOnce(async (qc) => {
        vi.mocked(fetchAccounts).mockResolvedValue([
          { ...failedKiwoom, last_sync_error: null },
        ] as never);
        await qc.invalidateQueries();
      });
      renderPortfolio();
      fireEvent.click(await screen.findByRole("button", { name: "다시 시도" }));
      await waitFor(() => {
        expect(screen.queryByText("1개 계좌 동기화 실패")).not.toBeInTheDocument();
      });
    });

    it("다시 시도가 실패하면 계좌 목록을 다시 받아 최신 사유를 반영한다", async () => {
      vi.mocked(syncAccount).mockRejectedValueOnce(new Error("fail"));
      renderPortfolio();
      fireEvent.click(await screen.findByRole("button", { name: "다시 시도" }));
      await waitFor(() => expect(invalidateAccountListData).toHaveBeenCalled());
      expect(screen.getByText("1개 계좌 동기화 실패")).toBeInTheDocument();
    });
  });

  it("실패 배너의 닫기 버튼을 누르면 배너가 사라진다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/portfolio/overview") return Promise.resolve({ data: mockPortfolioData });
      if (url === "/dividends/positions") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    useSyncStore.setState({
      failedAccounts: [
        { account_id: "acc-1", account_name: "KIS 계좌", error: "인증에 실패했습니다" },
      ],
    });
    renderPortfolio();

    await waitFor(() => {
      expect(screen.getByText("1개 계좌 동기화 실패")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "닫기" }));
    expect(screen.queryByText("1개 계좌 동기화 실패")).not.toBeInTheDocument();
    expect(useSyncStore.getState().failedAccounts).toEqual([]);
  });
});
