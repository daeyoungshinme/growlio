import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useNavigate } from "react-router-dom";
import { useUsageTracking } from "@/hooks/useUsageTracking";
import { pendingUsageForTest, resetUsageForTest } from "@/utils/usageTracking";

vi.mock("@/api/usage", () => ({ reportUsage: vi.fn().mockResolvedValue(undefined) }));

const TARGETS = ["/rebalancing?rtab=진단&portfolioId=p1", "/rebalancing?rtab=이력", "/dashboard"];

function Probe() {
  useUsageTracking();
  const navigate = useNavigate();
  return (
    <>
      {TARGETS.map((to) => (
        <button key={to} type="button" onClick={() => navigate(to)}>
          {to}
        </button>
      ))}
    </>
  );
}

describe("useUsageTracking", () => {
  beforeEach(() => resetUsageForTest());

  it("화면이 바뀔 때만 센다 — 같은 화면 안의 URL 변경은 무시", () => {
    render(
      <MemoryRouter initialEntries={["/rebalancing?rtab=진단"]}>
        <Probe />
      </MemoryRouter>,
    );
    for (const to of TARGETS) fireEvent.click(screen.getByRole("button", { name: to }));
    expect(pendingUsageForTest()).toEqual({
      "rebalancing:진단": 1,
      "rebalancing:이력": 1,
      home: 1,
    });
  });
});
