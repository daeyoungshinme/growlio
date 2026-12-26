import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import React from "react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

// mocks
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

vi.mock("@/api/rebalancingPlan", () => ({
  fetchRecentPlanLegs: vi.fn().mockResolvedValue([]),
}));
vi.mock("@/api/settings", () => ({
  fetchSettings: vi.fn(),
  updateGoalSettings: vi.fn(),
  updateGoalRecommendationOptions: vi.fn(),
}));

vi.mock("@/api/invest", () => ({
  fetchDCAAnalysis: vi.fn(),
  fetchFxPlan: vi.fn(() => new Promise(() => {})),
}));

// AutoInvestStatusBanner("정기 적립식 자동매수" 상태 배너)가 적립 계획 탭에서 이 두 API를 조회한다 —
// 위 @/api/client 목의 api.get은 URL과 무관하게 동일 객체를 반환하므로, 배열을 기대하는
// fetchPortfolios/fetchRebalancingAlerts만 override하고 나머지 export(GoalSettingWizard 등이
// 쓰는 fetchPortfolioOverviewLite 등)는 실제 모듈 그대로 둔다.
vi.mock("@/api/portfolios", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/portfolios")>();
  return { ...actual, fetchPortfolios: vi.fn().mockResolvedValue([]) };
});
vi.mock("@/api/alerts", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/alerts")>();
  return { ...actual, fetchRebalancingAlerts: vi.fn().mockResolvedValue([]) };
});

vi.mock("@/utils/queryInvalidation", () => ({
  invalidateDcaData: vi.fn().mockResolvedValue(undefined),
  invalidateGoalRecommendationData: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("@/utils/toast", () => ({
  toast: vi.fn(),
}));

// Heavy subcomponents
vi.mock("../components/invest/DCAProjectionChart", () => ({
  default: () => <div data-testid="dca-chart">DCAProjectionChart</div>,
}));
vi.mock("@/components/invest/GoalTimelineCard", () => ({
  default: () => <div data-testid="goal-timeline">GoalTimelineCard</div>,
}));
vi.mock("@/components/invest/AchievementSection", () => ({
  default: () => <div data-testid="achievement-section">AchievementSection</div>,
}));
vi.mock("../components/invest/ScenarioCompareCard", () => ({
  default: () => <div data-testid="scenario-compare">ScenarioCompareCard</div>,
}));
vi.mock("../components/invest/FxPlanCard", () => ({
  default: () => <div data-testid="fx-plan">FxPlanCard</div>,
}));
vi.mock("@/components/ErrorBoundary", () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/components/common/SkeletonCard", () => ({
  default: () => <div data-testid="skeleton-card" />,
}));
vi.mock("@/components/common/FormInput", () => ({
  default: ({
    label,
    value,
    onChange,
    placeholder,
    preview,
  }: {
    label: string;
    value: string;
    onChange: React.ChangeEventHandler<HTMLInputElement>;
    placeholder?: string;
    preview?: string;
  }) => (
    <div>
      <label htmlFor={label}>{label}</label>
      <input id={label} value={value} onChange={onChange} placeholder={placeholder} />
      {preview && <p>{preview}</p>}
    </div>
  ),
}));
vi.mock("@/components/common/ConfirmModal", () => ({
  default: ({
    onConfirm,
    onCancel,
    message,
  }: {
    onConfirm: () => void;
    onCancel: () => void;
    message: string;
  }) => (
    <div data-testid="confirm-modal">
      <p>{message}</p>
      <button onClick={onConfirm}>닫기</button>
      <button onClick={onCancel}>계속 편집</button>
    </div>
  ),
}));

import InvestPlanPage from "@/pages/InvestPlanPage";
import { api } from "@/api/client";
import { fetchSettings, updateGoalSettings } from "@/api/settings";
import { fetchDCAAnalysis, fetchFxPlan } from "@/api/invest";
import { toast } from "@/utils/toast";

const mockConfiguredData = {
  is_configured: true,
  settings: {
    monthly_deposit_amount: 500000,
    goal_annual_return_pct: 8,
    goal_amount: 500000000,
    goal_start_date: "2024-01-01",
    goal_initial_amount: 100000000,
  },
  projection_months: [],
  goal_timeline: null,
  yearly_achievements: [],
};

const mockUnconfiguredData = {
  is_configured: false,
  settings: {
    monthly_deposit_amount: null,
    goal_annual_return_pct: null,
    goal_amount: null,
    goal_start_date: null,
    goal_initial_amount: null,
  },
  projection_months: [],
  goal_timeline: null,
  yearly_achievements: [],
};

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location-search">{location.search}</div>;
}

function renderPage(initialEntry = "/invest-plan") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <InvestPlanPage />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("InvestPlanPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.get).mockResolvedValue({
      data: { annual_deposit_goal: null, retirement_target_year: null },
    });
    vi.mocked(fetchSettings).mockResolvedValue({
      annual_deposit_goal: null,
      retirement_target_year: null,
    } as never);
  });

  it("shows loading state", async () => {
    vi.mocked(fetchDCAAnalysis).mockReturnValue(new Promise(() => {}));
    const { container } = renderPage();
    await waitFor(() => {
      expect(container.querySelectorAll('[data-testid="skeleton-card"]').length).toBeGreaterThan(0);
    });
  });

  it("shows error state with retry button when fetch fails and data is null", async () => {
    vi.mocked(fetchDCAAnalysis).mockRejectedValue(new Error("failed"));
    renderPage();
    await waitFor(() => {
      expect(screen.getByText("데이터를 불러오지 못했습니다.")).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });

  it("적립 분석이 실패해도 낙폭 추매 카드는 보인다 — 알림 링크(#dip-buy) 진입이 실패 화면에 막히지 않게(plans/152 C2)", async () => {
    vi.mocked(fetchDCAAnalysis).mockRejectedValue(new Error("failed"));
    renderPage();
    expect(await screen.findByText("데이터를 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.getByText("낙폭 추매 안내")).toBeInTheDocument();
  });

  it("환전 탭은 적립 분석이 실패해도 환전 계획을 그리고 기본 계획 요청을 바로 보낸다(plans/149)", async () => {
    vi.mocked(fetchDCAAnalysis).mockRejectedValue(new Error("failed"));
    renderPage("/invest-plan?tab=환전");
    expect(await screen.findByTestId("fx-plan")).toBeInTheDocument();
    expect(screen.getByText("달러 환전 계획")).toBeInTheDocument();
    expect(screen.queryByText("데이터를 불러오지 못했습니다.")).toBeNull();
    await waitFor(() => expect(fetchFxPlan).toHaveBeenCalledWith(3, null));
  });

  it("적립 계획 탭에는 환전 계획이 없다", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage("/invest-plan?tab=적립 계획");
    expect(await screen.findByText("낙폭 추매 안내")).toBeInTheDocument();
    expect(screen.queryByText("달러 환전 계획")).toBeNull();
    expect(screen.queryByTestId("fx-plan")).toBeNull();
    expect(fetchFxPlan).not.toHaveBeenCalled();
  });

  it("옛 환전 계획 링크(?tab=적립 계획#fx-plan)는 환전 탭으로 연다(plans/149)", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage("/invest-plan?tab=적립 계획#fx-plan");
    expect(await screen.findByTestId("fx-plan")).toBeInTheDocument();
    expect(screen.queryByText("낙폭 추매 안내")).toBeNull();
  });

  it("renders main page when data is configured", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정")).toBeInTheDocument();
    });
    expect(screen.getByTestId("dca-chart")).toBeInTheDocument();
    expect(screen.getByTestId("goal-timeline")).toBeInTheDocument();
  });

  it("시뮬레이터는 없고, 목표 시나리오는 접힌 카드로 펼치면 렌더링된다(plans/267)", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정")).toBeInTheDocument();
    });
    expect(screen.queryByText("절약 복리 시뮬레이터")).not.toBeInTheDocument();
    expect(screen.queryByTestId("scenario-compare")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /목표 시나리오/ }));
    expect(await screen.findByTestId("scenario-compare")).toBeInTheDocument();
  });

  it("shows 미설정 for unconfigured fields", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockUnconfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정")).toBeInTheDocument();
    });
    const notSet = screen.getAllByText("미설정");
    expect(notSet.length).toBeGreaterThan(0);
  });

  it("shows warning banner when not configured", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockUnconfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByText(/월 적립액, 목표 수익률/)).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "지금 설정하기" })).toBeInTheDocument();
  });

  it("does NOT show warning banner when configured", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정")).toBeInTheDocument();
    });
    expect(screen.queryByText(/월 적립액, 목표 수익률/)).not.toBeInTheDocument();
  });

  it("설정 요약은 핵심 4칸만 — 시작일·시작 자산·은퇴 시점은 편집 모달에서만(plans/267 B2)", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByText("8%")).toBeInTheDocument();
    });
    expect(screen.queryByText("2024-01-01")).not.toBeInTheDocument();
    expect(screen.queryByText("투자 시작일")).not.toBeInTheDocument();
    expect(screen.queryByText("은퇴 목표시점")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /가이드로 설정/ })).not.toBeInTheDocument();
  });

  it("편집 모달의 '가이드로 다시 설정'은 고치던 값을 들고 마법사로 넘어간다(plans/267 B1)", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: /설정 편집/ }));
    fireEvent.click(await screen.findByRole("button", { name: /가이드로 다시 설정/ }));
    expect(await screen.findByText(/목표 설정 가이드 \(1\//)).toBeInTheDocument();
    expect(screen.queryByText("적립 계획 설정 편집")).not.toBeInTheDocument();
  });

  it("미설정이면 '설정 편집'이 마법사를 연다(plans/267 B1)", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockUnconfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByText(/월 적립액, 목표 수익률/)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /설정 편집/ }));
    expect(await screen.findByText(/목표 설정 가이드 \(1\//)).toBeInTheDocument();
  });

  it("opens edit modal when '설정 편집' button is clicked", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /설정 편집/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /설정 편집/ }));
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정 편집")).toBeInTheDocument();
    });
  });

  it("shows live comma/unit preview under amount fields as the user types", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /설정 편집/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /설정 편집/ }));
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정 편집")).toBeInTheDocument();
    });
    fireEvent.change(screen.getByLabelText("목표 금액 (원)"), {
      target: { value: "500000000" },
    });
    expect(screen.getByText("500,000,000원 (5.00억원)")).toBeInTheDocument();
  });

  it("추천에서 온 경우 배너를 띄우고 from 파라미터는 URL에서 지운다 (plans/39 N7)", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage("/invest-plan?tab=적립 계획&from=recommendation");

    expect(await screen.findByText(/목표에 맞춘 추천 비중 보러 가기/)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByTestId("location-search").textContent).not.toContain("from="),
    );
    expect(screen.getByText(/목표에 맞춘 추천 비중 보러 가기/)).toBeInTheDocument();
  });

  it("saves settings successfully", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    vi.mocked(updateGoalSettings).mockResolvedValue(undefined);
    renderPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /설정 편집/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /설정 편집/ }));
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정 편집")).toBeInTheDocument();
    });
    // Click save
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("설정이 저장되었습니다", "success");
    });
  });

  it("shows error toast when save fails", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    vi.mocked(updateGoalSettings).mockRejectedValue(new Error("save failed"));
    renderPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /설정 편집/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /설정 편집/ }));
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정 편집")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("저장에 실패했습니다", "error");
    });
  });

  it("closes modal immediately when form is not dirty", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /설정 편집/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /설정 편집/ }));
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정 편집")).toBeInTheDocument();
    });
    // Close without changes
    fireEvent.click(screen.getByRole("button", { name: "취소" }));
    await waitFor(() => {
      expect(screen.queryByText("적립 계획 설정 편집")).not.toBeInTheDocument();
    });
  });

  it("shows confirm modal when form is dirty and close is attempted", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /설정 편집/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /설정 편집/ }));
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정 편집")).toBeInTheDocument();
    });
    // Modify a field to make form dirty
    const inputs = screen.getAllByRole("textbox");
    if (inputs.length > 0) {
      fireEvent.change(inputs[0]!, { target: { value: "999999" } });
    }
    // Click cancel
    fireEvent.click(screen.getByRole("button", { name: "취소" }));
    await waitFor(() => {
      expect(screen.getByTestId("confirm-modal")).toBeInTheDocument();
    });
  });

  it("confirm modal '닫기' closes the editing modal", async () => {
    vi.mocked(fetchDCAAnalysis).mockResolvedValue(mockConfiguredData as never);
    renderPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /설정 편집/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /설정 편집/ }));
    await waitFor(() => {
      expect(screen.getByText("적립 계획 설정 편집")).toBeInTheDocument();
    });
    const inputs = screen.getAllByRole("textbox");
    if (inputs.length > 0) {
      fireEvent.change(inputs[0]!, { target: { value: "888888" } });
    }
    fireEvent.click(screen.getByRole("button", { name: "취소" }));
    await waitFor(() => {
      expect(screen.getByTestId("confirm-modal")).toBeInTheDocument();
    });
    // Confirm closing
    const confirmModal = screen.getByTestId("confirm-modal");
    fireEvent.click(within(confirmModal).getByRole("button", { name: "닫기" }));
    await waitFor(() => {
      expect(screen.queryByText("적립 계획 설정 편집")).not.toBeInTheDocument();
    });
  });
});
