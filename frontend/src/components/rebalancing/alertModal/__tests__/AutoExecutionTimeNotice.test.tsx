import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import type { RebalancingAlertFormState } from "@/hooks/useRebalancingAlertForm";
import { AutoExecutionTimeNotice } from "../AutoExecutionTimeNotice";

const form = (over: Partial<RebalancingAlertFormState>) =>
  ({
    autoExecutionTime: "16:00",
    buyWaitMinutes: 10,
    isDcaPreset: true,
    dcaAmountKrw: null,
    ...over,
  }) as unknown as RebalancingAlertFormState;

describe("AutoExecutionTimeNotice (plans/169 C3)", () => {
  it("예수금 전체 매수(금액 없음)는 일반 자동 실행처럼 장 시간을 안내한다", () => {
    render(<AutoExecutionTimeNotice form={form({})} />);
    expect(screen.getByRole("status").textContent).toContain("모두 닫혀 있어");
  });

  it("정액 적립은 다음 개장까지 기다리므로 안내하지 않는다", () => {
    render(<AutoExecutionTimeNotice form={form({ dcaAmountKrw: 500_000 })} />);
    expect(screen.queryByRole("status")).toBeNull();
  });
});
