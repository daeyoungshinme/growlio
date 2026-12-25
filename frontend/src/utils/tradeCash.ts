import type { AssetAccount } from "@/api/assets";
import type { TradeSide } from "@/api/trades";

export interface TradeCashInput {
  side: TradeSide;
  qty: number;
  /** 원화 단가 — 해외도 원화로 환산된 값 */
  price_krw: number;
  /** 수수료 + 거래세(원) */
  fee?: number | null;
}

/** 매매가 예수금에 주는 원화 변화 — 매수는 (수량×단가+수수료)만큼 줄고, 매도는 (수량×단가−수수료)만큼 는다 */
export function tradeCashKrw(t: TradeCashInput): number {
  const gross = t.qty * t.price_krw;
  const fee = t.fee ?? 0;
  return t.side === "BUY" ? -(gross + fee) : gross - fee;
}

/**
 * 매매 기록을 저장한 뒤 예수금에 반영을 제안할 원화 변화 — 새 기록은 전액, 수정은 수정 전후 차액만.
 * 수정 때 전액을 제안하면 메모만 고쳐도 이미 반영한 금액이 이중으로 빠진다(입출금의 `depositDeltaAfterEdit`와 같은 규칙).
 */
export function tradeCashChange(previous: TradeCashInput | null, next: TradeCashInput): number {
  const diff = tradeCashKrw(next) - (previous ? tradeCashKrw(previous) : 0);
  return Math.round(diff * 100) / 100;
}

/**
 * 매매 뒤 예수금 반영을 물을 계좌인가 — 수기 입력 계좌만.
 * 증권사 연동 계좌의 예수금은 동기화가 증권사 값으로 덮고, 이미 체결된 매매가 들어 있어 더하면 이중 차감된다.
 */
export function asksTradeDepositReflect(account: AssetAccount | undefined): boolean {
  return account?.data_source === "MANUAL";
}

/** 원화 변화를 달러로 — 해외 매매는 달러 예수금에 반영한다. 센트 반올림, 환율이 없으면 null */
export function tradeCashUsd(cashKrw: number, usdKrw: number | null | undefined): number | null {
  if (!usdKrw || usdKrw <= 0) return null;
  return Math.round((cashKrw / usdKrw) * 100) / 100;
}
