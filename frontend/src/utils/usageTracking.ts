/**
 * 화면·도구 사용 횟수 계측(plans/158 C) — 어떤 화면을 실제로 쓰는지 보고 정리 결정을 내리기 위한 내부 기록.
 * 메모리에 모았다가 묶어서 `POST /usage`로 보낸다(외부 분석 서비스 없음). 전송 실패는 버린다 — 화면에 영향 없음.
 * 키 형식은 백엔드 `schemas/usage.SCREEN_KEY_PATTERN`(한글·영문·숫자·공백·:/_-·, 60자)에 맞춘다.
 */
import { reportUsage } from "@/api/usage";
import {
  ALERT_TABS,
  MARKET_ALERT_SECTION,
  ASSETS_TOP_TABS,
  ASSET_MANAGEMENT_TABS,
  INVEST_PLAN_TABS,
  PORTFOLIO_TABS,
  TAX_TABS,
} from "@/constants/tabs";
import {
  isLegacyAlertHistoryTab,
  legacyAssetsTaxRedirect,
  legacyHistorySegment,
  legacyInvestPlanTab,
} from "@/utils/legacyTabRedirect";
import { parseRebalancingTab } from "@/utils/rebalancingUrl";

const MAX_KEY_LENGTH = 60;
const MAX_EVENTS_PER_REPORT = 100;

/** 백엔드 `schemas/usage.SCREEN_KEY_PATTERN`이 받는 키 — 밖의 키가 하나라도 섞이면 묶음 전체가 422로 버려진다 */
const USAGE_KEY_EXACT = new Set(["home", "settings"]);
const USAGE_KEY_PREFIXES = ["assets:", "plan:", "rebalancing:", "notifications:", "tool:"];

function isAllowedKey(key: string): boolean {
  return (
    USAGE_KEY_EXACT.has(key) ||
    USAGE_KEY_PREFIXES.some((p) => key.startsWith(p) && key.length > p.length)
  );
}

const pending = new Map<string, number>();

function sanitizeKey(key: string): string {
  return key.replace(/[^\w가-힣 :/·-]/g, "_").slice(0, MAX_KEY_LENGTH);
}

/** 한 번 사용으로 센다. 도구는 `tool:<이름>`, 화면은 `screenKeyFromLocation` 값 */
export function trackUsage(key: string): void {
  const safe = sanitizeKey(key);
  if (!safe || !isAllowedKey(safe)) return;
  pending.set(safe, (pending.get(safe) ?? 0) + 1);
}

/** 모은 횟수를 보내고 비운다. 실패하면 그 묶음은 버린다(계측이라 재시도하지 않음). */
export async function flushUsage(): Promise<void> {
  if (pending.size === 0) return;
  // 한 번에 100개까지만 보내고 나머지는 다음 전송으로 남긴다(전부 비우면 101번째부터 사라진다)
  const batch = [...pending.entries()].slice(0, MAX_EVENTS_PER_REPORT);
  for (const [screen] of batch) pending.delete(screen);
  const events = batch.map(([screen, count]) => ({ screen, count: Math.min(count, 1000) }));
  try {
    await reportUsage(events);
  } catch {
    // 계측 실패는 사용자에게 알리지 않는다
  }
}

/** 테스트 전용 — 모듈 상태 초기화 */
export function resetUsageForTest(): void {
  pending.clear();
}

/** 테스트 전용 — 아직 보내지 않은 횟수 */
export function pendingUsageForTest(): Record<string, number> {
  return Object.fromEntries(pending);
}

/** 값이 없으면 기본(첫) 탭, 목록에 있으면 그 값, 모르는 값이면 null — 페이지가 고쳐 쓸 URL은 세지 않는다 */
function pick<T extends string>(value: string | null, allowed: readonly T[]): T | null {
  if (value === null) return allowed[0] as T;
  return allowed.includes(value as T) ? (value as T) : null;
}

/**
 * 라우트·탭 → 화면 키. 탭 값이 없으면 기본 탭으로 맞춰 같은 화면이 두 키로 갈리지 않게 한다.
 * 옛 링크·모르는 탭 값은 null — 페이지가 `replace`로 URL을 고친 뒤 그 값으로 한 번만 센다(먼저 기본 탭으로 세면
 * 같은 방문이 두 번, 그중 하나는 엉뚱한 화면으로 기록된다 — plans/159 C3).
 * 포트폴리오 id 같은 식별자는 넣지 않는다(화면 단위 집계).
 */
export function screenKeyFromLocation(pathname: string, search: string, hash = ""): string | null {
  const params = new URLSearchParams(search);
  switch (pathname) {
    case "/dashboard":
      return "home";
    case "/assets": {
      if (legacyAssetsTaxRedirect(params)) return null;
      const tab = pick(params.get("tab"), ASSETS_TOP_TABS);
      if (tab === null) return null;
      if (tab === "계좌관리") {
        if (legacyHistorySegment(params.get("atab"))) return null;
        const atab = pick(params.get("atab"), ASSET_MANAGEMENT_TABS);
        return atab && `assets:계좌관리:${atab}`;
      }
      const portfolioTab = pick(params.get("portfolioTab"), PORTFOLIO_TABS);
      return portfolioTab && `assets:${tab}:${portfolioTab}`;
    }
    case "/invest-plan": {
      if (legacyInvestPlanTab(params.get("tab"), hash)) return null;
      const tab = pick(params.get("tab"), INVEST_PLAN_TABS);
      if (tab === null) return null;
      if (tab !== "절세") return `plan:${tab}`;
      const taxTab = pick(params.get("taxTab"), TAX_TABS);
      return taxTab && `plan:절세:${taxTab}`;
    }
    case "/rebalancing": {
      const { tab, mode } = parseRebalancingTab(params);
      return tab === "목표 조정" ? `rebalancing:${tab}:${mode}` : `rebalancing:${tab}`;
    }
    case "/settings":
      return "settings";
    // 수신함은 예전 "발송 이력" 탭 키를 그대로 쓴다 — 사용 기록이 화면 이동(plans/268 A) 전후로 이어지게
    case "/settings/inbox":
      return "notifications:발송 이력";
    case "/settings/notifications": {
      // 옛 "발송 이력" 링크는 수신함으로 보낸 뒤 그쪽에서 센다
      if (isLegacyAlertHistoryTab(params.get("atab"))) return null;
      // 발송된 링크의 특수값 — 탭이 아니라 시장 모니터링 카드를 펼친 화면
      if (params.get("atab") === MARKET_ALERT_SECTION) return "notifications:시장 모니터링";
      const atab = pick(params.get("atab"), ALERT_TABS);
      return atab && `notifications:${atab}`;
    }
    default:
      return null;
  }
}
