import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import AutomationHealthNote from "@/components/settings/AutomationHealthNote";
import { fmtDurationMinutes } from "@/utils/format";
import { fetchAutomationHealth, type AutomationHealth } from "@/api/settings";

vi.mock("@/api/settings", () => ({
  fetchAutomationHealth: vi.fn(),
}));

const base: AutomationHealth = {
  last_heartbeat_at: new Date().toISOString(),
  window_days: 7,
  outage_count: 0,
  outage_minutes: 0,
  outages: [],
};

describe("AutomationHealthNote", () => {
  beforeEach(() => vi.clearAllMocks());

  it("중단이 없으면 정상 문구와 마지막 점검 시각", async () => {
    vi.mocked(fetchAutomationHealth).mockResolvedValue(base);
    renderWithProviders(<AutomationHealthNote />);
    expect(
      await screen.findByText(/최근 7일 동안 서버 자동 점검이 멈춘 적 없어요/),
    ).toBeInTheDocument();
    expect(screen.getByText(/마지막 점검 방금 전/)).toBeInTheDocument();
  });

  it("중단이 있으면 횟수·합계·최근 구간을 경고로 보여 준다", async () => {
    vi.mocked(fetchAutomationHealth).mockResolvedValue({
      ...base,
      outage_count: 2,
      outage_minutes: 190,
      outages: [
        {
          start: "2026-11-28T17:10:00Z",
          end: "2026-11-29T00:40:00Z",
          minutes: 150,
          ongoing: false,
        },
        { start: "2026-11-27T17:10:00Z", end: "2026-11-27T17:50:00Z", minutes: 40, ongoing: false },
      ],
    });
    renderWithProviders(<AutomationHealthNote />);
    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("서버가 2번, 모두 3시간 10분 멈췄어요");
    expect(status).toHaveTextContent("최근:");
  });

  it("진행 중 구간은 '지금까지'로 표시", async () => {
    vi.mocked(fetchAutomationHealth).mockResolvedValue({
      ...base,
      outage_count: 1,
      outage_minutes: 45,
      outages: [
        { start: "2026-11-29T02:15:00Z", end: "2026-11-29T03:00:00Z", minutes: 45, ongoing: true },
      ],
    });
    renderWithProviders(<AutomationHealthNote />);
    expect(await screen.findByText(/지금까지/)).toBeInTheDocument();
  });

  it("조회 실패는 빈 화면이 아니라 안내 문구", async () => {
    vi.mocked(fetchAutomationHealth).mockRejectedValue(new Error("boom"));
    renderWithProviders(<AutomationHealthNote />);
    expect(await screen.findByText("서버 자동 점검 상태를 불러오지 못했어요.")).toBeInTheDocument();
  });

  it("fmtDurationMinutes", () => {
    expect(fmtDurationMinutes(45)).toBe("45분");
    expect(fmtDurationMinutes(120)).toBe("2시간");
    expect(fmtDurationMinutes(190)).toBe("3시간 10분");
  });
});
