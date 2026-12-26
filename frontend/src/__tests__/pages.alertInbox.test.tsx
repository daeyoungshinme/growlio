import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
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

import AlertInboxPage from "@/pages/AlertInboxPage";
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

function renderInbox() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AlertInboxPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("AlertInboxPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/settings") return Promise.resolve({ data: mockSettings });
      return Promise.resolve({ data: {} });
    });
    vi.mocked(fetchAlertHistory).mockResolvedValue([]);
  });

  it("설정으로 돌아가는 링크와 알림 설정 링크가 있다 (plans/268 A)", async () => {
    renderInbox();
    expect(screen.getByRole("link", { name: /^설정$/ }).getAttribute("href")).toBe("/settings");
    expect(screen.getByRole("link", { name: /알림 설정/ }).getAttribute("href")).toBe(
      "/settings/notifications",
    );
    await waitFor(() => expect(vi.mocked(markAlertsSeen)).toHaveBeenCalled());
  });

  it("알림 이력이 없을 때 '발송된 알림 이력이 없습니다' 텍스트를 표시한다", async () => {
    vi.mocked(fetchAlertHistory).mockResolvedValue([]);
    renderInbox();
    await waitFor(() => {
      expect(screen.getByText("발송된 알림 이력이 없습니다.")).toBeInTheDocument();
    });
  });

  it("유형을 고르면 그 유형만 다시 조회한다 (plans/212 D3)", async () => {
    vi.mocked(fetchAlertHistory).mockResolvedValue([]);
    renderInbox();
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
    renderInbox();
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
    renderInbox();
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
    renderInbox();
    await waitFor(() => {
      expect(screen.getByText("UNKNOWN_TYPE")).toBeInTheDocument();
    });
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
    renderInbox();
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
    renderInbox();
    await waitFor(() => expect(screen.getByText("알림 49")).toBeInTheDocument());
    // 전술 국면 알림도 영문 코드 대신 한국어 라벨(plans/90 B3)
    expect(screen.getAllByText("전술 배분 국면 전환").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "더 보기" }));
    await waitFor(() => expect(screen.getByText("알림 52")).toBeInTheDocument());
    expect(screen.getByText("알림 0")).toBeInTheDocument();
    expect(vi.mocked(fetchAlertHistory)).toHaveBeenLastCalledWith({ skip: 50, limit: 50 });
    expect(screen.queryByRole("button", { name: "더 보기" })).toBeNull();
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
    renderInbox();
    await waitFor(() => {
      expect(screen.getByText("주가 알림", { selector: "span" })).toBeInTheDocument();
    });
  });
});
