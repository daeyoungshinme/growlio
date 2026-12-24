import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { AnnualReport } from "@/api/reports";

const fetchAnnualReport = vi.fn();
vi.mock("@/api/reports", () => ({
  fetchAnnualReport: (year: number) => fetchAnnualReport(year),
}));
vi.mock("@/stores/themeStore", () => ({
  useThemeStore: (sel: (s: { isDark: boolean }) => unknown) => sel({ isDark: false }),
}));
vi.mock("recharts", async (importOriginal) => {
  const actual = await importOriginal<typeof import("recharts")>();
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: React.ReactNode }) => (
      <div style={{ width: 400, height: 200 }}>{children}</div>
    ),
  };
});

import AnnualReportPage from "@/pages/AnnualReportPage";

function makeReport(overrides: Partial<AnnualReport> = {}): AnnualReport {
  return {
    year: 2025,
    is_partial: false,
    start_month: "2024-12",
    end_month: "2025-12",
    start_total_krw: 10_000_000,
    end_total_krw: 15_000_000,
    net_deposit_krw: 3_000_000,
    market_gain_krw: 2_000_000,
    return_pct: 17.5,
    dividend_krw: 120_000,
    interest_krw: 0,
    sold_amount_krw: 0,
    realized_pnl_krw: null,
    unknown_pnl_count: 1,
    best_month: "2025-03",
    worst_month: "2025-08",
    months: Array.from({ length: 12 }, (_, i) => ({
      month: `2025-${String(i + 1).padStart(2, "0")}`,
      total_krw: i === 1 ? null : 10_000_000 + i * 400_000,
      net_deposit_krw: 250_000,
      market_gain_krw: i === 1 || i === 2 ? null : i === 7 ? -100_000 : 150_000,
      dividend_krw: 10_000,
      interest_krw: 0,
    })),
    ...overrides,
  };
}

function renderPage(path = "/annual-report?year=2025") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <AnnualReportPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("AnnualReportPage", () => {
  beforeEach(() => {
    fetchAnnualReport.mockReset();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 5, 10));
  });

  it("요약 숫자와 월별 표를 보여준다", async () => {
    fetchAnnualReport.mockResolvedValue(makeReport());
    renderPage();
    expect(await screen.findByText("1,000만원 → 1,500만원")).toBeInTheDocument();
    expect(fetchAnnualReport).toHaveBeenCalledWith(2025);
    expect(screen.getByText("+200만원")).toBeInTheDocument();
    expect(screen.getByText("+17.50%")).toBeInTheDocument();
    expect(screen.getByText(/매도 1건은 매수 단가를 몰라/)).toBeInTheDocument();
    expect(screen.getByText(/가장 좋았던 달 2025년 3월/)).toBeInTheDocument();
    expect(screen.getAllByRole("row")).toHaveLength(13);
  });

  it("연도를 바꾸면 그해를 다시 조회한다", async () => {
    fetchAnnualReport.mockResolvedValue(makeReport());
    renderPage();
    await screen.findByText("1,000만원 → 1,500만원");
    fireEvent.change(screen.getByLabelText("연도"), { target: { value: "2026" } });
    await waitFor(() => expect(fetchAnnualReport).toHaveBeenCalledWith(2026));
  });

  it("목록 밖 연도는 기본 연도로", async () => {
    fetchAnnualReport.mockResolvedValue(makeReport({ year: 2026 }));
    renderPage("/annual-report?year=1990");
    await waitFor(() => expect(fetchAnnualReport).toHaveBeenCalledWith(2026));
  });

  it("기록이 없으면 빈 상태", async () => {
    fetchAnnualReport.mockResolvedValue(
      makeReport({
        start_total_krw: null,
        end_total_krw: null,
        start_month: null,
        end_month: null,
      }),
    );
    renderPage();
    expect(await screen.findByText("2025년 자산 기록이 없습니다")).toBeInTheDocument();
  });

  it("조회 실패면 다시 시도", async () => {
    fetchAnnualReport.mockRejectedValue(new Error("x"));
    renderPage();
    expect(await screen.findByText("결산을 불러오지 못했습니다.")).toBeInTheDocument();
  });
});
