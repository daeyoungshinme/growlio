import { describe, it, expect } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";
import ScenarioCompareCard from "@/components/invest/ScenarioCompareCard";
import type { DCAProjectionPoint } from "@/api/invest";

const points: DCAProjectionPoint[] = [
  { month: "2026-11", projected_krw: 0, actual_krw: 0, achievement_pct: null, has_data: true },
  { month: "2026-12", projected_krw: 0, actual_krw: 0, achievement_pct: null, has_data: true },
];

function renderCard() {
  return render(
    <ScenarioCompareCard
      points={points}
      monthlyDepositAmount={100_000}
      goalAnnualReturnPct={0}
      goalAmount={1_200_000}
    />,
  );
}

describe("ScenarioCompareCard", () => {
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
