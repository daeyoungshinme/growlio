/**
 * 보조 도구 사용 횟수는 펼칠 때만 센다 — 열림 상태가 저장되므로 "열려 있음"을 세면 방문마다 잡힌다 (plans/159 C1).
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import { pendingUsageForTest, resetUsageForTest } from "@/utils/usageTracking";

vi.mock("@/hooks/useTacticalAllocation", () => ({
  useTacticalBacktest: () => ({ data: undefined, isLoading: false, isError: false, error: null }),
}));
vi.mock("@/api/usage", () => ({ reportUsage: vi.fn() }));

import TacticalBacktestSection from "@/components/rebalancing/TacticalBacktestSection";

const KEY = "growlio:rebalancing:tactical-backtest-open";

describe("TacticalBacktestSection 사용 횟수", () => {
  beforeEach(() => {
    resetUsageForTest();
    localStorage.clear();
  });

  it("저장된 열림 상태로 마운트되면 세지 않는다", () => {
    localStorage.setItem(KEY, "true");
    renderWithProviders(<TacticalBacktestSection portfolioId="p1" />);
    expect(pendingUsageForTest()).toEqual({});
  });

  it("펼칠 때만 한 번 세고 접을 때는 세지 않는다", () => {
    renderWithProviders(<TacticalBacktestSection portfolioId="p1" />);
    const header = screen.getByRole("button", { name: /규칙 백테스트/ });
    fireEvent.click(header); // 펼침
    fireEvent.click(header); // 접힘
    expect(pendingUsageForTest()).toEqual({ "tool:전술 백테스트": 1 });
  });
});
