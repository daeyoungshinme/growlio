import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { AlertModeSection } from "@/components/rebalancing/alertModal/AlertModeSection";
import type { RebalancingAlertFormState } from "@/hooks/useRebalancingAlertForm";

const form = (mode: "AUTO" | "NOTIFY", notifyTime = "08:30") =>
  ({
    mode,
    setMode: vi.fn(),
    notifyTime,
    setNotifyTime: vi.fn(),
  }) as unknown as RebalancingAlertFormState;

describe("AlertModeSection — 리포트 시각 노출 (plans/63 P4-1)", () => {
  it("AUTO 모드에서도 이탈 리포트 시각을 보여 준다", () => {
    render(
      <AlertModeSection
        form={form("AUTO")}
        targetAccountIsAutoEligible
        autoExecutionAccounts={[]}
      />,
    );
    expect(screen.getByText("이탈 리포트 시각 (KST)")).toBeDefined();
  });

  it("NOTIFY 모드는 종전처럼 알림 시각으로 표시한다", () => {
    render(
      <AlertModeSection
        form={form("NOTIFY")}
        targetAccountIsAutoEligible
        autoExecutionAccounts={[]}
      />,
    );
    expect(screen.getByText("알림 시각 (KST)")).toBeDefined();
  });

  it("서버가 쉬는 07:30 이전 시각은 고를 수 없다 (plans/169 C2)", () => {
    render(
      <AlertModeSection
        form={form("NOTIFY")}
        targetAccountIsAutoEligible
        autoExecutionAccounts={[]}
      />,
    );
    const times = screen.getAllByRole("option").map((o) => (o as HTMLOptionElement).value);
    expect(times[0]).toBe("07:30");
    expect(times[times.length - 1]).toBe("22:00");
  });
});
