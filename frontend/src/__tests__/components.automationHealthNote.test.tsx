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
    expect(status).toHaveTextContent("정액 적립만 같은 날 서버가 다시 켜지면 늦게 실행돼요");
    expect(status).not.toHaveTextContent("로컬 서버 기록");
    expect(status).toHaveTextContent(
      "새벽 1시~7시 20분과 주말은 서버가 쉬는 시간이라 세지 않았어요",
    );
  });

  it("비운영 서버 기록이면 로컬 기록임을 표시한다", async () => {
    vi.mocked(fetchAutomationHealth).mockResolvedValue({
      ...base,
      is_production: false,
      outage_count: 1,
      outage_minutes: 600,
      outages: [
        {
          start: "2026-12-02T14:06:00Z",
          end: "2026-12-03T00:04:00Z",
          minutes: 598,
          ongoing: false,
        },
      ],
    });
    renderWithProviders(<AutomationHealthNote />);
    expect(await screen.findByRole("status")).toHaveTextContent("로컬 서버 기록이에요");
    expect(screen.queryByText(/쉬는 시간/)).toBeNull();
  });

  it("중단이 없어도 비운영 서버면 로컬 기록임을 표시한다", async () => {
    vi.mocked(fetchAutomationHealth).mockResolvedValue({ ...base, is_production: false });
    renderWithProviders(<AutomationHealthNote />);
    expect(await screen.findByText(/로컬 서버 기록 · 최근 7일/)).toBeInTheDocument();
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
