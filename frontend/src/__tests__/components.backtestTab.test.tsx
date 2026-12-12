import { describe, it, expect, vi } from "vitest";
import { screen, fireEvent } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import BacktestTab from "@/components/rebalancing/BacktestTab";
import { runBacktest } from "@/api/backtest";

vi.mock("@/api/portfolios", () => ({
  fetchPortfolios: vi.fn().mockResolvedValue([]),
  fetchPortfolioOverviewLite: vi.fn(),
}));

vi.mock("@/api/backtest", () => ({
  runBacktest: vi.fn().mockResolvedValue({ dates: [], series: [], metrics: [] }),
}));

vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));
// 차트는 테마 스토어(matchMedia)를 읽는다 — 이 테스트는 결과 유무만 본다
vi.mock("@/components/backtest/BacktestResultChart", () => ({ default: () => null }));
vi.mock("@/components/backtest/BacktestMetricsTable", () => ({ default: () => null }));

const EMPTY_MESSAGE = /해당 기간의 가격 데이터가 없습니다/;

describe("BacktestTab (plans/119 C6)", () => {
  it("조건을 바꾸면 이전 실행 결과를 지운다", async () => {
    renderWithProviders(<BacktestTab />);
    fireEvent.click(await screen.findByRole("button", { name: /백테스팅 실행/ }));
    expect(await screen.findByText(EMPTY_MESSAGE)).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("S&P 500 포함"));
    expect(screen.queryByText(EMPTY_MESSAGE)).not.toBeInTheDocument();
    expect(runBacktest).toHaveBeenCalledTimes(1);
  });

  it("중간 상장·가격 없음·근사 종목을 안내한다 (plans/212 C1·C2)", async () => {
    vi.mocked(runBacktest).mockResolvedValueOnce({
      dates: ["2024-01-02", "2024-01-03"],
      series: [],
      metrics: [],
      late_listed: [{ symbol: "NEW", first_date: "2024-03-04" }],
      missing_symbols: ["MSFT"],
      approximated_symbols: ["005930"],
    });
    renderWithProviders(<BacktestTab />);
    fireEvent.click(await screen.findByRole("button", { name: /백테스팅 실행/ }));

    const notes = await screen.findByRole("list", { name: "계산 참고 사항" });
    expect(notes).toHaveTextContent("NEW(2024-03-04)");
    expect(notes).toHaveTextContent("MSFT");
    expect(notes).toHaveTextContent("005930");
  });

  it("원화 기준과 제외 항목·환율 시작일을 안내한다 (plans/215 B1·B2)", async () => {
    vi.mocked(runBacktest).mockResolvedValueOnce({
      dates: ["2003-12-01", "2003-12-02"],
      series: [],
      metrics: [],
      excluded_items: ["부동산"],
      fx_start_date: "2003-12-01",
    });
    renderWithProviders(<BacktestTab />);
    fireEvent.click(await screen.findByRole("button", { name: /백테스팅 실행/ }));

    const notes = await screen.findByRole("list", { name: "계산 참고 사항" });
    expect(notes).toHaveTextContent("환율 기록이 2003-12-01부터");
    expect(notes).toHaveTextContent("부동산");
    expect(screen.getByText(/원화 기준이에요/)).toBeInTheDocument();
  });

  it("안내할 것이 없으면 참고 사항을 그리지 않는다", async () => {
    vi.mocked(runBacktest).mockResolvedValueOnce({
      dates: ["2024-01-02"],
      series: [],
      metrics: [],
    });
    renderWithProviders(<BacktestTab />);
    fireEvent.click(await screen.findByRole("button", { name: /백테스팅 실행/ }));
    await screen.findByRole("button", { name: /백테스팅 실행/ });
    expect(screen.queryByRole("list", { name: "계산 참고 사항" })).not.toBeInTheDocument();
  });

  it("날짜를 비우면 실행할 수 없다", async () => {
    const { container } = renderWithProviders(<BacktestTab />);
    const runButton = await screen.findByRole("button", { name: /백테스팅 실행/ });
    expect(runButton).toBeEnabled();

    const startInput = container.querySelector('input[type="date"]')!;
    fireEvent.change(startInput, { target: { value: "" } });
    expect(runButton).toBeDisabled();
  });
});
