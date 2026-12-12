import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within, fireEvent, waitFor } from "@testing-library/react";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { renderWithProviders } from "@/test/renderWithProviders";

// Mock API calls
vi.mock("@/api/rebalancing", () => ({
  fetchRebalancingHistory: vi.fn().mockResolvedValue([]),
  fetchRebalancingExecutionDetail: vi.fn().mockResolvedValue(null),
  fetchCompositeSignalStatus: vi.fn().mockResolvedValue({
    enabled: true,
    triggered: false,
    reason: null,
  }),
}));

const mockFetchRecentPlanLegs = vi.fn();
const mockCancelPlanLeg = vi.fn();
const mockApprovePlanLeg = vi.fn();
const mockRetryFxPlanLeg = vi.fn();

vi.mock("@/api/rebalancingPlan", () => ({
  fetchRecentPlanLegs: (...args: unknown[]) => mockFetchRecentPlanLegs(...args),
  cancelPlanLeg: (...args: unknown[]) => mockCancelPlanLeg(...args),
  approvePlanLeg: (...args: unknown[]) => mockApprovePlanLeg(...args),
  retryFxPlanLeg: (...args: unknown[]) => mockRetryFxPlanLeg(...args),
}));

vi.mock("@/api/marketSignals", () => ({
  fetchMarketSignal: vi.fn().mockResolvedValue(null),
}));

vi.mock("@/api/settings", () => ({
  updateCompositeSignalAlerts: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("@/hooks/useRebalancingExecution", () => ({
  isOverseasMarket: vi.fn((market: string) => ["NASDAQ", "NYSE", "AMEX", "TSX"].includes(market)),
}));

import { SideBadge, StatusBadge } from "@/components/rebalancing/RebalancingBadges";
import MarketSignalLevelBadge from "@/components/rebalancing/MarketSignalLevelBadge";
import MarketSignalBanner from "@/components/rebalancing/MarketSignalBanner";
import InflationIndicatorList from "@/components/rebalancing/InflationIndicatorList";
import { PriceCell } from "@/components/rebalancing/RebalancingPriceCell";
import {
  DiffCell,
  WeightDiffBadge,
  WeightBar,
  DividendDiffCell,
  Return10yCell,
  CagrCard,
} from "@/components/rebalancing/RebalancingCells";
import RebalancingHistoryTab from "@/components/rebalancing/RebalancingHistoryTab";
import type { MarketSignalResponse } from "@/api/marketSignals";
import type { InflationIndicatorSummary } from "@/api/economicIndicators";
import type { RebalancingItem } from "@/api/rebalancing";

// ------- SideBadge -------
describe("SideBadge", () => {
  it("renders buy badge", () => {
    render(<SideBadge isBuy={true} />);
    expect(screen.getByText("매수")).toBeDefined();
  });

  it("renders sell badge", () => {
    render(<SideBadge isBuy={false} />);
    expect(screen.getByText("매도")).toBeDefined();
  });
});

// ------- StatusBadge -------
describe("StatusBadge", () => {
  it("renders success status", () => {
    render(<StatusBadge status="SUCCESS" />);
    expect(screen.getByText("성공")).toBeDefined();
  });

  it("renders failed status", () => {
    render(<StatusBadge status="FAILED" />);
    expect(screen.getByText("실패")).toBeDefined();
  });

  it("renders skipped status", () => {
    render(<StatusBadge status="SKIPPED" />);
    expect(screen.getByText("건너뜀")).toBeDefined();
  });
});

// ------- MarketSignalLevelBadge -------
describe("MarketSignalLevelBadge", () => {
  it("renders GREEN level", () => {
    render(<MarketSignalLevelBadge level="GREEN" />);
    expect(screen.getByText("안정")).toBeDefined();
  });

  it("renders YELLOW level", () => {
    render(<MarketSignalLevelBadge level="YELLOW" />);
    expect(screen.getByText("주의")).toBeDefined();
  });

  it("renders RED level", () => {
    render(<MarketSignalLevelBadge level="RED" />);
    expect(screen.getByText("위험")).toBeDefined();
  });

  it("renders sm size", () => {
    const { container } = render(<MarketSignalLevelBadge level="GREEN" size="sm" />);
    expect(container.firstChild).toBeDefined();
  });
});

// ------- MarketSignalBanner -------
const mockSignal: MarketSignalResponse = {
  composite_level: "YELLOW",
  composite_score: 50,
  composite_score_max: 20,
  data_freshness: "LIVE",
  computed_at: "2024-01-15T00:00:00Z",
  signals: {
    vix: { value: 20.5, level: "MEDIUM", date: "2024-01-15", sub_score: 1 },
    us_rate_curve: {
      yield_curve_value: -0.5,
      yield_curve_state: "INVERTED",
      rate_cut_value: -0.5,
      rate_cut_level: "MILD_CUT_EXPECTED",
      date: "2024-01-15",
      sub_score: 1,
    },
    high_yield_spread: { value: 3.5, level: "NORMAL", date: "2024-01-15", sub_score: 0 },
    dollar_index: {
      value: 104.0,
      ma20: 103.0,
      deviation_pct: 0.97,
      level: "NORMAL",
      date: "2024-01-15",
      sub_score: 0,
    },
    exchange_rate: {
      value: 1380.0,
      ma20: 1370.0,
      deviation_pct: 0.73,
      level: "NORMAL",
      date: "2024-01-15",
      sub_score: 0,
    },
    oil_price: {
      value: 78.0,
      ma20: 76.0,
      deviation_pct: 2.6,
      level: "NORMAL",
      date: "2024-01-15",
      sub_score: 0,
    },
    inflation: {
      cpi_yoy_pct: 3.0,
      cpi_level: "NORMAL",
      pce_yoy_pct: 2.8,
      pce_level: "NORMAL",
      date: "2024-01-15",
      sub_score: 0,
    },
    employment: {
      value: 4.0,
      trailing_12mo_low: 3.8,
      rise_from_low_pp: 0.2,
      level: "NORMAL",
      date: "2024-01-15",
      sub_score: 0,
    },
  },
};

describe("MarketSignalBanner", () => {
  const renderBanner = (signal = mockSignal) =>
    renderWithProviders(
      <MemoryRouter>
        <MarketSignalBanner signal={signal} />
      </MemoryRouter>,
    );
  /** 상세는 기본 접힘(plans/64 S4) — 상세 내용을 보는 테스트는 먼저 펼친다 */
  const openDetail = () => fireEvent.click(screen.getByLabelText("시장 신호 상세 보기"));

  it("비GREEN이어도 상세는 기본 접힘 — 배지와 한 줄 요약만 (plans/64 S4)", () => {
    renderBanner();
    expect(screen.getByText(/분할 집행 권장/)).toBeDefined();
    expect(screen.getByLabelText("시장 신호 상세 보기")).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("VIX")).toBeNull();
  });

  it("renders signal banner with label", () => {
    renderBanner();
    expect(screen.getByText("시장 상황")).toBeDefined();
  });

  it("자동 실행 판단 등급이 표시 등급과 다를 때만 안내한다 (plans/63 P1-5)", () => {
    const { unmount } = renderBanner({ ...mockSignal, confirmed_level: "GREEN" });
    expect(screen.getByText(/자동 실행 판단 기준은 아직/)).toBeDefined();
    unmount();
    renderBanner({ ...mockSignal, confirmed_level: mockSignal.composite_level });
    expect(screen.queryByText(/자동 실행 판단 기준은 아직/)).toBeNull();
  });

  it("펼치면 확정 등급 안내를 상세 한 곳에서만 보여준다 (plans/145 PR2)", () => {
    renderBanner({ ...mockSignal, confirmed_level: "GREEN" });
    openDetail();
    expect(screen.queryByText(/자동 실행 판단 기준은 아직/)).toBeNull();
    expect(screen.getByText("자동 실행·전술 판단 기준(확정)")).toBeDefined();
  });

  it("shows short implication text for YELLOW", () => {
    renderBanner();
    expect(screen.getByText(/분할 집행 권장/)).toBeDefined();
  });

  it("shows detail link to market page", () => {
    renderBanner();
    const link = screen.getByLabelText("시장 신호 상세 보기");
    expect(link).toBeDefined();
  });

  it("shows stale data freshness inline", () => {
    renderBanner({ ...mockSignal, data_freshness: "STALE" as const });
    expect(screen.getByText(/데이터 조회 불가/)).toBeDefined();
  });

  it("shows partial data freshness inline", () => {
    renderBanner({ ...mockSignal, data_freshness: "PARTIAL" as const });
    expect(screen.getByText(/일부 데이터 없음/)).toBeDefined();
  });

  it("inflation prop이 있으면 상세 영역에 물가 지표를 함께 보여준다 (별도 카드 병합)", () => {
    renderWithProviders(
      <MemoryRouter>
        <MarketSignalBanner signal={mockSignal} inflation={mockInflationSummary} />
      </MemoryRouter>,
    );
    openDetail();
    expect(screen.getByText("물가 지표 (미국)")).toBeDefined();
    expect(screen.getByText("미국 CPI")).toBeDefined();
  });

  it("onOpenTactical이 있을 때만 상세 영역에 전술 탭 이동 안내를 보여준다", () => {
    const onOpenTactical = vi.fn();
    const { unmount } = renderBanner();
    openDetail();
    expect(screen.queryByText(/비중 조정 › 전술/)).toBeNull();
    unmount();
    renderWithProviders(
      <MemoryRouter>
        <MarketSignalBanner signal={mockSignal} onOpenTactical={onOpenTactical} />
      </MemoryRouter>,
    );
    openDetail();
    fireEvent.click(screen.getByText(/비중 조정 › 전술/));
    expect(onOpenTactical).toHaveBeenCalledTimes(1);
  });

  it("technicals가 있으면 상세 영역에 차트 추세 섹션을 보여준다 (plans/82)", () => {
    const { unmount } = renderBanner();
    openDetail();
    expect(screen.queryByText("차트 추세 (나스닥·S&P500·다우)")).toBeNull();
    unmount();
    renderWithProviders(
      <MemoryRouter>
        <MarketSignalBanner
          signal={mockSignal}
          technicals={{
            QQQ: {
              close: 700,
              sma50: 690,
              sma200: 650,
              rsi14: 55,
              macd_hist: 1.2,
              drawdown_pct: -3,
              trend: "UP",
            },
          }}
        />
      </MemoryRouter>,
    );
    openDetail();
    expect(screen.getByText("차트 추세 (나스닥·S&P500·다우)")).toBeDefined();
    expect(screen.getByText("(QQQ)")).toBeDefined();
  });

  it("종합 판단이 있으면 헤더 문구를 바꾸고 상세에 근거를 보여준다 (plans/137)", () => {
    renderWithProviders(
      <MemoryRouter>
        <MarketSignalBanner
          signal={mockSignal}
          technicals={{ QQQ: { close: 700, sma50: 690, sma200: 650, trend: "UP" } as never }}
          outlook={{
            verdict: "CAUTION",
            label: "경계",
            action: "매수 속도를 늦추고 나눠서 진행하세요",
            macro_level: "YELLOW",
            trend_breadth: "MIXED",
            trend_up_count: 1,
            trend_known_count: 3,
            trends: { QQQ: "UP", SPY: "NEUTRAL", DIA: "DOWN" },
            deepest_drawdown_pct: -8,
            reasons: ["매크로 위험 주의 (9/27)", "추세 상승 1/3"],
          }}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("종합 경계")).toBeDefined();
    expect(screen.getByText("매수 속도를 늦추고 나눠서 진행하세요")).toBeDefined();
    openDetail();
    expect(screen.getByText("추세 상승 1/3")).toBeDefined();
    // 펼쳐도 종합 등급·행동 문구를 근거 영역에서 반복하지 않는다(plans/145 PR2)
    expect(screen.getAllByText("종합 경계")).toHaveLength(1);
    expect(screen.getAllByText("매수 속도를 늦추고 나눠서 진행하세요")).toHaveLength(1);
  });

  it("판단 보류면 기존 등급 문구를 쓴다 (plans/137)", () => {
    renderWithProviders(
      <MemoryRouter>
        <MarketSignalBanner
          signal={mockSignal}
          outlook={{
            verdict: "UNKNOWN",
            label: "판단 보류",
            action: "시장 데이터를 받지 못했어요",
            macro_level: null,
            trend_breadth: null,
            trend_up_count: 0,
            trend_known_count: 0,
            trends: {},
            deepest_drawdown_pct: null,
            reasons: [],
          }}
        />
      </MemoryRouter>,
    );
    expect(screen.queryByText("종합 판단 보류")).toBeNull();
  });

  it("상세 영역에 자동 실행·전술 판단 기준(확정) 등급을 항상 보여준다 (plans/82)", () => {
    renderBanner({ ...mockSignal, confirmed_level: mockSignal.composite_level });
    openDetail();
    expect(screen.getByText("자동 실행·전술 판단 기준(확정)")).toBeDefined();
  });

  it("shows the on/off state text for the composite signal alert", async () => {
    renderBanner();
    expect(await screen.findByText("받는 중")).toBeDefined();
  });

  it("shows a labeled link to the settings page to change the alert (read-only here)", async () => {
    renderBanner();
    const link = await screen.findByRole("link", { name: "시장 위험 신호 알림 설정" });
    expect(link.getAttribute("href")).toBe("/settings/notifications?atab=시장 신호 알림");
  });

  it("labels the alert status row", async () => {
    renderBanner();
    expect(await screen.findByText("시장 위험 신호 알림")).toBeDefined();
  });

  it("auto-expands the macro tier and shows the exchange rate signal row when a macro signal is elevated", () => {
    // mockSignal.signals.us_rate_curve.sub_score is 1, so the macro group defaults open
    renderBanner();
    openDetail();
    expect(screen.getByText("원/달러 환율")).toBeDefined();
    expect(screen.getByText(/₩1380/)).toBeDefined();
  });

  it("keeps the core tier (VIX/high-yield/employment) visible once the detail is open", () => {
    renderBanner();
    openDetail();
    expect(screen.getByText("VIX")).toBeDefined();
    expect(screen.getByText("하이일드 스프레드")).toBeDefined();
    expect(screen.getByText("고용")).toBeDefined();
  });

  it("collapses the macro tier by default when no macro signal is elevated", () => {
    const allCalm: MarketSignalResponse = {
      ...mockSignal,
      signals: {
        ...mockSignal.signals,
        us_rate_curve: { ...mockSignal.signals.us_rate_curve!, sub_score: 0 },
      },
    };
    renderBanner(allCalm);
    openDetail();
    expect(screen.queryByText("원/달러 환율")).toBeNull();
    expect(screen.getByText(/지표 5개 더보기/)).toBeDefined();
  });

  it("expands the macro tier when the 더보기 toggle is clicked", () => {
    const allCalm: MarketSignalResponse = {
      ...mockSignal,
      signals: {
        ...mockSignal.signals,
        us_rate_curve: { ...mockSignal.signals.us_rate_curve!, sub_score: 0 },
      },
    };
    renderBanner(allCalm);
    openDetail();
    fireEvent.click(screen.getByText(/지표 5개 더보기/));
    expect(screen.getByText("원/달러 환율")).toBeDefined();
  });
});

// ------- InflationIndicatorList -------
const mockInflationSummary: InflationIndicatorSummary[] = [
  {
    code: "CPI_US",
    name: "미국 CPI",
    latest_value: 306.0,
    latest_date: "2025-01-01",
    mom_change_pct: 0.16,
    yoy_change_pct: 2.0,
    next_release_date: "2025-02-13",
  },
  {
    code: "CORE_CPI_US",
    name: "미국 Core CPI",
    latest_value: 312.0,
    latest_date: "2025-01-01",
    mom_change_pct: 0.2,
    yoy_change_pct: null,
    next_release_date: null,
  },
];

describe("InflationIndicatorList", () => {
  it("renders the section title", () => {
    render(<InflationIndicatorList data={mockInflationSummary} />);
    expect(screen.getByText("물가 지표 (미국)")).toBeDefined();
  });

  it("renders each indicator name and YoY change", () => {
    render(<InflationIndicatorList data={mockInflationSummary} />);
    expect(screen.getByText("미국 CPI")).toBeDefined();
    expect(screen.getByText("+2.0% (전년比)")).toBeDefined();
  });

  it("shows next release date when available", () => {
    render(<InflationIndicatorList data={mockInflationSummary} />);
    expect(screen.getByText("2월 13일 발표 예정")).toBeDefined();
  });

  it("falls back to a placeholder when release date is unknown", () => {
    render(<InflationIndicatorList data={mockInflationSummary} />);
    expect(screen.getByText("발표일 미정")).toBeDefined();
  });

  it("shows a placeholder dash when yoy change is null", () => {
    render(<InflationIndicatorList data={mockInflationSummary} />);
    expect(screen.getByText("— (전년比)")).toBeDefined();
  });

  it("renders nothing when data is empty", () => {
    const { container } = render(<InflationIndicatorList data={[]} />);
    expect(container.firstChild).toBeNull();
  });
});

// ------- PriceCell -------
describe("PriceCell", () => {
  it("renders loading state", () => {
    render(
      <PriceCell
        ticker="AAPL"
        market="NASDAQ"
        priceState="loading"
        livePricesKrw={{}}
        livePricesUsd={{}}
      />,
    );
    expect(screen.getByText("조회 중")).toBeDefined();
  });

  it("renders Korean price", () => {
    render(
      <PriceCell
        ticker="005930"
        market="KOSPI"
        priceState="loaded"
        livePricesKrw={{ "005930": 75000 }}
        livePricesUsd={{}}
      />,
    );
    expect(screen.getByText(/75,000/)).toBeDefined();
  });

  it("renders USD + KRW for overseas", () => {
    render(
      <PriceCell
        ticker="AAPL"
        market="NASDAQ"
        priceState="loaded"
        livePricesKrw={{ AAPL: 170000 }}
        livePricesUsd={{ AAPL: 125.5 }}
      />,
    );
    expect(screen.getByText(/125\.50/)).toBeDefined();
  });

  it("renders dash when no price", () => {
    render(
      <PriceCell
        ticker="AAPL"
        market="NASDAQ"
        priceState="loaded"
        livePricesKrw={{}}
        livePricesUsd={{}}
      />,
    );
    expect(screen.getByText("—")).toBeDefined();
  });
});

// ------- RebalancingCells -------
describe("DiffCell", () => {
  it("renders positive diff", () => {
    const { container } = render(<DiffCell diff={500000} />);
    // fmtKrw formats to Korean units (만원 etc)
    expect(container.textContent).toContain("+");
  });

  it("renders negative diff", () => {
    const { container } = render(<DiffCell diff={-300000} />);
    expect(container.textContent?.length).toBeGreaterThan(0);
  });

  it("renders zero diff", () => {
    render(<DiffCell diff={0} />);
    expect(screen.getByText("-")).toBeDefined();
  });
});

describe("WeightDiffBadge", () => {
  it("renders positive weight diff", () => {
    render(<WeightDiffBadge diff={5.5} />);
    expect(screen.getByText(/▲.*5\.5%/)).toBeDefined();
  });

  it("renders negative weight diff", () => {
    render(<WeightDiffBadge diff={-3.2} />);
    expect(screen.getByText(/▼.*3\.2%/)).toBeDefined();
  });

  it("renders zero diff", () => {
    render(<WeightDiffBadge diff={0.05} />);
    expect(screen.getByText("±0%")).toBeDefined();
  });
});

describe("WeightBar", () => {
  it("renders weight bar", () => {
    const { container } = render(<WeightBar current={30} target={40} />);
    expect(container.querySelector(".rounded-full")).toBeDefined();
  });
});

const mockRebalancingItem: RebalancingItem = {
  ticker: "AAPL",
  name: "Apple Inc.",
  market: "NASDAQ",
  current_weight_pct: 15,
  target_weight_pct: 20,
  weight_diff_pct: 5,
  current_value_krw: 1500000,
  target_value_krw: 2000000,
  diff_krw: 500000,
  shares_to_trade: 3,
  current_price_krw: 170000,
  annual_dividend_current_krw: 50000,
  annual_dividend_target_krw: 65000,
  annual_dividend_diff_krw: 15000,
  cagr_10y_pct: 12.5,
  return_10y_pct: 224.0,
  actual_years_10y: 10,
};

describe("DividendDiffCell", () => {
  it("renders positive diff", () => {
    render(<DividendDiffCell diff={15000} />);
    expect(screen.getByText(/\+/)).toBeDefined();
  });

  it("renders zero diff", () => {
    render(<DividendDiffCell diff={0} />);
    expect(screen.getByText("-")).toBeDefined();
  });
});

describe("Return10yCell", () => {
  it("renders return data", () => {
    render(<Return10yCell item={mockRebalancingItem} />);
    expect(screen.getByText(/12\.5%/)).toBeDefined();
  });

  it("1년 미만 종목은 연환산 없이 누적 수익률만 보여준다", () => {
    render(
      <Return10yCell
        item={{
          ...mockRebalancingItem,
          cagr_10y_pct: null,
          return_10y_pct: 10,
          actual_years_10y: 0.3,
        }}
      />,
    );
    expect(screen.getByText("+10.0%")).toBeDefined();
    expect(screen.getByText("누적 · 1년 미만")).toBeDefined();
    expect(screen.queryByText(/yr/)).toBeNull();
  });

  it("renders null cagr", () => {
    render(
      <Return10yCell item={{ ...mockRebalancingItem, cagr_10y_pct: null, return_10y_pct: null }} />,
    );
    expect(screen.getByText("—")).toBeDefined();
  });
});

describe("CagrCard", () => {
  it("renders cagr card", () => {
    render(<CagrCard label="포트폴리오" cagr={8.5} />);
    expect(screen.getByText("포트폴리오")).toBeDefined();
    expect(screen.getByText(/8\.5%/)).toBeDefined();
  });

  it("renders null cagr as nothing", () => {
    const { container } = render(<CagrCard label="포트폴리오" cagr={null} />);
    expect(container.firstChild).toBeNull();
  });
});

// ------- RebalancingHistoryTab -------
describe("RebalancingHistoryTab", () => {
  beforeEach(() => {
    mockFetchRecentPlanLegs.mockReset();
    mockCancelPlanLeg.mockReset();
    mockApprovePlanLeg.mockReset();
  });

  it("renders without crash", () => {
    mockFetchRecentPlanLegs.mockResolvedValue([]);
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );
    // Shows loading or empty state
    expect(document.body).toBeDefined();
  });

  const buyLeg = {
    plan_id: "plan-1",
    leg_id: "leg-1",
    portfolio_id: "portfolio-1",
    portfolio_name: "성장 포트폴리오",
    account_id: "account-1",
    account_name: "증권계좌",
    side: "BUY" as const,
    status: "PENDING" as const,
    deadline_at: new Date(Date.now() + 10 * 60_000).toISOString(),
    decided_at: null,
    execution_id: null,
    error_message: null,
    actionable: true,
    partially_executed: false,
    items: [
      {
        ticker: "005930",
        name: "삼성전자",
        market: "KOSPI",
        quantity: 5,
        account_id: "account-1",
        order_type: "MARKET" as const,
        limit_price: null,
        reference_price: 70000,
      },
    ],
  };

  it("2단계 실행 기록은 'TWO_PHASE' 대신 한국어 전략 라벨을 보여준다 (plans/90 B4)", async () => {
    const { fetchRebalancingHistory } = await import("@/api/rebalancing");
    vi.mocked(fetchRebalancingHistory).mockResolvedValueOnce([
      {
        id: "e1",
        portfolio_id: "p1",
        triggered_by: "MANUAL",
        strategy: "TWO_PHASE",
        total_success: 2,
        total_fail: 0,
        total_skipped: 0,
        executed_at: "2026-10-29T01:00:00Z",
      },
    ]);
    mockFetchRecentPlanLegs.mockResolvedValue([]);
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    expect(await screen.findByText("2단계 매수·매도")).toBeDefined();
    expect(screen.queryByText("TWO_PHASE")).toBeNull();
  });

  it("직접 주문 행은 주문 한 줄 요약을 보이고, 유형을 고르면 그 유형만 다시 받는다 (plans/212 D2)", async () => {
    const { fetchRebalancingHistory } = await import("@/api/rebalancing");
    vi.mocked(fetchRebalancingHistory).mockResolvedValue([
      {
        id: "d1",
        portfolio_id: null,
        triggered_by: "DIRECT",
        strategy: "FULL",
        total_success: 1,
        total_fail: 0,
        total_skipped: 0,
        executed_at: "2026-12-09T01:00:00Z",
        direct_order: { ticker: "AAPL", name: "Apple", action: "BUY", quantity: 3 },
      },
    ]);
    mockFetchRecentPlanLegs.mockResolvedValue([]);
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Apple 매수 3주")).toBeDefined();
    const group = screen.getByRole("group", { name: "실행 이력 유형" });
    vi.mocked(fetchRebalancingHistory).mockResolvedValue([]);
    fireEvent.click(within(group).getByRole("button", { name: "자동" }));

    await waitFor(() => expect(fetchRebalancingHistory).toHaveBeenLastCalledWith(50, 0, "AUTO"));
    expect(await screen.findByText("이 유형의 실행 이력이 없습니다.")).toBeDefined();
    // 필터는 남아 있어 다른 유형으로 돌아갈 수 있다
    expect(screen.getByRole("group", { name: "실행 이력 유형" })).toBeDefined();
  });

  it("실행 완료 leg는 영문 상태 코드 대신 한글 라벨을 보여준다", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([
      { ...buyLeg, status: "EXECUTED" as const, actionable: false },
    ]);
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    expect(await screen.findByText("실행됨")).toBeDefined();
    expect(screen.queryByText("EXECUTED")).toBeNull();
  });

  it("대기 플랜은 전부, 종료된 플랜은 5개만 보이고 나머지는 더 보기로 (docs/plans/67)", async () => {
    const closed = Array.from({ length: 7 }, (_, i) => ({
      ...buyLeg,
      leg_id: `closed-${i}`,
      status: "EXECUTED" as const,
      actionable: false,
    }));
    mockFetchRecentPlanLegs.mockResolvedValue([{ ...buyLeg, leg_id: "pending-1" }, ...closed]);
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    expect(await screen.findAllByText("실행됨")).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: "종료된 플랜 2개 더 보기" }));
    expect(screen.getAllByText("실행됨")).toHaveLength(7);
  });

  it("marks a failed leg as partially executed when its sibling leg was filled", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([
      { ...buyLeg, status: "FAILED" as const, actionable: false, partially_executed: true },
    ]);
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    expect(await screen.findByText("일부 실행")).toBeDefined();
    expect(screen.getByText(/같은 계획의 매도 주문은 이미 체결됐어요/)).toBeDefined();
    expect(screen.queryByText("지금 매수 실행")).toBeNull();
  });

  it("does not show the partial badge for a normal pending leg", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([buyLeg]);
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    await screen.findByText("매수 대기");
    expect(screen.queryByText("일부 실행")).toBeNull();
  });

  it("expands a pending plan row to show item detail", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([buyLeg]);
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    const toggle = await screen.findByText("매수 대기");
    expect(screen.queryByText("70,000원")).toBeNull();

    fireEvent.click(toggle);

    expect(await screen.findAllByText(/삼성전자/)).not.toHaveLength(0);
    expect(await screen.findAllByText("70,000원")).not.toHaveLength(0);
  });

  it("shows a confirm modal before executing a pending buy leg, then calls approvePlanLeg", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([buyLeg]);
    mockApprovePlanLeg.mockResolvedValue({
      status: "EXECUTED",
      message: "매수 주문이 실행되었습니다",
    });
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    const executeButton = await screen.findByText("지금 매수 실행");
    fireEvent.click(executeButton);

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/매수 1건을 실행하시겠습니까/)).toBeDefined();
    expect(mockApprovePlanLeg).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByText("실행"));

    await waitFor(() => expect(mockApprovePlanLeg).toHaveBeenCalledWith("plan-1", "leg-1"));
  });

  it("키움 승인이 로컬 실행 대기(SCHEDULED)로 기록되면 성공 토스트로 안내한다 (plans/174 A)", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([buyLeg]);
    mockApprovePlanLeg.mockResolvedValue({
      status: "SCHEDULED",
      message: "승인했어요. 키움 주문은 로컬 PC 서버가 장중에 실행해요",
    });
    const toasts: { message: string; type: string }[] = [];
    const onToast = (e: Event) => toasts.push((e as CustomEvent).detail);
    window.addEventListener("growlio:toast", onToast);
    try {
      renderWithProviders(
        <MemoryRouter>
          <RebalancingHistoryTab />
        </MemoryRouter>,
      );
      fireEvent.click(await screen.findByText("지금 매수 실행"));
      fireEvent.click(within(await screen.findByRole("dialog")).getByText("실행"));
      await waitFor(() => expect(toasts).toHaveLength(1));
      expect(toasts[0]?.type).toBe("success");
    } finally {
      window.removeEventListener("growlio:toast", onToast);
    }
  });

  const fxLeg = {
    ...buyLeg,
    leg_id: "leg-fx",
    status: "WAITING_FX" as const,
    actionable: false,
    required_usd: 350,
    available_usd: 12.5,
    fx_retry_until: "2026-11-17T21:00:00Z",
    items: [{ ...buyLeg.items[0]!, ticker: "VOO", name: "VOO", market: "NYSE" }],
  };

  it("환전 대기 leg는 필요/보유 달러를 보여주고 '다시 매수'로 retryFxPlanLeg를 호출한다 (plans/120)", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([fxLeg]);
    mockRetryFxPlanLeg.mockResolvedValue({
      status: "STILL_SHORT",
      message: "달러가 아직 부족합니다",
    });
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    expect(await screen.findAllByText("환전 대기")).not.toHaveLength(0);
    // 공용 fmtUsd 표기(plans/156 B5) — 다른 화면과 같은 "$350"·"$12.5"
    expect(screen.getByText(/필요 \$350 · 보유 \$12\.5\)/)).toBeDefined();
    expect(screen.queryByText("지금 매수 실행")).toBeNull();

    fireEvent.click(screen.getByText("환전했어요, 다시 매수"));
    // 미국장 중이면 바로 실거래 주문이 나간다 — 확인을 거친다(plans/122 C5)
    expect(mockRetryFxPlanLeg).not.toHaveBeenCalled();
    const confirmButtons = await screen.findAllByRole("button", { name: "다시 매수" });
    fireEvent.click(confirmButtons[confirmButtons.length - 1]!);
    await waitFor(() => expect(mockRetryFxPlanLeg).toHaveBeenCalledWith("plan-1", "leg-fx"));
  });

  it("환전 대기 leg도 '이번 회차 건너뛰기'로 취소할 수 있다", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([fxLeg]);
    mockCancelPlanLeg.mockResolvedValue({ status: "CANCELED", message: "취소" });
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByText("이번 회차 건너뛰기"));
    const confirmButtons = await screen.findAllByRole("button", { name: "매수 취소" });
    fireEvent.click(confirmButtons[confirmButtons.length - 1]!);
    await waitFor(() => expect(mockCancelPlanLeg).toHaveBeenCalledWith("plan-1", "leg-fx"));
  });

  it("환전 대기 만료 사유 코드는 문장으로 보여준다", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([
      {
        ...buyLeg,
        status: "EXPIRED" as const,
        actionable: false,
        error_message: "fx_wait_expired",
      },
    ]);
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/환전 대기 기한이 지나/)).toBeDefined();
  });

  it("cancels a pending buy leg only after confirming", async () => {
    mockFetchRecentPlanLegs.mockResolvedValue([buyLeg]);
    mockCancelPlanLeg.mockResolvedValue({
      status: "CANCELED",
      message: "매수 대기가 취소되었습니다",
    });
    renderWithProviders(
      <MemoryRouter>
        <RebalancingHistoryTab />
      </MemoryRouter>,
    );

    const cancelButton = await screen.findByText("매수 취소");
    fireEvent.click(cancelButton);

    // 실자금 계획 취소는 확인 모달을 거친다 — 모달이 뜨기만 해서는 호출되지 않는다
    expect(await screen.findByRole("dialog")).toBeDefined();
    expect(mockCancelPlanLeg).not.toHaveBeenCalled();
    const confirmButtons = screen.getAllByRole("button", { name: "매수 취소" });
    fireEvent.click(confirmButtons[confirmButtons.length - 1]!);
    await waitFor(() => expect(mockCancelPlanLeg).toHaveBeenCalledWith("plan-1", "leg-1"));
  });
});
