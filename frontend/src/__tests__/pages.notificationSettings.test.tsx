import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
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

vi.mock("@/api/alerts", () => ({
  fetchAlertHistory: vi.fn().mockResolvedValue([]),
  fetchRebalancingAlerts: vi.fn().mockResolvedValue([]),
  markAlertsSeen: vi.fn().mockResolvedValue({ seen_at: "2026-12-24T13:00:00Z" }),
}));

vi.mock("@/utils/toast", () => ({
  toast: vi.fn(),
}));

// Heavy sub-sections
vi.mock("@/components/settings/ExchangeRateAlertSection", () => ({
  ExchangeRateAlertSection: () => (
    <div data-testid="exchange-rate-alert-section">ExchangeRateAlertSection</div>
  ),
}));
vi.mock("@/components/settings/StockPriceAlertSection", () => ({
  StockPriceAlertSection: () => (
    <div data-testid="stock-price-alert-section">StockPriceAlertSection</div>
  ),
}));
vi.mock("@/components/settings/MarketSignalAlertSection", () => ({
  MarketSignalAlertSection: () => (
    <div data-testid="market-signal-alert-section">MarketSignalAlertSection</div>
  ),
}));
vi.mock("@/components/settings/NotificationEmailSection", () => ({
  NotificationEmailSection: ({
    userEmail,
    savedEmail,
  }: {
    userEmail?: string;
    savedEmail?: string | null;
  }) => (
    <div data-testid="notification-email-section">
      {userEmail ?? "no-email"}|{savedEmail ?? "no-saved"}
    </div>
  ),
}));

import NotificationSettingsPage from "@/pages/NotificationSettingsPage";
import { api } from "@/api/client";
import { fetchAlertHistory } from "@/api/alerts";

const mockSettings = {
  has_kis: false,
  has_dart: false,
  goal_amount: null,
  goal_annual_return_pct: null,
  annual_deposit_goal: null,
  monthly_deposit_amount: null,
  retirement_target_year: null,
  user_email: "user@example.com",
  notification_email: null,
  annual_dividend_goal: null,
  fcm_token_stored: false,
  composite_signal_alerts_enabled: false,
  goal_achievement_alerts_enabled: true,
  monthly_report_enabled: true,
  recommendation_drift_alert_enabled: true,
  goal_candidate_tickers: [],
  goal_risk_tolerance: "BALANCED",
  goal_max_weight_pct: 30,
  goal_cagr_lookback_years: 5,
  goal_short_term_equity_floor_pct: 20,
};

function renderNotificationSettings() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <NotificationSettingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("NotificationSettingsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // useCollapsible이 localStorage로 접힘 상태를 영속화하므로, 알림 그룹 카드를 여닫는 테스트 간
    // 상태가 새지 않도록 매 테스트 시작 시 초기화한다.
    localStorage.clear();
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/settings") return Promise.resolve({ data: mockSettings });
      return Promise.resolve({ data: {} });
    });
    vi.mocked(fetchAlertHistory).mockResolvedValue([]);
  });

  it("설정으로 돌아가는 링크와 기본 섹션들을 렌더링한다", async () => {
    renderNotificationSettings();
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "알림 설정", level: 1 })).toBeInTheDocument();
    });
    expect(screen.getByText("설정").closest("a")).toHaveAttribute("href", "/settings");
    expect(screen.getByTestId("exchange-rate-alert-section")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "주가 알림" }));
    await waitFor(() => {
      expect(screen.getByTestId("stock-price-alert-section")).toBeInTheDocument();
    });
  });

  it("목표 달성 알림 토글을 클릭하면 설정을 저장한다", async () => {
    vi.mocked(api.put).mockResolvedValue({ data: {} });
    renderNotificationSettings();
    // 리포트·목표 알림 카드 안으로 합쳤다(plans/268 B) — 설정을 받은 뒤(checked) 누른다
    fireEvent.click(await screen.findByRole("button", { name: /리포트·목표 알림/ }));
    await waitFor(() => {
      expect(screen.getByRole("checkbox", { name: "목표 달성 알림" })).toBeChecked();
    });
    fireEvent.click(screen.getByRole("checkbox", { name: "목표 달성 알림" }));
    await waitFor(() => {
      expect(api.put).toHaveBeenCalledWith("/settings/goal-achievement-alerts", { enabled: false });
    });
  });

  it("월간 리포트 토글을 클릭하면 설정을 저장한다", async () => {
    vi.mocked(api.put).mockResolvedValue({ data: {} });
    renderNotificationSettings();
    await waitFor(() => {
      expect(screen.getByText("리포트·목표 알림")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /리포트·목표 알림/ }));
    await waitFor(() => {
      expect(screen.getByText("월간 리포트")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("checkbox", { name: "월간 리포트" }));
    await waitFor(() => {
      expect(api.put).toHaveBeenCalledWith("/settings/monthly-report-alerts", { enabled: false });
    });
  });

  it("추천 비중 변화 알림 토글을 클릭하면 설정을 저장한다", async () => {
    vi.mocked(api.put).mockResolvedValue({ data: {} });
    renderNotificationSettings();
    fireEvent.click(await screen.findByRole("button", { name: /리포트·목표 알림/ }));
    // mockSettings 로드 전 기본값(false)에서 클릭하는 경합을 피하기 위해 로드 완료(checked) 대기
    await waitFor(() => {
      expect(screen.getByRole("checkbox", { name: "추천 비중 변화 알림" })).toBeChecked();
    });
    fireEvent.click(screen.getByRole("checkbox", { name: "추천 비중 변화 알림" }));
    await waitFor(() => {
      expect(api.put).toHaveBeenCalledWith("/settings/recommendation-drift-alert", {
        enabled: false,
      });
    });
  });

  it("시장 모니터링 카드를 펼치면 MarketSignalAlertSection을 표시한다", async () => {
    renderNotificationSettings();
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "알림 설정", level: 1 })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /시장 모니터링/ }));
    await waitFor(() => {
      expect(screen.getByTestId("market-signal-alert-section")).toBeInTheDocument();
    });
  });

  it("다른 화면에서 켜는 알림 — 전술 국면 알림은 비중 조정 › 전술로 (plans/64 S4·268 B)", async () => {
    renderNotificationSettings();
    const link = await screen.findByRole("link", { name: /전술 배분 국면 전환 알림/ });
    expect(decodeURIComponent(link.getAttribute("href") ?? "")).toBe(
      "/rebalancing?rtab=목표 조정&gmode=전술",
    );
  });

  it("?atab=시장 신호 알림 쿼리로 진입하면 시장 모니터링 카드가 자동으로 펼쳐진다", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/settings/notifications?atab=시장 신호 알림"]}>
          <NotificationSettingsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => {
      expect(screen.getByTestId("market-signal-alert-section")).toBeInTheDocument();
    });
  });

  it("하위 탭은 ?atab=과 동기화된다 — 진입 시 해당 탭, 전환 시 URL 갱신", async () => {
    let search = "";
    function LocationProbe() {
      search = new URLSearchParams(useLocation().search).get("atab") ?? "";
      return null;
    }
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/settings/notifications?atab=주가 알림"]}>
          <NotificationSettingsPage />
          <LocationProbe />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("tab", { name: "주가 알림" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: "환율 알림" }));
    await waitFor(() => expect(search).toBe("환율 알림"));
    expect(screen.getByRole("tab", { name: "환율 알림" })).toHaveAttribute("aria-selected", "true");
  });

  it('옛 "발송 이력" 탭 링크는 알림 수신함으로 보낸다 (plans/268 A)', async () => {
    let path = "";
    function LocationProbe() {
      path = useLocation().pathname;
      return null;
    }
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/settings/notifications?atab=발송 이력"]}>
          <Routes>
            <Route path="/settings/notifications" element={<NotificationSettingsPage />} />
            <Route path="/settings/inbox" element={<p>수신함 화면</p>} />
          </Routes>
          <LocationProbe />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("수신함 화면")).toBeInTheDocument();
    expect(path).toBe("/settings/inbox");
    expect(screen.queryByRole("tab", { name: "발송 이력" })).toBeNull();
  });

  it("다른 화면에서 켜는 알림 — 낙폭 추매·예수금 부족 링크 (plans/150 A3·268 B)", () => {
    renderNotificationSettings();
    const link = screen.getByRole("link", { name: /낙폭 추매 안내/ });
    expect(decodeURI(link.getAttribute("href") ?? "")).toBe("/invest-plan?tab=적립 계획#dip-buy");
    const shortfall = screen.getByRole("link", { name: /적립 예수금 부족 알림/ });
    expect(decodeURI(shortfall.getAttribute("href") ?? "")).toBe("/rebalancing?rtab=포트폴리오");
  });

  it("NotificationEmailSection에 로그인 이메일과 저장된 알림 이메일을 따로 전달한다", async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: { ...mockSettings, user_email: "test@test.com", notification_email: "me@work.com" },
    });
    renderNotificationSettings();
    await waitFor(() => {
      expect(screen.getByTestId("notification-email-section")).toHaveTextContent(
        "test@test.com|me@work.com",
      );
    });
  });

  it("설정 조회가 실패하면 이메일 칸·스위치 대신 다시 시도를 보여준다 (plans/223)", async () => {
    let failed = false;
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url !== "/settings") return Promise.resolve({ data: {} });
      if (failed) return Promise.resolve({ data: mockSettings });
      failed = true;
      return Promise.reject(new Error("500"));
    });
    renderNotificationSettings();
    expect(await screen.findByText("알림 설정을 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.queryByTestId("notification-email-section")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "목표 달성 알림" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByTestId("notification-email-section")).toBeInTheDocument();
  });
});
