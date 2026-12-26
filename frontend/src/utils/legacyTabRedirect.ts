/**
 * 탭 구조 개편(plans/50)으로 위치가 바뀐 옛 딥링크를 새 위치로 옮긴다.
 * 이메일·푸시·외부에 저장된 링크가 계속 살아 있어야 하므로 리다이렉트로 유지한다.
 *
 * - `/assets?portfolioTab=세금[&taxTab=..][&account=..]` → `/invest-plan?tab=절세[&taxTab=..][&taxAccount=..]`
 * - `/assets?tab=계좌관리&atab=입출금·배당` → `atab=내역&history=현금 흐름`
 * - `/assets?tab=계좌관리&atab=기간별 매수` → `atab=내역&history=매수 내역`
 * - `/invest-plan?tab=적립 계획#fx-plan` → `tab=환전`(환전 계획이 적립 탭 카드에서 별도 탭으로, plans/149)
 * - `/settings/notifications?atab=발송 이력` → `/settings/inbox`(수신함이 알림 설정 탭에서 별도 화면으로, plans/268)
 */
import type { AccountHistorySegment, InvestPlanTab } from "@/constants/tabs";

// 옛 링크의 taxTab·account는 사용자 URL 값이라 인코딩해야 해서 비인코딩 빌더(tabUrl.ts)를 쓰지 않는다
export function legacyAssetsTaxRedirect(searchParams: URLSearchParams): string | null {
  if (searchParams.get("portfolioTab") !== "세금") return null;
  const next = new URLSearchParams({ tab: "절세" satisfies InvestPlanTab });
  const taxTab = searchParams.get("taxTab");
  if (taxTab) next.set("taxTab", taxTab);
  const account = searchParams.get("account");
  if (account) next.set("taxAccount", account);
  return `/invest-plan?${next.toString()}`;
}

const LEGACY_HISTORY_ATABS: Record<string, AccountHistorySegment> = {
  "입출금·배당": "현금 흐름",
  "기간별 매수": "매수 내역",
};

/** 옛 계좌관리 하위탭(atab)이면 새 "내역" 탭의 세그먼트 이름을, 아니면 null을 돌려준다. */
export function legacyHistorySegment(atab: string | null): AccountHistorySegment | null {
  return atab ? (LEGACY_HISTORY_ATABS[atab] ?? null) : null;
}

/** 옛 환전 계획 링크(적립 계획 탭 + `#fx-plan` 해시)면 "환전" 탭을, 아니면 null을 돌려준다. */
export function legacyInvestPlanTab(tab: string | null, hash: string): InvestPlanTab | null {
  return tab === ("적립 계획" satisfies InvestPlanTab) && hash === "#fx-plan" ? "환전" : null;
}

/** 옛 알림 설정 "발송 이력" 탭 값인지 — 수신함이 별도 화면(`/settings/inbox`)으로 옮겨졌다(plans/268 A) */
export function isLegacyAlertHistoryTab(atab: string | null): boolean {
  return atab === "발송 이력";
}
