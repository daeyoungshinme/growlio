import type { DipBuyReserveAccount } from "@/api/dipBuy";

/** 낙폭 추매 카드 공용 표기 */
export const fmtDrawdown = (pct: number | null) =>
  pct == null ? "확인 불가" : `${pct.toFixed(1)}%`;

/** 연동 계좌 잔액이 이보다 오래되면 동기화 안내 — 여윳돈이 실제 현금과 어긋났을 수 있다 */
const STALE_RESERVE_MS = 3 * 86_400_000;

/** 연동 계좌만 — 수기 계좌는 동기화가 없고 기준 시각이 마지막 수정이라 늘 오래돼 보인다(plans/177 A3) */
export function isStaleReserveAccount(account: DipBuyReserveAccount): boolean {
  if (account.is_manual) return false;
  return account.as_of == null || Date.now() - new Date(account.as_of).getTime() > STALE_RESERVE_MS;
}
