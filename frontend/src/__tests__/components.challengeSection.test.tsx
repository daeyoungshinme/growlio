import { describe, it, expect, vi, beforeAll, beforeEach } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { renderWithProviders as renderWithProvidersBase } from "@/test/renderWithProviders";
import type { Challenge } from "@/api/challenges";

const fetchChallenges = vi.fn();
const fetchAccounts = vi.fn();
const createChallenge = vi.fn();
const updateChallenge = vi.fn();
const deleteChallenge = vi.fn();
const toastMock = vi.fn();

vi.mock("@/api/challenges", () => ({
  fetchChallenges: (...a: unknown[]) => fetchChallenges(...a),
  createChallenge: (...a: unknown[]) => createChallenge(...a),
  updateChallenge: (...a: unknown[]) => updateChallenge(...a),
  deleteChallenge: (...a: unknown[]) => deleteChallenge(...a),
}));
vi.mock("@/api/assets", () => ({ fetchAccounts: (...a: unknown[]) => fetchAccounts(...a) }));
vi.mock("@/utils/toast", () => ({ toast: (...a: unknown[]) => toastMock(...a) }));
vi.mock("@/utils/queryInvalidation", () => ({
  invalidateChallengeData: vi.fn(),
}));

import ChallengeSection from "@/components/invest/ChallengeSection";

function render(ui: React.ReactElement) {
  return renderWithProvidersBase(<MemoryRouter>{ui}</MemoryRouter>);
}

function makeChallenge(overrides: Partial<Challenge> = {}): Challenge {
  return {
    id: "c1",
    title: "매달 50만원 적립",
    challenge_type: "DEPOSIT",
    target_amount: 500000,
    target_pct: null,
    target_months: 12,
    account_id: null,
    start_month: "2026-01",
    deadline_month: null,
    reminder_enabled: true,
    status: "ACTIVE",
    completed_at: null,
    created_at: "2026-01-01T00:00:00Z",
    progress: {
      progress_pct: 25,
      current_streak: 3,
      longest_streak: 3,
      this_month_net_krw: 0,
      this_month_satisfied: false,
      this_month_target_met: false,
      current_value_krw: null,
      current_return_pct: null,
      months: [
        { month: "2026-01", net_krw: 500000, satisfied: true, target_met: true },
        { month: "2026-02", net_krw: 500000, satisfied: true, target_met: true },
      ],
    },
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  fetchAccounts.mockResolvedValue([]);
});

describe("ChallengeSection", () => {
  // 폼 모달은 lazy — 느린 환경에서도 열자마자 찾도록 미리 받아 둔다
  beforeAll(async () => {
    await import("@/components/invest/ChallengeFormModal");
  });

  it("shows empty state when no challenges", async () => {
    fetchChallenges.mockResolvedValue([]);
    render(<ChallengeSection />);
    await waitFor(() => expect(screen.getByText("아직 만든 챌린지가 없어요")).toBeInTheDocument());
  });

  it("renders a challenge card with streak", async () => {
    fetchChallenges.mockResolvedValue([makeChallenge()]);
    render(<ChallengeSection />);
    await waitFor(() => expect(screen.getByText("매달 50만원 적립")).toBeInTheDocument());
    expect(screen.getByText("3개월 연속")).toBeInTheDocument();
    expect(screen.getByText("이번 달 미완료")).toBeInTheDocument();
  });

  it("opens create modal on button click", async () => {
    fetchChallenges.mockResolvedValue([]);
    render(<ChallengeSection />);
    await waitFor(() => screen.getByText("아직 만든 챌린지가 없어요"));
    fireEvent.click(screen.getByRole("button", { name: /새 챌린지/ }));
    expect(await screen.findByRole("button", { name: "만들기" })).toBeInTheDocument();
    expect(screen.getByText("유형")).toBeInTheDocument();
  });

  it("보관한 챌린지는 진행 중 목록이 아니라 접힌 보관함에 둔다", async () => {
    fetchChallenges.mockResolvedValue([
      makeChallenge(),
      makeChallenge({ id: "c2", title: "작년 챌린지", status: "ARCHIVED" }),
    ]);
    render(<ChallengeSection />);
    await waitFor(() => expect(screen.getByText("매달 50만원 적립")).toBeInTheDocument());
    expect(screen.queryByText("작년 챌린지")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /보관함 \(1\)/ }));
    expect(screen.getByText("작년 챌린지")).toBeInTheDocument();
  });

  it("보관은 확인 후에만 요청한다", async () => {
    fetchChallenges.mockResolvedValue([makeChallenge()]);
    updateChallenge.mockResolvedValue(makeChallenge({ status: "ARCHIVED" }));
    render(<ChallengeSection />);
    await waitFor(() => screen.getByText("매달 50만원 적립"));
    fireEvent.click(screen.getByRole("button", { name: "챌린지 메뉴" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /보관/ }));
    expect(updateChallenge).not.toHaveBeenCalled();
    expect(await screen.findByText(/보관함으로 옮겨지고/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "보관" }));
    await waitFor(() => expect(updateChallenge).toHaveBeenCalledWith("c1", { status: "ARCHIVED" }));
  });

  it("불러오기에 실패하면 다시 시도할 수 있다", async () => {
    fetchChallenges.mockRejectedValueOnce(new Error("boom")).mockResolvedValue([makeChallenge()]);
    render(<ChallengeSection />);
    fireEvent.click(await screen.findByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText("매달 50만원 적립")).toBeInTheDocument();
  });
});
