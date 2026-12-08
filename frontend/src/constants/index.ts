export const ASSET_TYPE_LABELS: Record<string, string> = {
  BANK_ACCOUNT: "통장잔고",
  DEPOSIT: "예금/적금",
  STOCK_KIS: "주식 (KIS)",
  STOCK_KIWOOM: "주식 (키움)",
  STOCK_TOSS: "주식 (토스)",
  STOCK_MERITZ: "주식 (메리츠)",
  STOCK_OTHER: "주식 (타증권사)",
  CASH_OTHER: "예수금 (기타)",
  CASH_STOCK: "예수금 (증권계좌)",
  OTHER: "기타",
  REAL_ESTATE: "부동산",
};

export const STOCK_TYPE_LABELS: Record<string, string> = {
  STOCK_KIS: "KIS",
  STOCK_KIWOOM: "키움",
  STOCK_TOSS: "토스",
  STOCK_MERITZ: "메리츠",
  STOCK_OTHER: "타증권사",
  CASH_OTHER: "예수금",
};

export const BANK_TYPE_LABELS: Record<string, string> = {
  BANK_ACCOUNT: "입출금",
  DEPOSIT: "예·적금",
  CASH_OTHER: "현금/기타",
};

export const STOCK_TYPES: string[] = [
  "STOCK_KIS",
  "STOCK_KIWOOM",
  "STOCK_TOSS",
  "STOCK_MERITZ",
  "STOCK_OTHER",
];
/** 실시간 잔고 조회·리밸런싱 진단 대상 브로커 계좌 asset_type (주문 실행은 아래 ORDER_EXECUTABLE_ASSET_TYPES) */
export const BROKER_BALANCE_ASSET_TYPES: string[] = [
  "STOCK_KIS",
  "STOCK_KIWOOM",
  "STOCK_TOSS",
  "STOCK_MERITZ",
];
/** 리밸런싱 주문을 실제로 실행할 수 있는 브로커 계좌 asset_type — 토스 제외(주문 미구현).
 * 백엔드 constants.ORDER_EXECUTABLE_ASSET_TYPES와 동일 집합 유지. */
export const ORDER_EXECUTABLE_ASSET_TYPES: string[] = ["STOCK_KIS", "STOCK_KIWOOM", "STOCK_MERITZ"];
/** 자동 실행(AUTO 리밸런싱·정액 적립)이 쓸 수 있는 계좌 — 새 증권사는 실계좌 검증 뒤에 넣는다.
 * 백엔드 constants.AUTO_EXECUTABLE_ASSET_TYPES와 동일 집합 유지. */
export const AUTO_EXECUTABLE_ASSET_TYPES: string[] = ["STOCK_KIS", "STOCK_KIWOOM", "STOCK_MERITZ"];
/** 모의투자가 있는 증권사 계좌 — 백엔드 constants.MOCK_CAPABLE_ASSET_TYPES와 동일 집합 유지. */
export const MOCK_CAPABLE_ASSET_TYPES: string[] = ["STOCK_KIS", "STOCK_KIWOOM"];
/** 해외 상장 종목을 살 수 없는 절세 계좌 tax_type — 백엔드 constants.TAX_DEFERRED_TAX_TYPES와 동일 집합 유지. */
export const TAX_DEFERRED_TAX_TYPES: string[] = ["ISA", "PENSION_SAVINGS", "IRP"];
export const BANK_TYPES: string[] = ["BANK_ACCOUNT", "DEPOSIT", "CASH_OTHER", "CASH_STOCK"];
/** 브로커 API 연동으로 데이터 동기화가 가능한 data_source 값 */
export const SYNCABLE_DATA_SOURCES: string[] = ["KIS_API", "KIWOOM_API", "TOSS_API", "MERITZ_API"];
export const REAL_ESTATE_TYPES: string[] = ["REAL_ESTATE"];

export { DOMESTIC_MARKETS } from "./markets";
