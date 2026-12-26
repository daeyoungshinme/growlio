import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { DCAProjectionPoint, GoalTimeline } from "@/api/invest";

vi.mock("@/api/rebalancing", () => ({
  fetchOverallGoalRecommendation: vi.fn(),
}));

import { fetchOverallGoalRecommendation } from "@/api/rebalancing";
import ScenarioCompareCard from "@/components/invest/ScenarioCompareCard";

const points: DCAProjectionPoint[] = [
  { month: "2026-11", projected_krw: 0, actual_krw: 0, achievement_pct: null, has_data: true },
  { month: "2026-12", projected_krw: 0, actual_krw: 0, achievement_pct: null, has_data: true },
];

const timeline: GoalTimeline = {
  months_to_goal: 12,
  expected_goal_date: "2027-12",
  actual_expected_goal_date: null,
  current_progress_pct: 0,
  on_track: null,
  lead_lag_months: null,
  acceleration_scenarios: [
    {
      years_earlier: 1,
      new_expected_goal_date: "2026-12",
      required_monthly_deposit: 1_200_000,
      required_annual_deposit: 14_400_000,
      extra_monthly_deposit: 1_100_000,
      required_return_pct: null,
      extra_return_pct: null,
    },
  ],
};

function renderCard(overrides: { monthlyDepositAmount?: number | null } = {}) {
  return renderWithProviders(
    <MemoryRouter>
      <ScenarioCompareCard
        points={points}
        timeline={timeline}
        monthlyDepositAmount={
          "monthlyDepositAmount" in overrides ? overrides.monthlyDepositAmount : 100_000
        }
        goalAnnualReturnPct={0}
        goalAmount={1_200_000}
      />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.mocked(fetchOverallGoalRecommendation).mockReset();
  vi.mocked(fetchOverallGoalRecommendation).mockReturnValue(new Promise(() => {}));
});

describe("ScenarioCompareCard", () => {
  it("앞당기기와 직접 비교를 한 카드에 보여 준다(plans/267)", () => {
    renderCard();
    expect(screen.getByText("목표를 앞당기려면")).toBeInTheDocument();
    expect(screen.getByText("1년 앞당기기")).toBeInTheDocument();
    expect(screen.getByText("직접 바꿔 보기")).toBeInTheDocument();
  });

  it("설정값이 비면 직접 비교는 숨기고 앞당기기만 보여 준다", () => {
    renderCard({ monthlyDepositAmount: null });
    expect(screen.getByText("1년 앞당기기")).toBeInTheDocument();
    expect(screen.queryByText("직접 바꿔 보기")).toBeNull();
  });

  it("현재 설정과 시나리오의 달성 월을 비교한다", () => {
    renderCard();
    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(4);
    // 현재 설정: 월 10만·0% → 12개월
    expect(within(rows[1]!).getByText("2027년 12월")).toBeInTheDocument();
    // 시나리오 A 기본값: 적립 1.5배 → 8개월(4개월 빠름)
    expect(within(rows[2]!).getByText("2027년 8월")).toBeInTheDocument();
    expect(within(rows[2]!).getByText("4개월 빨라요")).toBeInTheDocument();
  });

  it("적립액을 바꾸면 결과가 다시 계산된다", () => {
    renderCard();
    const [depositA] = screen.getAllByLabelText("월 적립액");
    fireEvent.change(depositA!, { target: { value: "200000" } });
    const rows = screen.getAllByRole("row");
    expect(within(rows[2]!).getByText("2027년 6월")).toBeInTheDocument();
    expect(within(rows[2]!).getByText("6개월 빨라요")).toBeInTheDocument();
  });

  it("단위 버튼으로 더하고, 0원이면 못 닿는다고 알린다", () => {
    renderCard();
    const depositB = screen.getAllByLabelText("월 적립액")[1]!;
    fireEvent.change(depositB, { target: { value: "0" } });
    expect(screen.getByText("50년 안에 못 닿아요")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "+10만" })[1]!);
    expect(depositB).toHaveValue(100_000);
  });
});
