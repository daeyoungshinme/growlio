import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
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

vi.mock("@/stores/themeStore", () => ({
  useThemeStore: (sel: (s: { isDark: boolean; toggle: () => void }) => unknown) => {
    const s = { isDark: false, toggle: vi.fn() };
    return typeof sel === "function" ? sel(s) : s;
  },
}));

vi.mock("@/hooks/useLogout", () => ({
  useLogout: () => vi.fn(),
}));

vi.mock("@/api/alerts", () => ({
  fetchRebalancingAlerts: vi.fn().mockResolvedValue([]),
}));

vi.mock("@/utils/toast", () => ({
  toast: vi.fn(),
}));

vi.mock("@/components/settings/DeleteAccountModal", () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <div data-testid="delete-account-modal">
      <button onClick={onClose}>modal-close</button>
    </div>
  ),
}));
vi.mock("@/components/settings/ChangePasswordModal", () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <div data-testid="change-password-modal">
      <button onClick={onClose}>password-modal-close</button>
    </div>
  ),
}));

import SettingsPage from "@/pages/SettingsPage";
import { api } from "@/api/client";
import { toast } from "@/utils/toast";
import { useAuthStore } from "@/stores/authStore";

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

function renderSettings() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <SettingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("SettingsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/settings") return Promise.resolve({ data: mockSettings });
      if (url === "/assets") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    useAuthStore.setState({
      isAuthenticated: true,
      userId: "user-1",
      email: "user@example.com",
      needsPasswordReset: false,
    });
  });

  it("계정 정보 카드에 로그인 이메일을 표시하고, 비밀번호 변경 버튼으로 모달을 열고 닫는다", async () => {
    renderSettings();
    await waitFor(() => {
      expect(screen.getByText("user@example.com")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("change-password-modal")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "비밀번호 변경" }));
    expect(screen.getByTestId("change-password-modal")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "password-modal-close" }));
    expect(screen.queryByTestId("change-password-modal")).not.toBeInTheDocument();
  });

  it("기본 섹션들을 렌더링한다", async () => {
    renderSettings();
    await waitFor(() => {
      expect(screen.getByText("DART OpenAPI (금융감독원)")).toBeInTheDocument();
    });
  });

  it("알림 설정 카드에 요약과 딥링크를 표시한다", async () => {
    renderSettings();
    await waitFor(() => {
      expect(screen.getByText(/^\d+\/7개 켜짐$/)).toBeInTheDocument();
    });
    const notificationLink = screen.getByText("알림 설정").closest("a");
    expect(notificationLink).toHaveAttribute("href", "/settings/notifications");
  });

  it("DART 안내 문구에 opendart.fss.or.kr 발급 링크를 표시한다", async () => {
    renderSettings();
    await waitFor(() => {
      expect(screen.getByText("opendart.fss.or.kr")).toBeInTheDocument();
    });
    expect(screen.getByText("opendart.fss.or.kr").closest("a")).toHaveAttribute(
      "href",
      "https://opendart.fss.or.kr",
    );
  });

  it("다른 설정 카드에 계좌 연동/목표/추천 옵션 요약과 딥링크를 표시한다", async () => {
    renderSettings();
    await waitFor(() => {
      expect(screen.getByText("미연결")).toBeInTheDocument();
    });
    expect(screen.getAllByText("설정된 목표 없음")).toHaveLength(2);
    expect(screen.getByText("중립 · 후보 0개")).toBeInTheDocument();

    const kisLink = screen.getByText("계좌 연동 (KIS·키움·메리츠 / 토스 조회 전용)").closest("a");
    expect(kisLink).toHaveAttribute("href", "/assets?tab=계좌관리");

    const goalLink = screen.getByText("투자·입금 목표").closest("a");
    expect(goalLink).toHaveAttribute("href", "/invest-plan?tab=적립 계획");

    // 배당 목표는 배당 계획에서 편집하므로 별도 행
    const dividendGoalLink = screen.getByText("배당 목표").closest("a");
    expect(dividendGoalLink).toHaveAttribute("href", "/invest-plan?tab=배당 계획");

    const recommendationLink = screen.getByText("목표 역산 추천 옵션").closest("a");
    expect(decodeURIComponent(recommendationLink?.getAttribute("href") ?? "")).toBe(
      "/rebalancing?rtab=목표 조정&gmode=추천&openRecOptions=1",
    );
  });

  it("계좌 연동이 있고 목표가 설정된 경우 다른 설정 카드에 반영한다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/settings") {
        return Promise.resolve({
          data: {
            ...mockSettings,
            has_kis: true,
            goal_amount: 500000000,
            annual_deposit_goal: 12000000,
            goal_risk_tolerance: "AGGRESSIVE",
            goal_candidate_tickers: [
              { ticker: "005930", name: "삼성전자", market: "KOSPI" },
              { ticker: "069500", name: "KODEX 200", market: "KOSPI" },
            ],
          },
        });
      }
      if (url === "/assets") return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderSettings();
    await waitFor(() => {
      expect(screen.getByText("연결됨")).toBeInTheDocument();
    });
    expect(screen.getByText("목표 2개 설정됨")).toBeInTheDocument();
    expect(screen.getByText("공격적 · 후보 2개")).toBeInTheDocument();
  });

  it("KIS 전역 키가 없어도 키움·토스 API 연동 계좌가 있으면 연결 계좌 수를 표시한다", async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === "/settings") return Promise.resolve({ data: mockSettings });
      if (url === "/assets")
        return Promise.resolve({
          data: [
            { id: "a1", data_source: "KIWOOM_API", is_active: true },
            { id: "a2", data_source: "TOSS_API", is_active: true },
            { id: "a3", data_source: "MANUAL", is_active: true },
          ],
        });
      return Promise.resolve({ data: {} });
    });
    renderSettings();
    await waitFor(() => {
      expect(screen.getByText("2개 계좌 연결됨")).toBeInTheDocument();
    });
  });

  it("has_dart가 true이면 삭제 버튼을 표시한다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: { ...mockSettings, has_dart: true } });
    renderSettings();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "삭제" })).toBeInTheDocument();
    });
  });

  it("has_dart가 false이면 삭제 버튼을 표시하지 않는다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: { ...mockSettings, has_dart: false } });
    renderSettings();
    await waitFor(() => {
      expect(screen.getByText("DART OpenAPI (금융감독원)")).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: "삭제" })).not.toBeInTheDocument();
  });

  it("DART API 키를 저장하면 성공 토스트를 표시한다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: mockSettings });
    vi.mocked(api.put).mockResolvedValue({ data: {} });
    renderSettings();
    await waitFor(() => {
      expect(screen.getByPlaceholderText("DART OpenAPI 인증키")).toBeInTheDocument();
    });
    fireEvent.change(screen.getByPlaceholderText("DART OpenAPI 인증키"), {
      target: { value: "  test-api-key\n" },
    });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("DART API 키가 저장되었습니다", "success");
    });
    // plans/118 C2: 붙여넣은 키의 앞뒤 공백·개행을 지워 보낸다
    expect(vi.mocked(api.put).mock.calls[0]?.[1]).toEqual({ api_key: "test-api-key" });
    // plans/117 C7: 저장한 키를 입력칸에 남기지 않고, 빈 값이면 저장 버튼을 막는다
    expect(screen.getByPlaceholderText("DART OpenAPI 인증키")).toHaveValue("");
    expect(screen.getByRole("button", { name: "저장" })).toBeDisabled();
  });

  it("DART API 키 저장 실패 시 에러 토스트를 표시한다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: mockSettings });
    vi.mocked(api.put).mockRejectedValue(new Error("server error"));
    renderSettings();
    await waitFor(() => {
      expect(screen.getByPlaceholderText("DART OpenAPI 인증키")).toBeInTheDocument();
    });
    fireEvent.change(screen.getByPlaceholderText("DART OpenAPI 인증키"), {
      target: { value: "bad-key" },
    });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("server error", "error");
    });
  });

  it("has_dart가 true이면 placeholder가 마스킹된다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: { ...mockSettings, has_dart: true } });
    renderSettings();
    await waitFor(() => {
      expect(screen.getByPlaceholderText("••••••••")).toBeInTheDocument();
    });
  });

  it("DART 삭제 버튼 클릭 시 DELETE를 호출한다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: { ...mockSettings, has_dart: true } });
    vi.mocked(api.delete).mockResolvedValue({ data: {} });
    renderSettings();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "삭제" })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "삭제" }));
    // 확인 단계 — 다이얼로그 안의 "삭제"를 눌러야 실제 삭제
    expect(api.delete).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "삭제" }));
    await waitFor(() => {
      expect(api.delete).toHaveBeenCalledWith("/settings/dart");
    });
    expect(toast).toHaveBeenCalledWith("DART API 키가 삭제되었습니다", "success");
  });

  it("DART 삭제 실패 시 에러 토스트를 표시하고 버튼이 다시 활성화된다", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: { ...mockSettings, has_dart: true } });
    vi.mocked(api.delete).mockRejectedValue(new Error("server error"));
    renderSettings();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "삭제" })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "삭제" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "삭제" }));
    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("server error", "error");
    });
    expect(screen.getByRole("button", { name: "삭제" })).not.toBeDisabled();
  });

  it("회원 탈퇴 버튼을 클릭하면 모달이 열리고 닫기 버튼으로 닫힌다", async () => {
    renderSettings();
    await waitFor(() => {
      expect(screen.getByText("DART OpenAPI (금융감독원)")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("delete-account-modal")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "회원 탈퇴" }));
    expect(screen.getByTestId("delete-account-modal")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "modal-close" }));
    expect(screen.queryByTestId("delete-account-modal")).not.toBeInTheDocument();
  });
});
