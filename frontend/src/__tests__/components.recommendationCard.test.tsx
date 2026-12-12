import type { ReactNode } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { renderWithProviders as renderWithProvidersBase } from "@/test/renderWithProviders";
import type {
  GoalRecommendation,
  HorizonGoalRecommendation,
  HorizonRecommendationResponse,
} from "@/api/rebalancing";
import type { SettingsData } from "@/api/settings";
import type { Portfolio } from "@/api/portfolios";
import type { AssetAccount } from "@/api/assets";

const fetchOverallGoalRecommendation = vi.fn();
const fetchHorizonGoalRecommendations = vi.fn();
const fetchAgeGoalRecommendation = vi.fn();
const fetchPortfolioExpectedMetrics = vi.fn();
const analyzeCandidateOverlap = vi.fn();
const fetchSettings = vi.fn();
const updateGoalCandidateTickers = vi.fn();
const updateGoalRecommendationOptions = vi.fn();
const fetchPortfolios = vi.fn();
const updatePortfolio = vi.fn();
const fetchAccounts = vi.fn();
const useStockSearchMock = vi.fn();
const toastMock = vi.fn();

vi.mock("@/api/rebalancing", () => ({
  fetchOverallGoalRecommendation: (...args: unknown[]) => fetchOverallGoalRecommendation(...args),
  fetchHorizonGoalRecommendations: (...args: unknown[]) => fetchHorizonGoalRecommendations(...args),
  fetchAgeGoalRecommendation: (...args: unknown[]) => fetchAgeGoalRecommendation(...args),
  fetchPortfolioExpectedMetrics: (...args: unknown[]) => fetchPortfolioExpectedMetrics(...args),
  analyzeCandidateOverlap: (...args: unknown[]) => analyzeCandidateOverlap(...args),
  CASH_EQUIVALENT_TICKER: "CASH_EQUIVALENT",
}));

vi.mock("@/api/settings", () => ({
  fetchSettings: (...args: unknown[]) => fetchSettings(...args),
  updateGoalCandidateTickers: (...args: unknown[]) => updateGoalCandidateTickers(...args),
  updateGoalRecommendationOptions: (...args: unknown[]) => updateGoalRecommendationOptions(...args),
}));

vi.mock("@/api/portfolios", () => ({
  fetchPortfolios: (...args: unknown[]) => fetchPortfolios(...args),
  updatePortfolio: (...args: unknown[]) => updatePortfolio(...args),
}));

vi.mock("@/api/assets", async () => {
  const actual = await vi.importActual<typeof import("@/api/assets")>("@/api/assets");
  return {
    ...actual,
    fetchAccounts: (...args: unknown[]) => fetchAccounts(...args),
  };
});

vi.mock("@/hooks/useStockSearch", () => ({
  useStockSearch: (...args: unknown[]) => useStockSearchMock(...args),
}));

vi.mock("@/utils/toast", () => ({ toast: (...args: unknown[]) => toastMock(...args) }));

import RecommendationCard from "@/components/rebalancing/RecommendationCard";

// RecommendationCard가 목표 미설정 안내에 <Link>(react-router-dom)를 렌더링하므로 Router 컨텍스트가 필요하다.
function renderWithProviders(ui: ReactNode) {
  return renderWithProvidersBase(<MemoryRouter>{ui}</MemoryRouter>);
}

function makePortfolio(overrides: Partial<Portfolio> = {}): Portfolio {
  return {
    id: "p1",
    name: "메인 포트폴리오",
    items: [{ ticker: "AAPL", name: "Apple", market: "NASDAQ", weight: 100 }],
    base_type: "STOCK_ONLY",
    account_ids: null,
    alert_scope: "AGGREGATE",
    sort_order: 0,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeAccount(overrides: Partial<AssetAccount> = {}): AssetAccount {
  return {
    id: "a1",
    name: "키움 증권",
    asset_type: "STOCK_KIWOOM",
    data_source: "KIWOOM_API",
    institution: null,
    kis_account_no: null,
    kiwoom_account_no: "1234",
    is_mock_mode: false,
    manual_amount: null,
    manual_currency: "KRW",
    manual_updated_at: null,
    deposit_krw: 0,
    deposit_usd: null,
    real_estate_details: null,
    include_in_total: true,
    is_active: true,
    sort_order: 0,
    notes: null,
    created_at: "2026-01-01T00:00:00Z",
    has_own_kis_credentials: false,
    has_own_kiwoom_credentials: false,
    target_portfolio_id: null,
    tax_type: "GENERAL",
    ...overrides,
  };
}

function makeSettingsData(overrides: Partial<SettingsData> = {}): SettingsData {
  return {
    has_kis: false,
    has_dart: false,
    goal_amount: 100_000_000,
    goal_annual_return_pct: null,
    annual_deposit_goal: null,
    monthly_deposit_amount: null,
    retirement_target_year: 2040,
    user_email: "test@example.com",
    notification_email: null,
    annual_dividend_goal: null,
    fcm_token_stored: false,
    composite_signal_alerts_enabled: true,
    market_signal_daily_digest_enabled: false,
    year_end_tax_reminder_enabled: false,
    goal_achievement_alerts_enabled: true,
    monthly_report_enabled: true,
    recommendation_drift_alert_enabled: false,
    challenge_reminders_enabled: false,
    goal_candidate_tickers: [],
    goal_risk_tolerance: "CONSERVATIVE",
    goal_max_weight_pct: 40.0,
    goal_cagr_lookback_years: 10,
    goal_short_term_equity_floor_pct: 80.0,
    goal_bond_ceiling_pct: null,
    goal_cash_ceiling_pct: null,
    age_group: null,
    birth_year: null,
    income_bracket: null,
    auto_rebalancing_max_order_value_krw: 50_000_000.0,
    auto_rebalancing_daily_value_cap_krw: null,
    ...overrides,
  };
}

function makeOverallRecommendation(
  overrides: Partial<GoalRecommendation> = {},
): GoalRecommendation {
  return {
    generated_at: "2026-07-06T00:00:00Z",
    is_configured: true,
    required_return_pct: 8.5,
    required_dividend_yield_pct: null,
    recommended_items: [
      {
        ticker: "SPY",
        name: "SPDR S&P 500 ETF",
        market: "NYSE",
        weight: 60,
        dividend_yield_pct: null,
      },
      {
        ticker: "SCHD",
        name: "Schwab US Dividend Equity ETF",
        market: "NYSE",
        weight: 40,
        dividend_yield_pct: null,
      },
    ],
    expected_return_pct: 9.1,
    expected_dividend_yield_pct: 2.1,
    expected_volatility_pct: 12.3,
    note: null,
    cagr_lookback_years: 10,
    risk_tolerance: "CONSERVATIVE",
    max_weight_pct: 40.0,
    market_signal_level: null,
    suggested_candidates: [],
    ...overrides,
  };
}

function makeAgeRecommendation(overrides: Partial<GoalRecommendation> = {}): GoalRecommendation {
  return {
    generated_at: "2026-07-23T00:00:00Z",
    is_configured: true,
    required_return_pct: null,
    required_dividend_yield_pct: null,
    recommended_items: [
      {
        ticker: "SPY",
        name: "SPDR S&P 500 ETF",
        market: "NYSE",
        weight: 70,
        dividend_yield_pct: null,
      },
      {
        ticker: "QQQ",
        name: "Invesco QQQ Trust",
        market: "NASDAQ",
        weight: 30,
        dividend_yield_pct: null,
      },
    ],
    expected_return_pct: 10.2,
    expected_dividend_yield_pct: 1.5,
    expected_volatility_pct: 16.0,
    note: null,
    cagr_lookback_years: 10,
    risk_tolerance: "AGGRESSIVE",
    max_weight_pct: 40.0,
    market_signal_level: null,
    age_bracket: "20~30대 초반",
    includes_cash_equivalent: false,
    suggested_candidates: [],
    ...overrides,
  };
}

function makeHorizonRec(
  overrides: Partial<HorizonGoalRecommendation> = {},
): HorizonGoalRecommendation {
  return {
    investment_horizon: "SHORT_TERM",
    tax_type: "GENERAL",
    base_krw: 5_000_000,
    account_count: 1,
    recommended_items: [
      {
        ticker: "153130",
        name: "KODEX 단기채권",
        market: "KOSPI",
        weight: 60,
        dividend_yield_pct: null,
      },
      {
        ticker: "114260",
        name: "KODEX 국고채3년",
        market: "KOSPI",
        weight: 40,
        dividend_yield_pct: null,
      },
    ],
    required_dividend_yield_pct: null,
    expected_return_pct: 2.5,
    expected_dividend_yield_pct: null,
    expected_volatility_pct: null,
    risk_tolerance: "CONSERVATIVE",
    max_weight_pct: 40,
    includes_cash_equivalent: false,
    market_signal_level: null,
    note: null,
    suggested_candidates: [],
    ...overrides,
  };
}

function makeHorizonResponse(
  recommendations: HorizonGoalRecommendation[],
): HorizonRecommendationResponse {
  return { generated_at: "2026-07-13T00:00:00Z", recommendations };
}

describe("RecommendationCard", () => {
  beforeEach(() => {
    fetchOverallGoalRecommendation.mockReset();
    analyzeCandidateOverlap.mockReset();
    analyzeCandidateOverlap.mockResolvedValue({
      groups: [],
      profiles: [],
      price_data_available: true,
    });
    fetchHorizonGoalRecommendations.mockReset();
    fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([]));
    fetchAgeGoalRecommendation.mockReset();
    fetchAgeGoalRecommendation.mockResolvedValue(
      makeAgeRecommendation({ is_configured: false, recommended_items: [] }),
    );
    fetchPortfolioExpectedMetrics.mockReset();
    fetchPortfolioExpectedMetrics.mockResolvedValue({
      expected_return_pct: 7.0,
      expected_dividend_yield_pct: 1.0,
      expected_volatility_pct: 15.0,
    });
    fetchSettings.mockReset();
    fetchSettings.mockResolvedValue(makeSettingsData());
    updateGoalCandidateTickers.mockReset();
    updateGoalCandidateTickers.mockResolvedValue({ detail: "저장되었습니다" });
    updateGoalRecommendationOptions.mockReset();
    updateGoalRecommendationOptions.mockResolvedValue({ detail: "저장되었습니다" });
    fetchPortfolios.mockReset();
    fetchPortfolios.mockResolvedValue([]);
    fetchAccounts.mockReset();
    fetchAccounts.mockResolvedValue([]);
    updatePortfolio.mockReset();
    toastMock.mockReset();
    useStockSearchMock.mockReset();
    useStockSearchMock.mockReturnValue({
      suggestions: [],
      isSearching: false,
      search: vi.fn(),
      clearSuggestions: vi.fn(),
    });
  });

  describe("전체 탭 (목표 역산)", () => {
    it("keeps the basis selector and settings usable while the overall recommendation is still computing", async () => {
      fetchOverallGoalRecommendation.mockReturnValue(new Promise(() => {}));
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/추천 비중을 계산하고 있어요/)).toBeDefined();
      expect(screen.getByText("연령대")).toBeDefined();
      expect(screen.getByText(/후보 ETF 관리/)).toBeDefined();

      // 기다리지 않고 연령대 기준으로 넘어갈 수 있다
      fireEvent.click(screen.getByText("연령대"));
      await waitFor(() => expect(fetchAgeGoalRecommendation).toHaveBeenCalled());
    });

    it("계산 시각을 보여 주고, 지난 결과(is_stale)면 다시 계산 중이라고 알린다 (plans/212 B4)", async () => {
      const threeHoursAgo = new Date(Date.now() - 3 * 3_600_000).toISOString();
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({ generated_at: threeHoursAgo, is_stale: true }),
      );
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/3시간 전 계산/)).toBeDefined();
      expect(screen.getByText(/다시 계산 중/)).toBeDefined();
    });

    it("shows a retry action inside the card when the overall recommendation fails", async () => {
      fetchOverallGoalRecommendation.mockRejectedValue(new Error("boom"));
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText("추천 비중을 불러오지 못했습니다.")).toBeDefined();
      expect(screen.getByText("연령대")).toBeDefined();
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fireEvent.click(screen.getByText("다시 시도"));
      await waitFor(() => expect(fetchOverallGoalRecommendation).toHaveBeenCalledTimes(2));
    });

    it("shows the not-configured guidance instead of hiding the card", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({ is_configured: false, recommended_items: [] }),
      );
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText("추천 비중")).toBeDefined();
      expect(screen.getByText("전체")).toBeDefined();
      expect(
        await screen.findByText("목표금액·목표연도를 설정하면 추천을 받을 수 있습니다"),
      ).toBeDefined();
      expect(screen.queryByText(/에 적용/)).toBeNull();
    });

    it("shows the note and a candidate-manager entry point when there are no recommended items", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({ recommended_items: [], note: "이미 목표 금액을 달성했습니다" }),
      );
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText("이미 목표 금액을 달성했습니다")).toBeDefined();
      expect(screen.getByText(/후보 ETF 관리/)).toBeDefined();
      expect(screen.queryByText(/에 적용/)).toBeNull();
    });

    it("renders recommended items and required/expected return", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/SPY/)).toBeDefined();
      expect(screen.getByText("60.0%")).toBeDefined();
      expect(screen.getByText("40.0%")).toBeDefined();
      expect(screen.getByText(/최근 10년 원화 CAGR 기준/)).toBeDefined();
      expect(screen.getByText(/예상 변동성은 연 12\.3%입니다/)).toBeDefined();
    });

    it("shows which saved settings the overall recommendation was computed with", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({ risk_tolerance: "AGGRESSIVE", max_weight_pct: 25 }),
      );
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/적용된 설정: 투자성향 공격적/)).toBeDefined();
      expect(screen.getByText(/종목당 최대 25%/)).toBeDefined();
    });

    it("shows the target (required) dividend yield when a dividend goal is set", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({ required_dividend_yield_pct: 5.0 }),
      );
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/목표 배당수익률 연 5\.0%/)).toBeDefined();
    });

    it("offers applying to a portfolio even when none is set as the base (기준) portfolio", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchPortfolios.mockResolvedValue([makePortfolio()]);
      fetchAccounts.mockResolvedValue([makeAccount({ target_portfolio_id: null })]);
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText("메인 포트폴리오에 적용")).toBeDefined();
    });

    it("shows a hint instead of an apply control when there is no portfolio at all", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchPortfolios.mockResolvedValue([]);
      fetchAccounts.mockResolvedValue([makeAccount({ target_portfolio_id: null })]);
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/아직 포트폴리오가 없어요/)).toBeDefined();
      expect(screen.queryByText(/에 적용/)).toBeNull();
    });

    it("offers a create-new-portfolio button that reports normalized weights even without a target portfolio", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({
          recommended_items: [
            {
              ticker: "SPY",
              name: "SPDR S&P 500 ETF",
              market: "NYSE",
              weight: 33.33,
              dividend_yield_pct: null,
            },
            {
              ticker: "SCHD",
              name: "Schwab US Dividend Equity ETF",
              market: "NYSE",
              weight: 66.67,
              dividend_yield_pct: null,
            },
          ],
        }),
      );
      const onCreatePortfolio = vi.fn();
      renderWithProviders(<RecommendationCard onCreatePortfolio={onCreatePortfolio} />);

      fireEvent.click(await screen.findByText("이 비중으로 새 포트폴리오 만들기"));

      expect(onCreatePortfolio).toHaveBeenCalledWith(
        [
          { ticker: "SPY", name: "SPDR S&P 500 ETF", market: "NYSE", weight: 33.3 },
          {
            ticker: "SCHD",
            name: "Schwab US Dividend Equity ETF",
            market: "NYSE",
            weight: 66.7,
          },
        ],
        "추천 포트폴리오",
      );
    });

    it("applies normalized recommended weights to the single target portfolio and reports success", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({
          recommended_items: [
            {
              ticker: "SPY",
              name: "SPDR S&P 500 ETF",
              market: "NYSE",
              weight: 33.33,
              dividend_yield_pct: null,
            },
            {
              ticker: "SCHD",
              name: "Schwab US Dividend Equity ETF",
              market: "NYSE",
              weight: 33.33,
              dividend_yield_pct: null,
            },
            {
              ticker: "TLT",
              name: "iShares 20+ Year Treasury Bond ETF",
              market: "NYSE",
              weight: 33.33,
              dividend_yield_pct: null,
            },
          ],
        }),
      );
      const portfolio = makePortfolio({ id: "target-1", name: "은퇴 포트폴리오" });
      fetchPortfolios.mockResolvedValue([portfolio]);
      fetchAccounts.mockResolvedValue([makeAccount({ target_portfolio_id: "target-1" })]);
      updatePortfolio.mockResolvedValue({ ...portfolio, items: [] });
      const onApplied = vi.fn();

      renderWithProviders(<RecommendationCard onApplied={onApplied} />);

      fireEvent.click(await screen.findByText("은퇴 포트폴리오에 적용"));
      fireEvent.click(await screen.findByText("적용"));

      await waitFor(() => expect(updatePortfolio).toHaveBeenCalled());
      expect(updatePortfolio).toHaveBeenCalledWith("target-1", {
        target_source: "RECOMMENDATION",
        items: [
          { ticker: "SPY", name: "SPDR S&P 500 ETF", market: "NYSE", weight: 33.3 },
          { ticker: "SCHD", name: "Schwab US Dividend Equity ETF", market: "NYSE", weight: 33.3 },
          {
            ticker: "TLT",
            name: "iShares 20+ Year Treasury Bond ETF",
            market: "NYSE",
            weight: 33.4,
          },
        ],
      });
      await waitFor(() => expect(onApplied).toHaveBeenCalledWith("target-1"));
    });

    it("shows a before/after comparison preview in the apply confirmation", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({
          recommended_items: [
            {
              ticker: "SPY",
              name: "SPDR S&P 500 ETF",
              market: "NYSE",
              weight: 80,
              dividend_yield_pct: null,
            },
          ],
          expected_return_pct: 9.1,
          expected_dividend_yield_pct: 2.1,
          expected_volatility_pct: 14.5,
        }),
      );
      const portfolio = makePortfolio({
        id: "target-1",
        name: "은퇴 포트폴리오",
        items: [{ ticker: "SPY", name: "SPDR S&P 500 ETF", market: "NYSE", weight: 50 }],
      });
      fetchPortfolios.mockResolvedValue([portfolio]);
      fetchAccounts.mockResolvedValue([makeAccount({ target_portfolio_id: "target-1" })]);
      fetchPortfolioExpectedMetrics.mockResolvedValue({
        expected_return_pct: 6.0,
        expected_dividend_yield_pct: 1.5,
        expected_volatility_pct: 10.0,
      });

      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("은퇴 포트폴리오에 적용"));

      const dialog = within(await screen.findByRole("dialog"));
      // 현재 비중(50%)과 추천 비중(80%)이 비교 테이블에 함께 노출됨
      expect(dialog.getByText("50.0%")).toBeDefined();
      expect(dialog.getByText("80.0%")).toBeDefined();

      // 현재(6.0%) → 추천(9.1%) 기대수익률 비교 요약이 로드된 후 노출됨
      await waitFor(() => expect(fetchPortfolioExpectedMetrics).toHaveBeenCalledWith("target-1"));
      expect(await dialog.findByText("6.0%")).toBeDefined();
      expect(dialog.getByText("9.1%")).toBeDefined();
    });

    it("preselects the base portfolio and lets the user switch the target when several exist", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchPortfolios.mockResolvedValue([
        makePortfolio({ id: "target-1", name: "국내 포트폴리오" }),
        makePortfolio({ id: "target-2", name: "해외 포트폴리오" }),
      ]);
      fetchAccounts.mockResolvedValue([
        makeAccount({ id: "a1", target_portfolio_id: "target-1" }),
        makeAccount({ id: "a2", target_portfolio_id: "target-2" }),
      ]);
      updatePortfolio.mockResolvedValue({});
      const onApplied = vi.fn();

      renderWithProviders(<RecommendationCard onApplied={onApplied} />);

      const applyButton = await screen.findByText("선택한 포트폴리오에 적용");
      // 기준 포트폴리오(첫 번째)가 기본 선택돼 바로 적용 가능
      expect(applyButton.closest("button")).not.toBeDisabled();

      fireEvent.change(screen.getByLabelText("적용할 포트폴리오"), {
        target: { value: "target-2" },
      });

      fireEvent.click(applyButton);
      fireEvent.click(await screen.findByText("적용"));

      await waitFor(() =>
        expect(updatePortfolio).toHaveBeenCalledWith("target-2", expect.anything()),
      );
    });

    it("toasts an error and does not report success when saving the recommendation fails", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchPortfolios.mockResolvedValue([makePortfolio({ id: "target-1" })]);
      fetchAccounts.mockResolvedValue([makeAccount({ target_portfolio_id: "target-1" })]);
      updatePortfolio.mockRejectedValue(new Error("저장 실패"));
      const onApplied = vi.fn();

      renderWithProviders(<RecommendationCard onApplied={onApplied} />);

      fireEvent.click(await screen.findByText(/에 적용/));
      fireEvent.click(await screen.findByText("적용"));

      await waitFor(() => expect(toastMock).toHaveBeenCalled());
      expect(onApplied).not.toHaveBeenCalled();
    });

    it("renders a clamp note alongside a successful recommendation", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({
          note: "선택한 리스크 성향의 여유 수익률 목표는 종목당 최대 비중 제약 하에서 달성 가능한 최대 기대수익률까지만 반영되었습니다",
        }),
      );
      renderWithProviders(<RecommendationCard />);

      expect(
        await screen.findByText(
          "선택한 리스크 성향의 여유 수익률 목표는 종목당 최대 비중 제약 하에서 달성 가능한 최대 기대수익률까지만 반영되었습니다",
        ),
      ).toBeDefined();
    });

    it("shows suggested high-yield candidates with an add button, and saves the merged list without touching recommended weights when clicked", async () => {
      fetchSettings.mockResolvedValue(
        makeSettingsData({
          goal_candidate_tickers: [{ ticker: "SPY", name: "SPDR S&P 500 ETF", market: "NYSE" }],
        }),
      );
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({
          note: "등록된 후보로는 배당 목표(연 5.0%)를 달성하기 어렵습니다 — 아래 고배당 후보를 추가하면 도움이 됩니다",
          suggested_candidates: [
            {
              ticker: "JEPQ",
              name: "JPMorgan Nasdaq Equity Premium Income ETF",
              market: "NASDAQ",
              asset_class: "EQUITY",
              dividend_yield_pct: 9.95,
            },
          ],
        }),
      );
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/Nasdaq Equity Premium/)).toBeDefined();
      // 승인 전이므로 제안된 종목(JEPQ)은 추천 비중 목록에는 나타나지 않는다(등록된 SPY/SCHD만 표시).
      expect(screen.queryByText(/\(JEPQ\)/)).toBeNull();

      fireEvent.click(screen.getByText("후보에 추가"));

      await waitFor(() => expect(updateGoalCandidateTickers).toHaveBeenCalled());
      expect(updateGoalCandidateTickers.mock.calls[0]![0]).toEqual([
        { ticker: "SPY", name: "SPDR S&P 500 ETF", market: "NYSE" },
        {
          ticker: "JEPQ",
          name: "JPMorgan Nasdaq Equity Premium Income ETF",
          market: "NASDAQ",
          asset_class: "EQUITY",
        },
      ]);
      await waitFor(() =>
        expect(toastMock).toHaveBeenCalledWith(expect.stringContaining("추가"), "success"),
      );
    });

    it("does not show a suggestion block when suggested_candidates is empty", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(
        makeOverallRecommendation({ suggested_candidates: [] }),
      );
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/SPY/)).toBeDefined();
      expect(screen.queryByText("후보에 추가")).toBeNull();
    });
  });

  describe("연령대 탭", () => {
    it("always shows the 연령대 tab alongside 전체", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText("전체")).toBeDefined();
      expect(screen.getByText("연령대")).toBeDefined();
    });

    it("shows the not-configured guidance and a settings shortcut when age_group is unset", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("연령대"));

      expect(
        await screen.findByText("연령대를 설정하면 연령대별 추천을 받을 수 있습니다"),
      ).toBeDefined();
      expect(screen.queryByText(/에 적용/)).toBeNull();

      fireEvent.click(screen.getByText("연령대 설정하기"));
      expect(await screen.findByText("연령대 (연령대별 추천)")).toBeDefined();
    });

    it("renders recommended items and the age bracket summary", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchAgeGoalRecommendation.mockResolvedValue(makeAgeRecommendation());
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("연령대"));

      expect(await screen.findByText(/SPY/)).toBeDefined();
      expect(screen.getByText("70.0%")).toBeDefined();
      expect(screen.getByText("30.0%")).toBeDefined();
      expect(screen.getByText(/20~30대 초반/)).toBeDefined();
      expect(screen.getByText(/예상 변동성 연 16\.0%/)).toBeDefined();
    });

    it("shows the target (required) dividend yield distinct from expected", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchAgeGoalRecommendation.mockResolvedValue(
        makeAgeRecommendation({
          required_dividend_yield_pct: 4.0,
          expected_dividend_yield_pct: 1.5,
        }),
      );
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("연령대"));

      expect(await screen.findByText(/목표 배당수익률 연 4\.0%/)).toBeDefined();
      expect(screen.getByText(/배당수익률 약 1\.5%/)).toBeDefined();
    });

    it("applies the age-based recommendation to the tagged target portfolio", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchAgeGoalRecommendation.mockResolvedValue(makeAgeRecommendation());
      fetchPortfolios.mockResolvedValue([makePortfolio({ id: "target-1" })]);
      fetchAccounts.mockResolvedValue([makeAccount({ target_portfolio_id: "target-1" })]);
      updatePortfolio.mockResolvedValue({});
      const onApplied = vi.fn();
      renderWithProviders(<RecommendationCard onApplied={onApplied} />);

      fireEvent.click(await screen.findByText("연령대"));
      fireEvent.click(await screen.findByText(/에 적용/));
      fireEvent.click(await screen.findByText("적용"));

      await waitFor(() =>
        expect(updatePortfolio).toHaveBeenCalledWith(
          "target-1",
          expect.objectContaining({
            items: [
              { ticker: "SPY", name: "SPDR S&P 500 ETF", market: "NYSE", weight: 70 },
              { ticker: "QQQ", name: "Invesco QQQ Trust", market: "NASDAQ", weight: 30 },
            ],
          }),
        ),
      );
      await waitFor(() => expect(onApplied).toHaveBeenCalledWith("target-1"));
    });

    it("shows a note instead of items when the recommendation is insufficient", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchAgeGoalRecommendation.mockResolvedValue(
        makeAgeRecommendation({
          recommended_items: [],
          note: "등록된 후보 종목이 없습니다 — 후보 ETF를 추가해주세요",
        }),
      );
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("연령대"));

      expect(
        await screen.findByText("등록된 후보 종목이 없습니다 — 후보 ETF를 추가해주세요"),
      ).toBeDefined();
      expect(screen.queryByText(/에 적용/)).toBeNull();
    });
  });

  describe("추천 비중 변화 배지 (계획 3)", () => {
    it("shows a drift badge when the applied portfolio has different tickers than the recommendation", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      const portfolio = makePortfolio({
        id: "target-1",
        items: [{ ticker: "AAPL", name: "Apple", market: "NASDAQ", weight: 100 }],
      });
      fetchPortfolios.mockResolvedValue([portfolio]);
      fetchAccounts.mockResolvedValue([makeAccount({ target_portfolio_id: "target-1" })]);
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/추천 비중이 달라졌어요/)).toBeDefined();
      expect(screen.getByText(/신규 후보 2개/)).toBeDefined();
    });

    it("does not show a drift badge when the applied portfolio already matches the recommendation", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      const portfolio = makePortfolio({
        id: "target-1",
        items: [
          { ticker: "SPY", name: "SPDR S&P 500 ETF", market: "NYSE", weight: 60 },
          { ticker: "SCHD", name: "Schwab US Dividend Equity ETF", market: "NYSE", weight: 40 },
        ],
      });
      fetchPortfolios.mockResolvedValue([portfolio]);
      fetchAccounts.mockResolvedValue([makeAccount({ target_portfolio_id: "target-1" })]);
      renderWithProviders(<RecommendationCard />);

      await screen.findByText(/SPY/);
      expect(screen.queryByText(/추천 비중이 달라졌어요/)).toBeNull();
    });

    it("shows a drift badge with the max delta for the active horizon recommendation", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([makeHorizonRec()]));
      const portfolio = makePortfolio({
        id: "target-1",
        name: "단기 포트폴리오",
        items: [
          { ticker: "153130", name: "KODEX 단기채권", market: "KOSPI", weight: 50 },
          { ticker: "114260", name: "KODEX 국고채3년", market: "KOSPI", weight: 50 },
        ],
      });
      fetchPortfolios.mockResolvedValue([portfolio]);
      fetchAccounts.mockResolvedValue([
        makeAccount({ target_portfolio_id: "target-1", investment_horizon: "SHORT_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));

      expect(await screen.findByText(/최대 10%p 차이/)).toBeDefined();
    });

    it("does not show a drift badge for the horizon tab when weights already match", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([makeHorizonRec()]));
      const portfolio = makePortfolio({
        id: "target-1",
        name: "단기 포트폴리오",
        items: [
          { ticker: "153130", name: "KODEX 단기채권", market: "KOSPI", weight: 60 },
          { ticker: "114260", name: "KODEX 국고채3년", market: "KOSPI", weight: 40 },
        ],
      });
      fetchPortfolios.mockResolvedValue([portfolio]);
      fetchAccounts.mockResolvedValue([
        makeAccount({ target_portfolio_id: "target-1", investment_horizon: "SHORT_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));
      await screen.findByText(/KODEX 단기채권/);

      expect(screen.queryByText(/추천 비중이 달라졌어요/)).toBeNull();
    });
  });

  describe("후보 ETF 중복·총보수 비교", () => {
    const spyOverlap = {
      groups: [
        {
          reasons: ["SAME_INDEX"],
          max_correlation: null,
          members: [
            {
              ticker: "SPY",
              name: "SPDR S&P 500 ETF",
              market: "NYSE",
              held: false,
              candidate: true,
              ter_pct: 0.0945,
              base_index: null,
            },
            {
              ticker: "VOO",
              name: "Vanguard S&P 500 ETF",
              market: "NYSE",
              held: true,
              candidate: false,
              ter_pct: 0.03,
              base_index: null,
            },
          ],
          cheapest_ticker: "VOO",
          cheapest_market: "NYSE",
          ter_gap_pct: 0.0645,
        },
      ],
      profiles: [
        {
          ticker: "SPY",
          market: "NYSE",
          ter_pct: 0.0945,
          base_index: null,
          issuer: null,
          tracking_error_pct: null,
        },
        {
          ticker: "VOO",
          market: "NYSE",
          ter_pct: 0.03,
          base_index: null,
          issuer: null,
          tracking_error_pct: null,
        },
      ],
      price_data_available: true,
    };

    it("shows per-item fees, the weighted average and an overlap group touching a recommended item", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      analyzeCandidateOverlap.mockResolvedValue(spyOverlap);
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText(/· 보수 0.0945%/)).toBeDefined();
      // SCHD는 보수 미확인 → 확인된 비중(SPY 60%) 기준 평균
      expect(screen.getByText(/평균 총보수 연 0.0945%/)).toBeDefined();
      expect(screen.getByText(/보수 확인된 비중 60% 기준/)).toBeDefined();

      fireEvent.click(screen.getByText(/중복 투자 점검 · 1개 묶음/));
      expect(await screen.findByText(/보유 중/)).toBeDefined();
      expect(screen.getByText(/보수 0.03% · 최저/)).toBeDefined();
      expect(screen.getByText(/1,000만원 보유 시 연 약 6,450원/)).toBeDefined();
      // 추천 결과 화면은 저장된 후보 기준 호출(인자 없음)
      expect(analyzeCandidateOverlap).toHaveBeenCalledWith(undefined);
    });

    it("hides the overlap block when no group touches a recommended item", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      analyzeCandidateOverlap.mockResolvedValue({
        ...spyOverlap,
        groups: [
          {
            ...spyOverlap.groups[0],
            members: spyOverlap.groups[0]!.members.map((m, i) => ({ ...m, ticker: `X${i}` })),
          },
        ],
      });
      renderWithProviders(<RecommendationCard />);

      await screen.findByText(/· 보수 0.0945%/);
      expect(screen.queryByText(/중복 투자 점검/)).toBeNull();
    });

    it("warns on a candidate chip in the manager modal using the draft list", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchSettings.mockResolvedValue(
        makeSettingsData({
          goal_candidate_tickers: [
            { ticker: "SPY", name: "SPDR S&P 500 ETF", market: "NYSE", asset_class: "EQUITY" },
          ],
        }),
      );
      analyzeCandidateOverlap.mockResolvedValue(spyOverlap);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText(/후보 ETF 관리/));

      expect(
        await screen.findByText(/보유 중인 Vanguard S&P 500 ETF와\(과\) 같은 지수/),
      ).toBeDefined();
      expect(analyzeCandidateOverlap).toHaveBeenCalledWith([
        { ticker: "SPY", name: "SPDR S&P 500 ETF", market: "NYSE", asset_class: "EQUITY" },
      ]);
    });
  });

  describe("후보 ETF 관리 / 추천 설정 (공용 영역)", () => {
    it("shows previously saved candidate ETFs when the manager panel is expanded", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchSettings.mockResolvedValue(
        makeSettingsData({
          goal_candidate_tickers: [
            { ticker: "TLT", name: "iShares 20+ Year Treasury Bond ETF", market: "NYSE" },
          ],
        }),
      );
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText(/후보 ETF 관리/));

      expect(await screen.findByText(/TLT/)).toBeDefined();
    });

    it("adds a searched candidate and saves the merged list", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      useStockSearchMock.mockReturnValue({
        suggestions: [
          {
            ticker: "TLT",
            name: "iShares 20+ Year Treasury Bond ETF",
            market: "NYSE",
            exchange: "NASDAQ",
          },
        ],
        isSearching: false,
        search: vi.fn(),
        clearSuggestions: vi.fn(),
      });
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText(/후보 ETF 관리/));
      fireEvent.change(screen.getByPlaceholderText("추가할 ETF 종목명 또는 코드 검색"), {
        target: { value: "TLT" },
      });
      fireEvent.mouseDown(await screen.findByText("iShares 20+ Year Treasury Bond ETF"));

      fireEvent.click(await screen.findByText("저장"));

      await waitFor(() => expect(updateGoalCandidateTickers).toHaveBeenCalled());
      expect(updateGoalCandidateTickers.mock.calls[0]![0]).toEqual([
        {
          ticker: "TLT",
          name: "iShares 20+ Year Treasury Bond ETF",
          market: "NYSE",
          asset_class: "EQUITY",
        },
      ]);
    });

    it("shows the age group read-only (from birth year) instead of a second age input", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchSettings.mockResolvedValue(
        makeSettingsData({ birth_year: 1990, age_group: "THIRTIES" }),
      );
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("추천 설정"));
      expect(await screen.findByText(/1990년생/)).toBeDefined();
      expect(screen.queryByDisplayValue("선택 안 함")).toBeNull();
    });

    it("opens the recommendation-options modal and saves risk tolerance changes", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("추천 설정"));
      expect(await screen.findByText("투자성향")).toBeDefined();

      fireEvent.change(screen.getByDisplayValue("보수적 (목표치 그대로)"), {
        target: { value: "AGGRESSIVE" },
      });
      fireEvent.click(await screen.findByText("저장"));

      await waitFor(() => expect(updateGoalRecommendationOptions).toHaveBeenCalled());
      expect(updateGoalRecommendationOptions.mock.calls[0]![0]).toEqual({
        risk_tolerance: "AGGRESSIVE",
        max_weight_pct: 40,
        cagr_lookback_years: 10,
        short_term_equity_floor_pct: 80,
        age_group: null,
        bond_ceiling_pct: null,
        cash_ceiling_pct: null,
      });
    });

    it("stays visible after switching to a horizon tab", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([makeHorizonRec({ investment_horizon: "SHORT_TERM" })]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({ asset_type: "REAL_ESTATE", investment_horizon: "SHORT_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));

      expect(await screen.findByText(/후보 ETF 관리/)).toBeDefined();
      expect(screen.getByText("추천 설정")).toBeDefined();
    });
  });

  describe("기간별 탭 (단기/중기/장기)", () => {
    it("shows only the 전체 tab when no horizon has tagged accounts", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([]));
      renderWithProviders(<RecommendationCard />);

      await screen.findByText("전체");
      expect(screen.queryByText("단기")).toBeNull();
      expect(screen.queryByText("중기")).toBeNull();
      expect(screen.queryByText("장기")).toBeNull();
    });

    it("shows only the pills for horizons present in the response", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([makeHorizonRec({ investment_horizon: "SHORT_TERM" })]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({ asset_type: "REAL_ESTATE", investment_horizon: "SHORT_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      expect(await screen.findByText("단기")).toBeDefined();
      expect(screen.queryByText("중기")).toBeNull();
      expect(screen.queryByText("장기")).toBeNull();
    });

    it("renders recommended items for the selected horizon after switching tabs", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([makeHorizonRec()]));
      fetchAccounts.mockResolvedValue([
        makeAccount({ asset_type: "REAL_ESTATE", investment_horizon: "SHORT_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));

      expect(await screen.findByText(/KODEX 단기채권/)).toBeDefined();
      expect(screen.getByText("60.0%")).toBeDefined();
      expect(screen.getByText("40.0%")).toBeDefined();
    });

    it("shows expected dividend yield and volatility for the selected horizon", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({ expected_dividend_yield_pct: 3.2, expected_volatility_pct: 5.5 }),
        ]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({ asset_type: "REAL_ESTATE", investment_horizon: "SHORT_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));

      expect(await screen.findByText(/배당수익률 약 3\.2%/)).toBeDefined();
      expect(screen.getByText(/예상 변동성 연 5\.5%/)).toBeDefined();
    });

    it("shows the target (required) dividend yield for the selected horizon, distinct from expected", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({ required_dividend_yield_pct: 4.5, expected_dividend_yield_pct: 3.2 }),
        ]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({ asset_type: "REAL_ESTATE", investment_horizon: "SHORT_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));

      expect(await screen.findByText(/목표 배당수익률 연 4\.5%/)).toBeDefined();
      expect(screen.getByText(/배당수익률 약 3\.2%/)).toBeDefined();
    });

    it("switches displayed recommendation when another horizon pill is clicked", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({ investment_horizon: "SHORT_TERM" }),
          makeHorizonRec({
            investment_horizon: "LONG_TERM",
            risk_tolerance: "AGGRESSIVE",
            recommended_items: [
              {
                ticker: "QQQ",
                name: "Invesco QQQ Trust",
                market: "NASDAQ",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
          }),
        ]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({ id: "a-short", asset_type: "REAL_ESTATE", investment_horizon: "SHORT_TERM" }),
        makeAccount({ id: "a-long", asset_type: "REAL_ESTATE", investment_horizon: "LONG_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));
      await screen.findByText(/KODEX 단기채권/);
      fireEvent.click(screen.getByText("장기"));

      expect(await screen.findByText(/Invesco QQQ Trust/)).toBeDefined();
      expect(screen.queryByText(/KODEX 단기채권/)).toBeNull();
    });

    it("shows a note instead of items when the recommendation is insufficient", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({
            investment_horizon: "MID_TERM",
            recommended_items: [],
            note: "이 기간에 적합한 후보가 부족합니다 — 후보 ETF 관리에서 채권/현금성 ETF를 추가해주세요",
          }),
        ]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({ asset_type: "REAL_ESTATE", investment_horizon: "MID_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("중기"));

      expect(
        await screen.findByText(
          "이 기간에 적합한 후보가 부족합니다 — 후보 ETF 관리에서 채권/현금성 ETF를 추가해주세요",
        ),
      ).toBeDefined();
    });

    it("falls back to a 100% cash-equivalent recommendation when no bond/cash ETF is registered", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({
            recommended_items: [
              {
                ticker: "CASH_EQUIVALENT",
                name: "현금성 자산 (CMA·파킹통장 등)",
                market: "CASH",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
            includes_cash_equivalent: true,
            note: "채권/현금성 ETF 후보가 등록되어 있지 않아 현금성 자산(CMA·파킹통장 등)으로 전액 배분을 권장합니다.",
          }),
        ]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({ asset_type: "REAL_ESTATE", investment_horizon: "SHORT_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));

      expect(await screen.findByText(/현금성 자산 \(CMA·파킹통장 등\)/)).toBeDefined();
      expect(screen.getByText("100.0%")).toBeDefined();
      expect(screen.queryByText(/CASH_EQUIVALENT/)).toBeNull();
      expect(await screen.findByText(/채권\/현금성 ETF 후보가 등록되어 있지 않아/)).toBeDefined();
      expect(screen.queryByText(/에 적용/)).toBeNull();
    });

    it("shows a hint instead of an apply button when no portfolio matches the horizon tag", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([makeHorizonRec()]));
      fetchPortfolios.mockResolvedValue([makePortfolio()]);
      fetchAccounts.mockResolvedValue([
        makeAccount({ target_portfolio_id: null, investment_horizon: "SHORT_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));
      await screen.findByText(/KODEX 단기채권/);

      expect(
        await screen.findByText(/이 기간·계좌유형에 연결된 포트폴리오가 아직 없어요/),
      ).toBeDefined();
      expect(screen.queryByText(/에 적용/)).toBeNull();
    });

    it("offers a create-new-portfolio button for the active horizon even without a matching portfolio", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([makeHorizonRec()]));
      fetchAccounts.mockResolvedValue([
        makeAccount({ asset_type: "REAL_ESTATE", investment_horizon: "SHORT_TERM" }),
      ]);
      const onCreatePortfolio = vi.fn();
      renderWithProviders(<RecommendationCard onCreatePortfolio={onCreatePortfolio} />);

      fireEvent.click(await screen.findByText("단기"));
      fireEvent.click(await screen.findByText("이 비중으로 새 포트폴리오 만들기"));

      expect(onCreatePortfolio).toHaveBeenCalledWith(
        [
          { ticker: "153130", name: "KODEX 단기채권", market: "KOSPI", weight: 60 },
          { ticker: "114260", name: "KODEX 국고채3년", market: "KOSPI", weight: 40 },
        ],
        "단기 추천 포트폴리오",
        [],
      );
    });

    it("passes only the accounts tagged with the active horizon/tax type when creating a new portfolio", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([makeHorizonRec()]));
      fetchAccounts.mockResolvedValue([
        makeAccount({ id: "a-match", investment_horizon: "SHORT_TERM", tax_type: "GENERAL" }),
        makeAccount({
          id: "a-other-horizon",
          investment_horizon: "LONG_TERM",
          tax_type: "GENERAL",
        }),
        makeAccount({ id: "a-other-tax", investment_horizon: "SHORT_TERM", tax_type: "ISA" }),
        makeAccount({ id: "a-untagged" }),
      ]);
      const onCreatePortfolio = vi.fn();
      renderWithProviders(<RecommendationCard onCreatePortfolio={onCreatePortfolio} />);

      fireEvent.click(await screen.findByText("단기"));
      fireEvent.click(await screen.findByText("이 비중으로 새 포트폴리오 만들기"));

      expect(onCreatePortfolio).toHaveBeenCalledWith(expect.anything(), expect.anything(), [
        "a-match",
      ]);
    });

    it("does not offer a create-new-portfolio button for cash-equivalent recommendations with no matching CMA account", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({
            recommended_items: [
              {
                ticker: "CASH_EQUIVALENT",
                name: "현금성 자산 (CMA·파킹통장 등)",
                market: "CASH",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
            includes_cash_equivalent: true,
          }),
        ]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({ asset_type: "REAL_ESTATE", investment_horizon: "SHORT_TERM" }),
      ]);
      const onCreatePortfolio = vi.fn();
      renderWithProviders(<RecommendationCard onCreatePortfolio={onCreatePortfolio} />);

      fireEvent.click(await screen.findByText("단기"));
      await screen.findByText(/현금성 자산 \(CMA·파킹통장 등\)/);

      expect(screen.queryByText("이 비중으로 새 포트폴리오 만들기")).toBeNull();
      expect(
        await screen.findByText(/CMA\/파킹통장 계좌에.*기간 태그를 지정하면 자동 적용할 수 있어요/),
      ).toBeDefined();
    });

    it("offers apply/create controls and links the matching CMA account when one is tagged for the horizon", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({
            recommended_items: [
              {
                ticker: "CASH_EQUIVALENT",
                name: "현금성 자산 (CMA·파킹통장 등)",
                market: "CASH",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
            includes_cash_equivalent: true,
          }),
        ]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({
          id: "bank-1",
          name: "토스뱅크 파킹통장",
          asset_type: "BANK_ACCOUNT",
          investment_horizon: "SHORT_TERM",
          tax_type: "GENERAL",
        }),
      ]);
      const onCreatePortfolio = vi.fn();
      renderWithProviders(<RecommendationCard onCreatePortfolio={onCreatePortfolio} />);

      fireEvent.click(await screen.findByText("단기"));
      await screen.findByText(/현금성 자산 \(CMA·파킹통장 등\)/);

      expect(
        await screen.findByText(/현금성 자산 반영을 위해.*토스뱅크 파킹통장.*계좌가 포트폴리오에/),
      ).toBeDefined();

      fireEvent.click(await screen.findByText("이 비중으로 새 포트폴리오 만들기"));

      expect(onCreatePortfolio).toHaveBeenCalledWith(
        [
          {
            ticker: "CASH_EQUIVALENT",
            name: "현금성 자산 (CMA·파킹통장 등)",
            market: "CASH",
            weight: 100,
          },
        ],
        "단기 추천 포트폴리오",
        ["bank-1"],
      );
    });

    it("merges the matching CMA account into account_ids when applying a cash-equivalent recommendation to an account-scoped portfolio", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({
            recommended_items: [
              {
                ticker: "CASH_EQUIVALENT",
                name: "현금성 자산 (CMA·파킹통장 등)",
                market: "CASH",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
            includes_cash_equivalent: true,
          }),
        ]),
      );
      const portfolio = makePortfolio({
        id: "target-1",
        name: "단기 포트폴리오",
        account_ids: ["stock-1"],
      });
      fetchPortfolios.mockResolvedValue([portfolio]);
      fetchAccounts.mockResolvedValue([
        makeAccount({
          id: "stock-1",
          target_portfolio_id: "target-1",
          investment_horizon: "SHORT_TERM",
        }),
        makeAccount({
          id: "bank-1",
          asset_type: "BANK_ACCOUNT",
          investment_horizon: "SHORT_TERM",
          tax_type: "GENERAL",
        }),
      ]);
      updatePortfolio.mockResolvedValue({ ...portfolio, items: [] });
      const onApplied = vi.fn();

      renderWithProviders(<RecommendationCard onApplied={onApplied} />);

      fireEvent.click(await screen.findByText("단기"));
      fireEvent.click(await screen.findByText("단기 포트폴리오에 적용"));
      fireEvent.click(await screen.findByText("적용"));

      await waitFor(() => expect(updatePortfolio).toHaveBeenCalled());
      expect(updatePortfolio).toHaveBeenCalledWith("target-1", {
        target_source: "RECOMMENDATION",
        items: [
          {
            ticker: "CASH_EQUIVALENT",
            name: "현금성 자산 (CMA·파킹통장 등)",
            market: "CASH",
            weight: 100,
          },
        ],
        account_ids: ["stock-1", "bank-1"],
      });
      await waitFor(() => expect(onApplied).toHaveBeenCalledWith("target-1"));
    });

    it("does not send account_ids when applying a cash-equivalent recommendation to an all-accounts portfolio", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({
            recommended_items: [
              {
                ticker: "CASH_EQUIVALENT",
                name: "현금성 자산 (CMA·파킹통장 등)",
                market: "CASH",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
            includes_cash_equivalent: true,
          }),
        ]),
      );
      const portfolio = makePortfolio({
        id: "target-1",
        name: "단기 포트폴리오",
        account_ids: null,
      });
      fetchPortfolios.mockResolvedValue([portfolio]);
      fetchAccounts.mockResolvedValue([
        makeAccount({
          id: "stock-1",
          target_portfolio_id: "target-1",
          investment_horizon: "SHORT_TERM",
        }),
        makeAccount({
          id: "bank-1",
          asset_type: "BANK_ACCOUNT",
          investment_horizon: "SHORT_TERM",
          tax_type: "GENERAL",
        }),
      ]);
      updatePortfolio.mockResolvedValue({ ...portfolio, items: [] });

      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));
      fireEvent.click(await screen.findByText("단기 포트폴리오에 적용"));
      fireEvent.click(await screen.findByText("적용"));

      await waitFor(() => expect(updatePortfolio).toHaveBeenCalled());
      expect(updatePortfolio).toHaveBeenCalledWith("target-1", {
        target_source: "RECOMMENDATION",
        items: [
          {
            ticker: "CASH_EQUIVALENT",
            name: "현금성 자산 (CMA·파킹통장 등)",
            market: "CASH",
            weight: 100,
          },
        ],
      });
    });

    it("applies the recommendation to the portfolio inferred from matching account horizon tags", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([makeHorizonRec()]));
      const portfolio = makePortfolio({ id: "target-1", name: "단기 포트폴리오" });
      fetchPortfolios.mockResolvedValue([portfolio]);
      fetchAccounts.mockResolvedValue([
        makeAccount({ target_portfolio_id: "target-1", investment_horizon: "SHORT_TERM" }),
      ]);
      updatePortfolio.mockResolvedValue({ ...portfolio, items: [] });
      const onApplied = vi.fn();

      renderWithProviders(<RecommendationCard onApplied={onApplied} />);

      fireEvent.click(await screen.findByText("단기"));
      fireEvent.click(await screen.findByText("단기 포트폴리오에 적용"));
      fireEvent.click(await screen.findByText("적용"));

      await waitFor(() => expect(updatePortfolio).toHaveBeenCalled());
      expect(updatePortfolio).toHaveBeenCalledWith("target-1", {
        target_source: "RECOMMENDATION",
        items: [
          { ticker: "153130", name: "KODEX 단기채권", market: "KOSPI", weight: 60 },
          { ticker: "114260", name: "KODEX 국고채3년", market: "KOSPI", weight: 40 },
        ],
      });
      await waitFor(() => expect(onApplied).toHaveBeenCalledWith("target-1"));
    });

    it("does not offer an apply button when a matching portfolio's account horizons are mixed", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([makeHorizonRec()]));
      fetchPortfolios.mockResolvedValue([makePortfolio({ id: "target-1" })]);
      fetchAccounts.mockResolvedValue([
        makeAccount({
          id: "a1",
          target_portfolio_id: "target-1",
          investment_horizon: "SHORT_TERM",
        }),
        makeAccount({ id: "a2", target_portfolio_id: "target-1", investment_horizon: "LONG_TERM" }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("단기"));
      await screen.findByText(/KODEX 단기채권/);
      expect(screen.queryByText(/에 적용/)).toBeNull();
    });

    it("toasts an error and does not report success when saving a horizon recommendation fails", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(makeHorizonResponse([makeHorizonRec()]));
      fetchPortfolios.mockResolvedValue([makePortfolio({ id: "target-1" })]);
      fetchAccounts.mockResolvedValue([
        makeAccount({ target_portfolio_id: "target-1", investment_horizon: "SHORT_TERM" }),
      ]);
      updatePortfolio.mockRejectedValue(new Error("저장 실패"));
      const onApplied = vi.fn();

      renderWithProviders(<RecommendationCard onApplied={onApplied} />);

      fireEvent.click(await screen.findByText("단기"));
      fireEvent.click(await screen.findByText(/에 적용/));
      fireEvent.click(await screen.findByText("적용"));

      await waitFor(() => expect(toastMock).toHaveBeenCalled());
      expect(onApplied).not.toHaveBeenCalled();
    });

    it("splits recommendations by tax type within the same horizon and switches via the tax select", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({
            investment_horizon: "LONG_TERM",
            tax_type: "ISA",
            recommended_items: [
              {
                ticker: "069500",
                name: "KODEX 200",
                market: "KOSPI",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
          }),
          makeHorizonRec({
            investment_horizon: "LONG_TERM",
            tax_type: "OVERSEAS_DEDICATED",
            recommended_items: [
              {
                ticker: "SPY",
                name: "SPDR S&P 500 ETF",
                market: "NYSE",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
          }),
        ]),
      );
      fetchAccounts.mockResolvedValue([
        makeAccount({
          id: "a-isa",
          asset_type: "REAL_ESTATE",
          investment_horizon: "LONG_TERM",
          tax_type: "ISA",
        }),
        makeAccount({
          id: "a-overseas",
          asset_type: "REAL_ESTATE",
          investment_horizon: "LONG_TERM",
          tax_type: "OVERSEAS_DEDICATED",
        }),
      ]);
      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("장기"));

      expect(await screen.findByText(/KODEX 200/)).toBeDefined();
      // 세제유형은 4단 탭이 되지 않게 select(plans/64 S2)
      const taxSelect = screen.getByRole("combobox", { name: "계좌 유형" });
      expect(screen.getByRole("option", { name: "ISA" })).toBeDefined();
      expect(screen.getByRole("option", { name: "해외전용" })).toBeDefined();

      fireEvent.change(taxSelect, { target: { value: "OVERSEAS_DEDICATED" } });

      expect(await screen.findByText(/SPDR S&P 500 ETF/)).toBeDefined();
      expect(screen.queryByText(/KODEX 200/)).toBeNull();
    });

    it("applies to the portfolio matching both the active horizon and tax type", async () => {
      fetchOverallGoalRecommendation.mockResolvedValue(makeOverallRecommendation());
      fetchHorizonGoalRecommendations.mockResolvedValue(
        makeHorizonResponse([
          makeHorizonRec({
            investment_horizon: "LONG_TERM",
            tax_type: "ISA",
            recommended_items: [
              {
                ticker: "069500",
                name: "KODEX 200",
                market: "KOSPI",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
          }),
          makeHorizonRec({
            investment_horizon: "LONG_TERM",
            tax_type: "GENERAL",
            recommended_items: [
              {
                ticker: "005930",
                name: "삼성전자",
                market: "KOSPI",
                weight: 100,
                dividend_yield_pct: null,
              },
            ],
          }),
        ]),
      );
      fetchPortfolios.mockResolvedValue([
        makePortfolio({ id: "isa-portfolio", name: "ISA 포트폴리오" }),
        makePortfolio({ id: "general-portfolio", name: "일반 포트폴리오" }),
      ]);
      fetchAccounts.mockResolvedValue([
        makeAccount({
          id: "isa-acc",
          target_portfolio_id: "isa-portfolio",
          investment_horizon: "LONG_TERM",
          tax_type: "ISA",
        }),
        makeAccount({
          id: "general-acc",
          target_portfolio_id: "general-portfolio",
          investment_horizon: "LONG_TERM",
          tax_type: "GENERAL",
        }),
      ]);
      updatePortfolio.mockResolvedValue({});

      renderWithProviders(<RecommendationCard />);

      fireEvent.click(await screen.findByText("장기"));

      expect(await screen.findByText("일반 포트폴리오에 적용")).toBeDefined();

      fireEvent.change(screen.getByRole("combobox", { name: "계좌 유형" }), {
        target: { value: "ISA" },
      });

      expect(await screen.findByText("ISA 포트폴리오에 적용")).toBeDefined();
      expect(screen.queryByText("일반 포트폴리오에 적용")).toBeNull();
    });
  });
});
