import { runWhenIdle } from "@/lib/idle";

/**
 * 하단 탭 페이지 청크 로더 — `App.tsx`의 `lazy()`와 내비 선행 로드가 같은 함수를 쓴다(plans/213 C1).
 * 탭을 누른 뒤에야 "청크 다운로드 → 마운트 → 쿼리 시작"을 차례로 기다리던 것을, 누르는 순간(pointerdown)과
 * 부팅 뒤 유휴 시간에 미리 받아 둔다. 같은 모듈의 `import()`는 한 번만 받는다.
 */

/** 자산 탭 기본 하위 페이지 — `?tab=`이 없거나 투자현황이면 PortfolioPage */
function assetsSubpage(search: string): Promise<unknown> {
  const tab = new URLSearchParams(search).get("tab");
  return tab && tab !== "투자현황"
    ? import("@/pages/AssetManagementPage")
    : import("@/pages/PortfolioPage");
}

/** 자산 탭은 lazy가 2단이라(AssetsPage → 하위 페이지) 하위 페이지를 함께 받는다 — 부모 청크를 받은 뒤에야 시작하지 않게 */
export function loadAssetsPage(search: string = window.location.search) {
  void assetsSubpage(search).catch(() => {});
  return import("@/pages/AssetsPage");
}

const ROUTE_CHUNKS: Record<string, () => Promise<unknown>> = {
  "/dashboard": () => import("@/pages/DashboardPage"),
  "/assets": () => loadAssetsPage(""),
  "/rebalancing": () => import("@/pages/RebalancingPage"),
  "/invest-plan": () => import("@/pages/InvestPlanPage"),
  "/settings": () => import("@/pages/SettingsPage"),
};

/** 내비 항목 경로의 페이지 청크를 미리 받는다(실패는 무시 — 실제 이동 때 다시 시도된다) */
export function preloadRoute(path: string): void {
  void ROUTE_CHUNKS[path]?.().catch(() => {});
}

/** 부팅 뒤 유휴 시간에 하단 탭 청크를 모두 받아 둔다 — 첫 탭 이동의 청크 대기를 없앤다. 데이터는 받지 않는다 */
export function preloadAllRoutesWhenIdle(): void {
  runWhenIdle(() => Object.keys(ROUTE_CHUNKS).forEach(preloadRoute), 5000, 3000);
}
