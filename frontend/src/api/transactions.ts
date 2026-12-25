import { apiDelete, apiGet, apiPost, apiPut } from "./client";
import { fetchAllPages } from "./fetchAllPages";
import type { TxType } from "@/constants/transaction";

export interface Transaction {
  id: string;
  account_id: string | null;
  transaction_type: TxType;
  /** 언제나 원화 — 합계·수익률은 이것만 쓴다 */
  amount: number;
  /** 달러로 들어온 거래의 원래 금액(plans/265) — 있으면 화면에 달러로 보인다 */
  amount_usd?: number | null;
  fee: number | null;
  transaction_date: string;
  ticker: string | null;
  /** 배당 종목명(표시용) — ticker는 종목코드. 예전 기록·판 종목은 null일 수 있다 */
  ticker_name?: string | null;
  notes: string | null;
  created_at: string;
  /** BROKER = 증권사 거래내역에서 자동으로 가져온 기록(plans/203) */
  source?: "MANUAL" | "BROKER";
}

export interface TransactionCreate {
  account_id?: string;
  transaction_type: TxType;
  amount: number;
  amount_usd?: number;
  fee?: number;
  transaction_date: string;
  ticker?: string;
  ticker_name?: string;
  notes?: string;
}

type TransactionListParams = {
  account_id?: string;
  year?: number;
  transaction_type?: string;
};

export const fetchTransactions = (
  params?: TransactionListParams & { skip?: number; limit?: number },
) => apiGet<Transaction[]>("/transactions", { params });

/** 조건에 맞는 거래 전체(페이지를 끝까지 이어 받음) — 화면에서 거르거나 더하는 목록용 */
export const fetchAllTransactions = (params?: TransactionListParams) =>
  fetchAllPages((page) => fetchTransactions({ ...params, ...page }));

export interface TransactionTotal {
  account_id: string | null;
  transaction_type: TxType;
  total_amount: number;
  count: number;
}

/** 계좌·유형별 거래 합계(서버 집계) — 필터는 목록과 같다 */
export const fetchTransactionSummary = (params?: { account_id?: string; year?: number }) =>
  apiGet<TransactionTotal[]>("/transactions/summary", { params });

export const createTransaction = (data: TransactionCreate) =>
  apiPost<Transaction>("/transactions", data);

/** 수정 — null은 "지움"이다(undefined는 전송되지 않아 기존 값 유지) */
export type TransactionUpdate = Partial<
  Omit<TransactionCreate, "amount_usd" | "fee" | "ticker" | "ticker_name" | "notes">
> & {
  amount_usd?: number | null;
  fee?: number | null;
  ticker?: string | null;
  ticker_name?: string | null;
  notes?: string | null;
};

export const updateTransaction = (id: string, data: TransactionUpdate) =>
  apiPut<Transaction>(`/transactions/${id}`, data);

export const deleteTransaction = (id: string) => apiDelete(`/transactions/${id}`);
