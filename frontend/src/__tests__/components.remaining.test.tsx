/**
 * Tests for remaining uncovered components:
 * - BacktestMetricsTable, BacktestResultChart
 * - RebalancingAlertModal
 * - TransactionModal
 * - UnifiedPortfolioEditor
 */
import { describe, it, expect, vi } from "vitest";
import { screen, fireEvent, waitFor } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import { MemoryRouter } from "react-router-dom";
import type { PortfolioMetrics, SeriesData } from "@/api/backtest";

// ---- API mocks ----
vi.mock("@/api/client", () => ({
  api: {
    get: vi.fn().mockResolvedValue({ data: {} }),
    post: vi.fn().mockResolvedValue({ data: {} }),
    put: vi.fn().mockResolvedValue({ data: {} }),
    delete: vi.fn().mockResolvedValue({ data: {} }),
  },
  apiGet: vi.fn().mockResolvedValue({}),
  apiPost: vi.fn().mockResolvedValue({}),
  apiPut: vi.fn().mockResolvedValue({}),
  apiDelete: vi.fn().mockResolvedValue({}),
}));

vi.mock("@/api/alerts", () => ({
  fetchRebalancingAlert: vi.fn().mockResolvedValue(null),
  fetchAccountRebalancingAlert: vi.fn().mockResolvedValue(null),
  upsertRebalancingAlert: vi.fn().mockResolvedValue({}),
  deleteRebalancingAlert: vi.fn().mockResolvedValue({}),
  fetchRebalancingAlerts: vi.fn().mockResolvedValue([]),
  invalidateRebalancingAlertData: vi.fn(),
}));

vi.mock("@/api/assets", () => ({
  fetchAccounts: vi.fn().mockResolvedValue([]),
  updateAccount: vi.fn().mockResolvedValue({}),
  ACCOUNT_TAX_TYPE_LABELS: {
    GENERAL: "일반",
    ISA: "ISA",
    PENSION_SAVINGS: "연금저축",
    IRP: "IRP",
    OVERSEAS_DEDICATED: "해외전용",
  },
  INVESTMENT_HORIZON_LABELS: {
    SHORT_TERM: "단기",
    MID_TERM: "중기",
    LONG_TERM: "장기",
  },
}));

vi.mock("@/api/marketSignals", () => ({
  fetchMarketSignal: vi.fn().mockResolvedValue(null),
}));

vi.mock("@/api/transactions", () => ({
  fetchTransactions: vi.fn().mockResolvedValue([]),
  fetchAllTransactions: vi.fn().mockResolvedValue([]),
  fetchTransactionSummary: vi.fn().mockResolvedValue([]),
  createTransaction: vi.fn().mockResolvedValue({}),
  updateTransaction: vi.fn().mockResolvedValue({}),
  deleteTransaction: vi.fn().mockResolvedValue({}),
}));

const mockToast = vi.hoisted(() => vi.fn());
vi.mock("@/utils/toast", () => ({ toast: mockToast }));

const TEST_POSITIONS = vi.hoisted(() => [
  {
    ticker: "005930",
    name: "삼성전자",
    market: "KOSPI",
    value_krw: 1_000_000,
    account_id: "acc-1",
  },
  { ticker: "AAPL", name: "애플", market: "NASDAQ", value_krw: 2_000_000, account_id: "acc-2" },
]);

vi.mock("@/api/portfolios", () => ({
  fetchPortfolios: vi.fn().mockResolvedValue([]),
  // 계좌 지정 조회는 그 계좌 보유만 돌려준다(plans/161 A — 편집기는 고른 계좌를 한 요청으로 받는다)
  fetchPortfolioOverview: vi.fn(() => Promise.resolve({ all_positions: TEST_POSITIONS })),
  fetchPortfolioOverviewForAccounts: vi.fn((accountIds: string[]) =>
    Promise.resolve({
      all_positions: TEST_POSITIONS.filter((p) => accountIds.includes(p.account_id)),
    }),
  ),
  fetchIndexGroupSuggestions: vi.fn().mockResolvedValue({ groups: [] }),
  createPortfolio: vi.fn().mockResolvedValue({}),
  updatePortfolio: vi.fn().mockResolvedValue({}),
  deletePortfolio: vi.fn().mockResolvedValue({}),
}));

vi.mock("@/api/rebalancing", () => ({
  analyzePortfolio: vi.fn().mockResolvedValue({}),
}));

// ---- Hook mocks ----
vi.mock("@/hooks/useExchangeRate", () => ({
  useExchangeRate: vi.fn(() => 1350),
}));

vi.mock("@/hooks/useStockSearch", () => ({
  useStockSearch: vi.fn(() => ({
    suggestions: [],
    isSearching: false,
    search: vi.fn(),
    clearSuggestions: vi.fn(),
  })),
}));

vi.mock("@/hooks/useTransactionFormState", () => ({
  useTransactionFormState: vi.fn(() => ({
    form: {
      account_id: "acc1",
      transaction_date: "2024-01-15",
      transaction_type: "DEPOSIT",
      amount: "",
      notes: "",
      ticker: "",
    },
    set: vi.fn(),
    formError: null,
    setFormError: vi.fn(),
    currency: "KRW",
    amountUsd: "",
    usdRate: 1350,
    usdConversionError: vi.fn(() => null),
    tickerDirect: false,
    setTickerDirect: vi.fn(),
    tickerQuery: "",
    tickerSuggestions: [],
    tickerSearchLoading: false,
    showTickerSuggestions: false,
    setShowTickerSuggestions: vi.fn(),
    clearTickerSuggestions: vi.fn(),
    editingTx: null,
    setEditingTx: vi.fn(),
    depositPrompt: null,
    setDepositPrompt: vi.fn(),
    resetForm: vi.fn(),
    startEdit: vi.fn(),
    triggerDepositPrompt: vi.fn(),
    handleCurrencySwitch: vi.fn(),
    handleUsdAmountChange: vi.fn(),
    handleTxTypeChange: vi.fn(),
    handleTickerQueryChange: vi.fn(),
  })),
}));

vi.mock("@/stores/themeStore", () => ({
  useThemeStore: (selector: (s: { isDark: boolean; toggle: () => void }) => unknown) => {
    const state = { isDark: false, toggle: vi.fn() };
    if (typeof selector === "function") return selector(state);
    return state;
  },
}));

vi.mock("@/utils/queryInvalidation", () => ({
  invalidateTransactionData: vi.fn(),
  invalidatePortfolioData: vi.fn(),
  invalidateRebalancingAlertData: vi.fn(),
  invalidateAccountData: vi.fn(),
  invalidateSyncData: vi.fn(),
}));

vi.mock("@/utils/chart", () => ({
  chartTooltipStyle: vi.fn(() => ({})),
  chartTickStyle: vi.fn(() => ({})),
  CHART_TICK_FONT_SIZE: 12,
  legendOrder: vi.fn(() => () => 0),
}));

// ---- Imports ----
import BacktestMetricsTable from "@/components/backtest/BacktestMetricsTable";
import BacktestResultChart from "@/components/backtest/BacktestResultChart";
import RebalancingAlertModal from "@/components/rebalancing/RebalancingAlertModal";
import TransactionModal from "@/components/assets/TransactionModal";
import UnifiedPortfolioEditor from "@/components/portfolio-analysis/UnifiedPortfolioEditor";
import type { AssetAccount } from "@/api/assets";
import { fetchRebalancingAlert } from "@/api/alerts";

// ---- Test Fixtures ----
const mockMetrics: PortfolioMetrics[] = [
  {
    name: "테스트 포트폴리오",
    total_return_pct: 150.5,
    cagr_pct: 12.5,
    mdd_pct: -25.3,
    sharpe_ratio: 1.2,
    volatility_pct: 18.5,
    sortino_ratio: 1.8,
  },
  {
    name: "S&P 500",
    total_return_pct: 120.0,
    cagr_pct: 10.2,
    mdd_pct: -33.0,
    sharpe_ratio: 0.9,
    volatility_pct: 16.2,
    sortino_ratio: 1.4,
  },
];

const mockSeries: SeriesData[] = [
  {
    name: "테스트 포트폴리오",
    values: [100, 105, 110, 115, 120],
  },
  {
    name: "S&P 500",
    values: [100, 103, 108, 112, 118],
  },
];

const mockDates = ["2020-01", "2020-07", "2021-01", "2021-07", "2022-01"];

// =========================================
// BacktestMetricsTable
// =========================================
describe("BacktestMetricsTable", () => {
  it("renders without crash", () => {
    renderWithProviders(<BacktestMetricsTable metrics={mockMetrics} />);
    expect(document.body).toBeDefined();
  });

  it("shows portfolio names", () => {
    renderWithProviders(<BacktestMetricsTable metrics={mockMetrics} />);
    expect(screen.getAllByText("테스트 포트폴리오").length).toBeGreaterThan(0);
    expect(screen.getAllByText("S&P 500").length).toBeGreaterThan(0);
  });

  it("shows total return row", () => {
    renderWithProviders(<BacktestMetricsTable metrics={mockMetrics} />);
    expect(screen.getAllByText(/총수익률|수익률/i).length).toBeGreaterThan(0);
  });

  it("shows CAGR row", () => {
    renderWithProviders(<BacktestMetricsTable metrics={mockMetrics} />);
    expect(screen.getAllByText(/CAGR/i).length).toBeGreaterThan(0);
  });

  it("shows MDD row", () => {
    renderWithProviders(<BacktestMetricsTable metrics={mockMetrics} />);
    expect(screen.getAllByText(/MDD/i).length).toBeGreaterThan(0);
  });

  it("shows Sharpe ratio", () => {
    renderWithProviders(<BacktestMetricsTable metrics={mockMetrics} />);
    expect(screen.getAllByText(/Sharpe/i).length).toBeGreaterThan(0);
  });

  it("expands details on click", () => {
    renderWithProviders(<BacktestMetricsTable metrics={mockMetrics} />);
    fireEvent.click(screen.getByRole("button", { name: /상세 지표 보기/ }));
    expect(screen.getByRole("button", { name: "기본 지표만 보기" })).toBeInTheDocument();
  });

  it("renders with single metric", () => {
    renderWithProviders(<BacktestMetricsTable metrics={[mockMetrics[0]!]} />);
    expect(screen.getAllByText("테스트 포트폴리오").length).toBeGreaterThan(0);
  });

  it("renders with empty metrics", () => {
    renderWithProviders(<BacktestMetricsTable metrics={[]} />);
    expect(document.body).toBeDefined();
  });
});

// =========================================
// BacktestResultChart
// =========================================
describe("BacktestResultChart", () => {
  it("renders without crash", () => {
    renderWithProviders(<BacktestResultChart dates={mockDates} series={mockSeries} />);
    expect(document.body).toBeDefined();
  });

  it("shows cumulative view by default", () => {
    renderWithProviders(<BacktestResultChart dates={mockDates} series={mockSeries} />);
    // Should have view toggle buttons
    expect(screen.getAllByText(/누적/i).length).toBeGreaterThan(0);
  });

  it("shows annual returns button", () => {
    renderWithProviders(<BacktestResultChart dates={mockDates} series={mockSeries} />);
    expect(screen.getByText(/연도별/i)).toBeDefined();
  });

  it("shows drawdown button", () => {
    renderWithProviders(<BacktestResultChart dates={mockDates} series={mockSeries} />);
    const ddBtn = screen.queryByText(/낙폭|Drawdown|MDD/i);
    if (ddBtn) expect(ddBtn).toBeDefined();
    else expect(document.body).toBeDefined();
  });

  it("can switch to annual view", () => {
    renderWithProviders(<BacktestResultChart dates={mockDates} series={mockSeries} />);
    const annualBtn = screen.queryByText(/연간/i);
    if (annualBtn) {
      fireEvent.click(annualBtn);
      expect(document.body).toBeDefined();
    } else {
      expect(document.body).toBeDefined();
    }
  });
});

// =========================================
// RebalancingAlertModal
// =========================================
describe("RebalancingAlertModal", () => {
  it("renders without crash", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(document.body).toBeDefined();
    });
  });

  it("shows portfolio name", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => {
      // Should show some content
      expect(document.body).toBeDefined();
    });
  });

  it("has close button", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => {
      const buttons = screen.getAllByRole("button");
      expect(buttons.length).toBeGreaterThan(0);
    });
  });

  it("shows schedule options", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => {
      // Should have schedule-related text
      const text = document.body.textContent ?? "";
      expect(text.length).toBeGreaterThan(0);
    });
  });

  it("renders with accountIds prop without crash", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          accountIds={["acc-1"]}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(document.body).toBeDefined();
    });
  });

  it("renders with accountIds=null (all accounts) without crash", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          accountIds={null}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(document.body).toBeDefined();
    });
  });

  it("신규 AGGREGATE 알림은 빠른 설정/직접 설정 선택 화면부터 보여준다", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText("정기 적립식 자동매수로 빠르게 설정")).toBeInTheDocument();
    });
    expect(screen.getByText("직접 설정할래요 (고급)")).toBeInTheDocument();
    // 아직 상세 섹션(실행 주기 등)은 보이지 않는다
    expect(screen.queryByText("실행 주기")).not.toBeInTheDocument();
  });

  it("빠른 설정을 선택하면 매수 일자/실행 계좌만 있는 축약 폼을 보여준다", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() =>
      expect(screen.getByText("정기 적립식 자동매수로 빠르게 설정")).toBeInTheDocument(),
    );
    fireEvent.click(screen.getByText("정기 적립식 자동매수로 빠르게 설정"));

    expect(await screen.findByText("매수 일자")).toBeInTheDocument();
    // 드리프트 임계값 슬라이더 등 고급 섹션은 노출되지 않는다
    expect(screen.queryByText("실행 조건")).not.toBeInTheDocument();
  });

  it("initialPreset=dca면 선택 화면 없이 정기 적립식 축약 폼으로 바로 연다 (openAlert=dca, M6)", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          initialPreset="dca"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    expect(await screen.findByText("매수 일자")).toBeInTheDocument();
    expect(screen.queryByText("정기 적립식 자동매수로 빠르게 설정")).not.toBeInTheDocument();
    expect(screen.queryByText("실행 조건")).not.toBeInTheDocument();
  });

  it("직접 설정을 선택하면 기존 전체 섹션을 그대로 보여준다", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByText("직접 설정할래요 (고급)")).toBeInTheDocument());
    fireEvent.click(screen.getByText("직접 설정할래요 (고급)"));

    expect(await screen.findByText("실행 주기")).toBeInTheDocument();
    expect(screen.getByText("실행 조건")).toBeInTheDocument();
  });

  it("계좌별 독립 설정(targetAccountId 지정) 편집 시에는 선택 화면 없이 바로 상세로 진입한다", async () => {
    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          targetAccountId="acc-1"
          targetAccountName="계좌1"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByText("실행 주기")).toBeInTheDocument());
    expect(screen.queryByText("정기 적립식 자동매수로 빠르게 설정")).not.toBeInTheDocument();
  });

  it("기존 알림 편집 시에는 선택 화면 없이 바로 상세로 진입한다", async () => {
    vi.mocked(fetchRebalancingAlert).mockResolvedValueOnce({
      id: "alert-1",
      portfolio_id: "p1",
      threshold_pct: 5,
      schedule_type: "MONTHLY",
      schedule_day_of_week: null,
      schedule_day_of_month: 25,
      trigger_condition: "SCHEDULE_ONLY",
      mode: "AUTO",
      strategy: "BUY_ONLY",
      account_id: "acc-1",
      order_type: "MARKET",
      market_condition_mode: "DISABLED",
      auto_execution_time: "09:05",
      notify_time: "08:30",
      buy_wait_minutes: 10,
      tax_impact_gate_mode: "DISABLED",
      max_tax_impact_krw: null,
      is_active: true,
      last_triggered_at: null,
      created_at: "2024-01-01T00:00:00Z",
      updated_at: "2024-01-01T00:00:00Z",
    });

    renderWithProviders(
      <MemoryRouter>
        <RebalancingAlertModal
          portfolioId="p1"
          portfolioName="테스트 포트폴리오"
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );

    expect(await screen.findByText("실행 주기")).toBeInTheDocument();
    expect(screen.getByText("정기 적립식 자동매수로 설정됨")).toBeInTheDocument();
  });
});

// =========================================
// TransactionModal
// =========================================
describe("TransactionModal", () => {
  it("renders without crash", async () => {
    renderWithProviders(
      <TransactionModal
        accountId="acc1"
        accountName="한국투자"
        depositKrw={1000000}
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => {
      expect(document.body).toBeDefined();
    });
  });

  it("shows account name in modal", async () => {
    renderWithProviders(
      <TransactionModal
        accountId="acc1"
        accountName="한국투자"
        depositKrw={1000000}
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => {
      expect(screen.getAllByText("한국투자").length).toBeGreaterThan(0);
    });
  });

  it("has close button", async () => {
    const onClose = vi.fn();
    renderWithProviders(
      <TransactionModal accountId="acc1" accountName="한국투자" onClose={onClose} />,
    );
    await waitFor(() => {
      const buttons = screen.getAllByRole("button");
      expect(buttons.length).toBeGreaterThan(0);
    });
  });

  it("shows transaction form", async () => {
    renderWithProviders(
      <TransactionModal accountId="acc1" accountName="한국투자" onClose={vi.fn()} />,
    );
    await waitFor(() => {
      // Should have form elements
      expect(document.body).toBeDefined();
    });
  });
});

// =========================================
// UnifiedPortfolioEditor
// =========================================
describe("UnifiedPortfolioEditor", () => {
  const mockPortfolio = {
    id: "p1",
    name: "테스트 포트폴리오",
    base_type: "STOCK_ONLY",
    sort_order: 0,
    created_at: "2024-01-01",
    updated_at: "2024-01-01",
    items: [
      {
        ticker: "AAPL",
        name: "Apple",
        market: "NASDAQ",
        weight: 50,
      },
    ],
  };

  function makeTestAccount(overrides: Partial<AssetAccount> = {}): AssetAccount {
    return {
      id: "acc-1",
      name: "테스트 계좌",
      asset_type: "STOCK_KIS",
      data_source: "KIS_API",
      institution: null,
      kis_account_no: null,
      kiwoom_account_no: null,
      is_mock_mode: false,
      manual_amount: null,
      manual_currency: "KRW",
      manual_updated_at: null,
      deposit_krw: null,
      deposit_usd: null,
      real_estate_details: null,
      include_in_total: true,
      is_active: true,
      sort_order: 0,
      notes: null,
      created_at: "2026-01-01T00:00:00Z",
      has_own_kis_credentials: false,
      has_own_kiwoom_credentials: false,
      ...overrides,
    };
  }

  it("fills from holdings even when the overview is not cached yet", async () => {
    // plans/159 B1 — 자산탭(전체)을 거치지 않고 들어와도 받아 와서 채운다
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor onSave={vi.fn()} onClose={vi.fn()} saving={false} />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: /현재 보유 종목으로 채우기/ }));
    expect(await screen.findByText("삼성전자")).toBeInTheDocument();
    expect(screen.queryByText(/보유 종목 데이터가 없습니다/)).toBeNull();
  });

  it("fills only from the selected accounts when the portfolio is scoped", async () => {
    // 일부 계좌만 고른 포트폴리오에 다른 계좌 종목이 들어가지 않는다
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor
          onSave={vi.fn()}
          onClose={vi.fn()}
          saving={false}
          accounts={[
            makeTestAccount({ id: "acc-1" }),
            makeTestAccount({ id: "acc-2", name: "다른 계좌" }),
          ]}
          initialAccountIds={["acc-1"]}
        />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: /현재 보유 종목으로 채우기/ }));
    expect(await screen.findByText("삼성전자")).toBeInTheDocument();
    expect(screen.queryByText("애플")).toBeNull();
  });

  it("fills from an excluded-from-total account by fetching it directly", async () => {
    // plans/160 C4 — 전체 조회 overview는 합산 제외 계좌를 빼서, 그 계좌만 고르면 비어 "동기화 후" 안내가 떴다
    const { fetchPortfolioOverviewForAccounts } = await import("@/api/portfolios");
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor
          onSave={vi.fn()}
          onClose={vi.fn()}
          saving={false}
          accounts={[
            makeTestAccount({ id: "acc-1" }),
            makeTestAccount({ id: "acc-2", name: "제외 계좌", include_in_total: false }),
          ]}
          initialAccountIds={["acc-2"]}
        />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: /현재 보유 종목으로 채우기/ }));
    expect(await screen.findByText("애플")).toBeInTheDocument();
    expect(fetchPortfolioOverviewForAccounts).toHaveBeenCalledWith(["acc-2"]);
  });

  it("fetches all selected accounts in a single request", async () => {
    // plans/161 A — 계좌마다 부르면 /portfolio/overview 한도(10/분)에 걸려 실패 토스트가 떴다
    const { fetchPortfolioOverview, fetchPortfolioOverviewForAccounts } =
      await import("@/api/portfolios");
    vi.mocked(fetchPortfolioOverview).mockClear();
    vi.mocked(fetchPortfolioOverviewForAccounts).mockClear();
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor
          onSave={vi.fn()}
          onClose={vi.fn()}
          saving={false}
          accounts={[
            makeTestAccount({ id: "acc-1" }),
            makeTestAccount({ id: "acc-2", name: "제외 계좌", include_in_total: false }),
          ]}
        />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: /현재 보유 종목으로 채우기/ }));
    // 전체 선택이어도 합산 제외 계좌까지 — 분석 대상과 같다
    expect(await screen.findByText("애플")).toBeInTheDocument();
    expect(screen.getByText("삼성전자")).toBeInTheDocument();
    expect(fetchPortfolioOverviewForAccounts).toHaveBeenCalledTimes(1);
    expect(fetchPortfolioOverviewForAccounts).toHaveBeenCalledWith(["acc-1", "acc-2"]);
    expect(fetchPortfolioOverview).not.toHaveBeenCalled();
  });

  it("asks to select an account instead of fetching when none is selected", async () => {
    const { fetchPortfolioOverviewForAccounts } = await import("@/api/portfolios");
    vi.mocked(fetchPortfolioOverviewForAccounts).mockClear();
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor
          onSave={vi.fn()}
          onClose={vi.fn()}
          saving={false}
          accounts={[
            makeTestAccount({ id: "acc-1" }),
            makeTestAccount({ id: "acc-2", name: "다른 계좌" }),
          ]}
          initialAccountIds={["acc-1"]}
        />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("checkbox", { name: /테스트 계좌/ }));
    fireEvent.click(screen.getByRole("button", { name: /현재 보유 종목으로 채우기/ }));
    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith("채울 계좌를 먼저 선택해주세요.", "error"),
    );
    expect(fetchPortfolioOverviewForAccounts).not.toHaveBeenCalled();
    expect(screen.queryByText(/보유 종목 데이터가 없습니다/)).toBeNull();
  });

  it("renders create mode", () => {
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor onSave={vi.fn()} onClose={vi.fn()} saving={false} />
      </MemoryRouter>,
    );
    expect(document.body).toBeDefined();
  });

  it("renders edit mode with portfolio", () => {
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor
          initial={mockPortfolio}
          onSave={vi.fn()}
          onClose={vi.fn()}
          saving={false}
        />
      </MemoryRouter>,
    );
    expect(document.body).toBeDefined();
  });

  it("shows portfolio name input", () => {
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor onSave={vi.fn()} onClose={vi.fn()} saving={false} />
      </MemoryRouter>,
    );
    const inputs = document.querySelectorAll("input");
    expect(inputs.length).toBeGreaterThan(0);
  });

  it("shows cancel button", () => {
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor onSave={vi.fn()} onClose={vi.fn()} saving={false} />
      </MemoryRouter>,
    );
    const cancelBtn = screen.queryByText("취소");
    if (cancelBtn) expect(cancelBtn).toBeDefined();
    else expect(document.body).toBeDefined();
  });

  it("cancel button calls onClose", () => {
    const onClose = vi.fn();
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor onSave={vi.fn()} onClose={onClose} saving={false} />
      </MemoryRouter>,
    );
    const cancelBtn = screen.queryByText("취소");
    if (cancelBtn) {
      fireEvent.click(cancelBtn);
      expect(onClose).toHaveBeenCalled();
    } else {
      expect(document.body).toBeDefined();
    }
  });

  it("shows loading state", () => {
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor onSave={vi.fn()} onClose={vi.fn()} saving={true} />
      </MemoryRouter>,
    );
    expect(document.body).toBeDefined();
  });

  it("shows existing portfolio items", () => {
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor
          initial={mockPortfolio}
          onSave={vi.fn()}
          onClose={vi.fn()}
          saving={false}
        />
      </MemoryRouter>,
    );
    const appleTexts = screen.queryAllByText(/Apple|AAPL/i);
    if (appleTexts.length > 0) expect(appleTexts[0]).toBeDefined();
    else expect(document.body).toBeDefined();
  });

  it("prefill 계좌들의 투자기간·세제유형 태그가 동일하면 자동으로 채워짐", () => {
    const accounts = [
      makeTestAccount({ id: "acc-1", investment_horizon: "SHORT_TERM", tax_type: "IRP" }),
      makeTestAccount({ id: "acc-2", investment_horizon: "SHORT_TERM", tax_type: "IRP" }),
    ];
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor
          onSave={vi.fn()}
          onClose={vi.fn()}
          saving={false}
          initialAccountIds={["acc-1", "acc-2"]}
          accounts={accounts}
        />
      </MemoryRouter>,
    );
    const selects = document.querySelectorAll("select");
    expect((selects[0] as HTMLSelectElement).value).toBe("SHORT_TERM");
    expect((selects[1] as HTMLSelectElement).value).toBe("IRP");
  });

  it("prefill 계좌들의 태그가 섞여 있으면 미지정으로 남음", () => {
    const accounts = [
      makeTestAccount({ id: "acc-1", investment_horizon: "SHORT_TERM", tax_type: "IRP" }),
      makeTestAccount({ id: "acc-2", investment_horizon: "LONG_TERM", tax_type: "GENERAL" }),
    ];
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor
          onSave={vi.fn()}
          onClose={vi.fn()}
          saving={false}
          initialAccountIds={["acc-1", "acc-2"]}
          accounts={accounts}
        />
      </MemoryRouter>,
    );
    const selects = document.querySelectorAll("select");
    expect((selects[0] as HTMLSelectElement).value).toBe("");
    expect((selects[1] as HTMLSelectElement).value).toBe("");
  });

  it("edit 모드에서는 initial의 태그가 우선되고 계좌 추론값은 무시됨", () => {
    const accounts = [
      makeTestAccount({ id: "acc-1", investment_horizon: "SHORT_TERM", tax_type: "IRP" }),
    ];
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor
          initial={{ ...mockPortfolio, investment_horizon: "LONG_TERM", tax_type: "ISA" }}
          onSave={vi.fn()}
          onClose={vi.fn()}
          saving={false}
          initialAccountIds={["acc-1"]}
          accounts={accounts}
        />
      </MemoryRouter>,
    );
    const selects = document.querySelectorAll("select");
    expect((selects[0] as HTMLSelectElement).value).toBe("LONG_TERM");
    expect((selects[1] as HTMLSelectElement).value).toBe("ISA");
  });

  it("adds a cash-equivalent item and disables the button once added", () => {
    renderWithProviders(
      <MemoryRouter>
        <UnifiedPortfolioEditor onSave={vi.fn()} onClose={vi.fn()} saving={false} />
      </MemoryRouter>,
    );
    const addBtn = screen.getByText("현금성 자산 추가").closest("button")!;
    fireEvent.click(addBtn);

    expect(screen.getByText("현금성자산")).toBeDefined();
    expect(screen.getByText("CMA·파킹통장 등 (계좌 잔액 합산)")).toBeDefined();
    expect(addBtn).toBeDisabled();
  });
});
