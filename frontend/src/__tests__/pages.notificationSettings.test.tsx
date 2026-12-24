import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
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
import { fetchAlertHistory, markAlertsSeen } from "@/api/alerts";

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
    // 토글 1개짜리라 접힘 없이 바로 보인다 (docs/plans/67 P1-17)
    await waitFor(() => {
      expect(screen.getByText("목표 달성 알림")).toBeInTheDocument();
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
      expect(screen.getByText("정기 리포트·요약")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /정기 리포트·요약/ }));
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
    fireEvent.click(await screen.findByRole("button", { name: /정기 리포트·요약/ }));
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

  it("시장 모니터링에서 전술 국면 알림 설정 위치(목표 조정 › 전술)로 안내한다 (plans/64 S4)", async () => {
    renderNotificationSettings();
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "알림 설정", level: 1 })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /시장 모니터링/ }));
    const link = await screen.findByRole("link", { name: /비중 조정 › 전술에서 설정/ });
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
    fireEvent.click(screen.getByRole("tab", { name: "발송 이력" }));
    await waitFor(() => expect(search).toBe("발송 이력"));
    expect(screen.getByRole("tab", { name: "발송 이력" })).toHaveAttribute("aria-selected", "true");
  });

  it("알림 이력이 없을 때 '발송된 알림 이력이 없습니다' 텍스트를 표시한다", async () => {
    vi.mocked(fetchAlertHistory).mockResolvedValue([]);
    renderNotificationSettings();
    fireEvent.click(screen.getByRole("tab", { name: "발송 이력" }));
    await waitFor(() => {
      expect(screen.getByText("발송된 알림 이력이 없습니다.")).toBeInTheDocument();
    });
  });

  it("유형을 고르면 그 유형만 다시 조회한다 (plans/212 D3)", async () => {
    vi.mocked(fetchAlertHistory).mockResolvedValue([]);
    renderNotificationSettings();
    fireEvent.click(screen.getByRole("tab", { name: "발송 이력" }));
    const select = await screen.findByLabelText("유형");
    fireEvent.change(select, { target: { value: "MONTHLY_REPORT" } });

    await waitFor(() =>
      expect(fetchAlertHistory).toHaveBeenLastCalledWith(
        expect.objectContaining({ alert_type: "MONTHLY_REPORT", skip: 0 }),
      ),
    );
    expect(await screen.findByText("이 유형으로 발송된 알림이 없습니다.")).toBeInTheDocument();
  });

  it("알림 이력이 있을 때 목록을 표시한다", async () => {
    const historyItems = [
      {
        id: "h-1",
        alert_type: "EXCHANGE_RATE",
        message: "환율이 1300원 이하로 떨어졌습니다",
        created_at: "2024-06-01T10:00:00Z",
      },
      {
        id: "h-2",
        alert_type: "REBALANCING",
        message: "리밸런싱 알림",
        created_at: "2024-06-02T10:00:00Z",
      },
    ];
    vi.mocked(fetchAlertHistory).mockResolvedValue(historyItems as never);
    renderNotificationSettings();
    fireEvent.click(screen.getByRole("tab", { name: "발송 이력" }));
    await waitFor(() => {
      expect(screen.getByText("환율이 1300원 이하로 떨어졌습니다")).toBeInTheDocument();
    });
    expect(screen.getAllByText("환율 알림").length).toBeGreaterThan(0);
    expect(screen.getAllByText("리밸런싱 알림").length).toBeGreaterThan(0);
  });

  it("수신함 — 열면 확인 처리하고, 새 알림 표시·링크 있는 행은 그 화면으로 (plans/261 D)", async () => {
    vi.mocked(fetchAlertHistory).mockResolvedValue([
      {
        id: "h-1",
        alert_type: "DCA_MISSED",
        message: "빠진 적립",
        created_at: "2026-12-24T10:00:00Z",
        push_type: "DCA_MISSED",
        push_data: { portfolio_id: "p1" },
        unread: true,
      },
      {
        id: "h-2",
        alert_type: "MONTHLY_REPORT",
        message: "12월 리포트 발송",
        created_at: "2026-12-01T10:00:00Z",
        unread: false,
      },
    ] as never);
    renderNotificationSettings();
    fireEvent.click(screen.getByRole("tab", { name: "발송 이력" }));
    await waitFor(() => expect(screen.getByText("빠진 적립")).toBeInTheDocument());
    expect(vi.mocked(markAlertsSeen)).toHaveBeenCalled();
    expect(screen.getAllByText("새 알림")).toHaveLength(1);
    const link = screen.getByText("빠진 적립").closest("a");
    expect(link?.getAttribute("href")).toContain("portfolioId=p1");
    // 링크 재료도 알려진 유형도 없는 옛 행은 누를 수 없다
    expect(screen.getByText("12월 리포트 발송").closest("a")).toBeNull();
  });

  it("알림 타입 레이블 매핑에 없는 알림 타입이면 원래 타입을 표시한다", async () => {
    const historyItems = [
      {
        id: "h-1",
        alert_type: "UNKNOWN_TYPE",
        message: "알 수 없는 알림",
        created_at: "2024-06-01T10:00:00Z",
      },
    ];
    vi.mocked(fetchAlertHistory).mockResolvedValue(historyItems as never);
    renderNotificationSettings();
    fireEvent.click(screen.getByRole("tab", { name: "발송 이력" }));
    await waitFor(() => {
      expect(screen.getByText("UNKNOWN_TYPE")).toBeInTheDocument();
    });
  });

  it("STOCK_PRICE 알림 타입 레이블을 올바르게 표시한다", async () => {
    const historyItems = [
      {
        id: "h-1",
        alert_type: "STOCK_PRICE",
        message: "주가 알림 메시지",
        created_at: "2024-06-01T10:00:00Z",
      },
    ];
    vi.mocked(fetchAlertHistory).mockResolvedValue(historyItems as never);
    renderNotificationSettings();
    await waitFor(() => {
      expect(screen.getByText("주가 알림")).toBeInTheDocument();
    });
  });

  it("적립 화면에서 켜는 알림(낙폭 추매)의 설정 위치를 안내한다 — plans/150 A3", () => {
    renderNotificationSettings();
    const link = screen.getByRole("link", { name: /낙폭 추매에서 설정/ });
    expect(decodeURI(link.getAttribute("href") ?? "")).toBe("/invest-plan?tab=적립 계획#dip-buy");
  });

  it("낙폭 추매(DCA_DIP_BUY) 알림도 영문 코드 대신 한국어 라벨로 표시한다 — plans/150 A2", async () => {
    vi.mocked(fetchAlertHistory).mockResolvedValue([
      {
        id: "h-1",
        alert_type: "DCA_DIP_BUY",
        message: "QQQ 낙폭 -10% 구간",
        created_at: "2026-11-01T10:00:00Z",
      },
    ] as never);
    renderNotificationSettings();
    fireEvent.click(screen.getByRole("tab", { name: "발송 이력" }));
    // 유형 선택(option)에도 같은 라벨이 있다 — 이력 행(span)만 본다
    await waitFor(() =>
      expect(screen.getByText("낙폭 추매 안내", { selector: "span" })).toBeInTheDocument(),
    );
    expect(screen.queryByText("DCA_DIP_BUY")).toBeNull();
  });

  it("'더 보기'는 skip으로 다음 페이지를 이어 붙이고, 마지막 페이지면 버튼을 숨긴다 (plans/90 B1)", async () => {
    const page = (start: number, n: number) =>
      Array.from({ length: n }, (_, i) => ({
        id: `h-${start + i}`,
        alert_type: "TACTICAL_REGIME",
        message: `알림 ${start + i}`,
        created_at: "2026-10-01T10:00:00Z",
      }));
    vi.mocked(fetchAlertHistory).mockImplementation(
      (params) => Promise.resolve((params?.skip ?? 0) === 0 ? page(0, 50) : page(50, 3)) as never,
    );
    renderNotificationSettings();
    fireEvent.click(screen.getByRole("tab", { name: "발송 이력" }));
    await waitFor(() => expect(screen.getByText("알림 49")).toBeInTheDocument());
    // 전술 국면 알림도 영문 코드 대신 한국어 라벨(plans/90 B3)
    expect(screen.getAllByText("전술 배분 국면 전환").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "더 보기" }));
    await waitFor(() => expect(screen.getByText("알림 52")).toBeInTheDocument());
    expect(screen.getByText("알림 0")).toBeInTheDocument();
    expect(vi.mocked(fetchAlertHistory)).toHaveBeenLastCalledWith({ skip: 50, limit: 50 });
    expect(screen.queryByRole("button", { name: "더 보기" })).toBeNull();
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
