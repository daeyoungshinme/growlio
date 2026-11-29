/**
 * 화면·도구 사용 횟수 계측(plans/158 C) — 어떤 화면을 실제로 쓰는지 보고 정리 결정을 내리기 위한 내부 기록.
 * 메모리에 모았다가 묶어서 `POST /usage`로 보낸다(외부 분석 서비스 없음). 전송 실패는 버린다 — 화면에 영향 없음.
 * 키 형식은 백엔드 `schemas/usage.SCREEN_KEY_PATTERN`(한글·영문·숫자·공백·:/_-·, 60자)에 맞춘다.
 */
import { reportUsage } from "@/api/usage";
import {
  ALERT_TABS,
  ASSETS_TOP_TABS,
  ASSET_MANAGEMENT_TABS,
  INVEST_PLAN_TABS,
  PORTFOLIO_TABS,
  TAX_TABS,
} from "@/constants/tabs";
import { parseRebalancingTab } from "@/utils/rebalancingUrl";

const MAX_KEY_LENGTH = 60;
const MAX_EVENTS_PER_REPORT = 100;

const pending = new Map<string, number>();

function sanitizeKey(key: string): string {
  return key.replace(/[^\w가-힣 :/·-]/g, "_").slice(0, MAX_KEY_LENGTH);
}

/** 한 번 사용으로 센다. 도구는 `tool:<이름>`, 화면은 `screenKeyFromLocation` 값 */
export function trackUsage(key: string): void {
  const safe = sanitizeKey(key);
  if (!safe) return;
  pending.set(safe, (pending.get(safe) ?? 0) + 1);
}

/** 모은 횟수를 보내고 비운다. 실패하면 그 묶음은 버린다(계측이라 재시도하지 않음). */
export async function flushUsage(): Promise<void> {
  if (pending.size === 0) return;
  const events = [...pending.entries()]
    .slice(0, MAX_EVENTS_PER_REPORT)
    .map(([screen, count]) => ({ screen, count: Math.min(count, 1000) }));
  pending.clear();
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

function pick<T extends string>(value: string | null, allowed: readonly T[]): T {
  return allowed.includes(value as T) ? (value as T) : (allowed[0] as T);
}

/**
 * 라우트·탭 → 화면 키. 탭 값이 없으면 기본 탭으로 맞춰 같은 화면이 두 키로 갈리지 않게 한다.
 * 포트폴리오 id 같은 식별자는 넣지 않는다(화면 단위 집계).
 */
export function screenKeyFromLocation(pathname: string, search: string): string | null {
  const params = new URLSearchParams(search);
  switch (pathname) {
    case "/dashboard":
      return "home";
    case "/assets": {
      const tab = pick(params.get("tab"), ASSETS_TOP_TABS);
      if (tab === "계좌관리") {
        const atab = pick(params.get("atab"), ASSET_MANAGEMENT_TABS);
        return `assets:계좌관리:${atab}`;
      }
      return `assets:${tab}:${pick(params.get("portfolioTab"), PORTFOLIO_TABS)}`;
    }
    case "/invest-plan": {
      const tab = pick(params.get("tab"), INVEST_PLAN_TABS);
      return tab === "절세" ? `plan:절세:${pick(params.get("taxTab"), TAX_TABS)}` : `plan:${tab}`;
    }
    case "/rebalancing": {
      const { tab, mode } = parseRebalancingTab(params);
      return tab === "목표 조정" ? `rebalancing:${tab}:${mode}` : `rebalancing:${tab}`;
    }
    case "/settings":
      return "settings";
    case "/settings/notifications":
      return `notifications:${pick(params.get("atab"), ALERT_TABS)}`;
    default:
      return null;
  }
}
