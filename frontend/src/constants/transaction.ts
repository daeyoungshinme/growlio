import { fmtKrw } from "@/utils/format";

export const TX_TYPES = ["DEPOSIT", "WITHDRAWAL", "DIVIDEND", "INTEREST"] as const;
export type TxType = (typeof TX_TYPES)[number];

export const isValidTxType = (val: unknown): val is TxType => TX_TYPES.includes(val as TxType);

const CURRENCY_TYPES = ["KRW", "USD"] as const;
/** 통화 택일 `SegmentedControl` 옵션 */
export const CURRENCY_OPTIONS = CURRENCY_TYPES.map((c) => ({ value: c, label: c }));

export const TX_LABELS: Record<string, string> = {
  DEPOSIT: "입금",
  WITHDRAWAL: "출금",
  DIVIDEND: "배당",
  INTEREST: "이자",
};

/** 입출금·배당 기록 삭제 확인 문구 — 어떤 기록이 지워지는지 날짜·유형·금액으로 보여준다. */
/** 행 버튼 이름("… 수정"/"… 삭제") — "수정"만이면 스크린리더가 어느 거래인지 구분하지 못한다 */
export function txRowLabel(tx: {
  transaction_date: string;
  transaction_type: string;
  amount: number;
}): string {
  return `${tx.transaction_date} ${TX_LABELS[tx.transaction_type] ?? tx.transaction_type} ${fmtKrw(tx.amount)}`;
}

/** 배당 종목 표시 — 이름이 있으면 "삼성전자 (005930)", 예전 기록·판 종목은 저장된 값 그대로 */
export function txTickerLabel(tx: { ticker: string | null; ticker_name?: string | null }): string {
  if (!tx.ticker) return "";
  if (tx.ticker_name && tx.ticker_name !== tx.ticker) return `${tx.ticker_name} (${tx.ticker})`;
  return tx.ticker;
}

export function txDeleteConfirmMessage(tx: {
  transaction_date: string;
  transaction_type: string;
  amount: number;
  source?: string;
}): string {
  const label = TX_LABELS[tx.transaction_type] ?? tx.transaction_type;
  const base = `${tx.transaction_date} ${label} ${fmtKrw(tx.amount)} 기록을 삭제할까요? 삭제하면 되돌릴 수 없어요.`;
  // 지운 자동 기록은 다음 동기화가 다시 가져오지 않는다(plans/203)
  return tx.source === "BROKER" ? `${base} 증권사에서 다시 가져오지도 않아요.` : base;
}

export const TX_COLORS: Record<string, string> = {
  DEPOSIT: "text-blue-600",
  WITHDRAWAL: "text-red-500",
  DIVIDEND: "text-green-600",
  INTEREST: "text-teal-600",
};
