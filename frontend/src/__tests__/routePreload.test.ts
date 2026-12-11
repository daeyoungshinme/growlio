import { describe, expect, it, vi } from "vitest";

const loaded: string[] = [];
vi.mock("@/pages/DashboardPage", () => (loaded.push("dashboard"), { default: () => null }));
vi.mock("@/pages/AssetsPage", () => (loaded.push("assets"), { default: () => null }));
vi.mock("@/pages/PortfolioPage", () => (loaded.push("portfolio"), { default: () => null }));
vi.mock(
  "@/pages/AssetManagementPage",
  () => (loaded.push("asset-management"), { default: () => null }),
);
vi.mock("@/pages/RebalancingPage", () => (loaded.push("rebalancing"), { default: () => null }));
vi.mock("@/pages/InvestPlanPage", () => (loaded.push("invest-plan"), { default: () => null }));
vi.mock("@/pages/SettingsPage", () => (loaded.push("settings"), { default: () => null }));

const { loadAssetsPage, preloadRoute } = await import("@/lib/routePreload");

const settle = () => new Promise((r) => setTimeout(r, 0));

describe("routePreload (plans/213 C1·C2)", () => {
  it("자산 탭은 부모와 기본 하위 페이지(투자현황)를 함께 받는다", async () => {
    await loadAssetsPage("");
    await settle();
    expect(loaded).toEqual(expect.arrayContaining(["assets", "portfolio"]));
    expect(loaded).not.toContain("asset-management");
  });

  it("계좌관리로 들어오면 그 하위 페이지를 받는다", async () => {
    await loadAssetsPage("?tab=계좌관리");
    await settle();
    expect(loaded).toContain("asset-management");
  });

  it("내비 경로의 페이지 청크를 미리 받고, 모르는 경로는 무시한다", async () => {
    preloadRoute("/rebalancing");
    preloadRoute("/unknown");
    await settle();
    expect(loaded).toContain("rebalancing");
  });
});
