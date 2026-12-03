import type { ExecutionResult, KisBalancePosition } from "@/api/rebalancing";

export type Phase = "confirm" | "executing" | "result";
export type BalanceLoadState = "idle" | "loading" | "loaded" | "error" | "not_found";
export type OrderType = "MARKET" | "LIMIT";
export type Strategy = "FULL" | "BUY_ONLY" | "TWO_PHASE";
export type PriceLoadState = "idle" | "loading" | "loaded" | "error";

export interface CashAnalysis {
  deposit: number | null;
  isOrderableKnown: boolean;
  sellProceeds: number | null;
  totalAvailable: number | null;
  buyCost: number | null;
  surplus: number | null;
  /** 달러 예수금(실시간 잔고). null = 모름(조회 전·해외 조회 실패) */
  depositUsd: number | null;
  /** 키움 원화주문 계좌 — 달러가 모자란 해외 매수를 증권사가 원화로 결제한다 */
  krwOverseasOrder: boolean;
  /**
   * 키움·메리츠 계좌의 통화별 판정(plans/140·166). null이면 판정하지 않음(KIS·달러/환율/시세 모름) — 그때
   * deposit·buyCost는 예전처럼 원화 환산 합계다. 값이 있으면 deposit·sellProceeds·buyCost는 국내(원화) 몫이고
   * 원화주문 계좌는 buyCost에 달러 부족분의 원화 환산(`krwForUsdShortfall`)이 더해진다.
   */
  usd: {
    /** 달러 예수금 + 해외 매도 예상 대금(달러) */
    available: number;
    /** 선택한 해외 매수에 필요한 달러 */
    required: number;
    /** 모자란 달러(0 이상) */
    shortfall: number;
    /** 원화주문 계좌가 부족분을 원화로 낼 때 드는 원화(일반 계좌는 0 — 그 주문은 건너뛴다) */
    krwForUsdShortfall: number;
    /** 원화주문을 켤 수 있는 증권사(키움) — 부족 안내 문구용 */
    krwOrderSupported: boolean;
  } | null;
}

export interface GlobalCashSummary {
  totalDeposit: number | null;
  totalSellProceeds: number | null;
  totalBuyCost: number | null;
  totalAvailable: number | null;
  surplus: number | null;
  isInsufficient: boolean;
  balancesLoaded: boolean;
}

export interface ExecutionState {
  liveBalances: Record<string, KisBalancePosition[]>;
  /** 해외 잔고 조회가 실패한 계좌 — 해외 종목 수량은 실시간 잔고 대신 마지막 동기화 값을 쓴다 */
  overseasUnknown: Record<string, boolean>;
  balanceState: Record<string, BalanceLoadState>;
  depositKrw: Record<string, number>;
  orderableKrw: Record<string, number>;
  /** 실시간 잔고의 달러 예수금 — 해외 조회가 실패한 계좌는 없다 */
  depositUsd: Record<string, number>;
  priceState: PriceLoadState;
  priceLoadProgress: { loaded: number; total: number };
  livePricesKrw: Record<string, number>;
  livePricesUsd: Record<string, number>;
  priceRetrying: Set<string>;
  globalUsdRate: number | null;
  orderType: OrderType;
  strategy: Strategy;
  limitPriceOverrides: Record<string, number>;
  qtyOverrides: Record<string, number>;
  buyAccounts: Record<string, string[]>;
  selected: Set<string>;
  phase: Phase;
  results: ExecutionResult[];
  errorMsg: string | null;
  /** 주문 접수 여부를 모르는 실패(타임아웃·네트워크·5xx·중복) — 이력을 확인하기 전엔 다시 실행하지 못한다 */
  executionUncertain: boolean;
  confirmed: boolean;
}

export type ExecutionAction =
  | { type: "BALANCES_START"; accountIds: string[] }
  | {
      type: "BALANCES_LOADED";
      balances: Record<string, KisBalancePosition[]>;
      deposits: Record<string, number>;
      orderables: Record<string, number>;
      depositsUsd: Record<string, number>;
      overseasUnknown: Record<string, boolean>;
      states: Record<string, BalanceLoadState>;
    }
  | { type: "BALANCES_ERROR"; accountIds: string[] }
  | { type: "BALANCE_LOADING"; accountId: string }
  | {
      type: "BALANCE_LOADED";
      accountId: string;
      positions: KisBalancePosition[];
      deposit: number;
      orderable: number | null;
      depositUsd: number | null;
      overseasUnknown: boolean;
    }
  | { type: "BALANCE_ERROR"; accountId: string; is404: boolean }
  | { type: "PRICES_START"; total: number }
  | { type: "PRICES_PROGRESS"; loaded: number }
  | {
      type: "PRICES_DONE";
      krw: Record<string, number>;
      usd: Record<string, number>;
      usdRate: number | null;
    }
  | { type: "PRICE_RETRY_START"; ticker: string }
  | {
      type: "PRICE_RETRY_DONE";
      ticker: string;
      krw?: number;
      usd?: number;
      usdRate?: number | null;
    }
  | { type: "PRICE_RETRY_ERROR"; ticker: string }
  | { type: "SET_ORDER_TYPE"; orderType: OrderType }
  | { type: "SET_STRATEGY"; strategy: Strategy }
  | { type: "SET_LIMIT_PRICE"; key: string; price: number }
  /** max: 매도 행의 보유 수량 — 입력값을 그 이하로 자른다(input max는 브라우저가 강제하지 않음) */
  | { type: "SET_QTY"; key: string; qty: number; max?: number }
  | { type: "SET_QTY_AND_SELECT"; key: string; qty: number }
  | { type: "TOGGLE_SELECTED"; key: string }
  /**
   * ticker: 분석 행(대표) 종목 — buyAccounts의 키. rowTicker: 그 계좌에서 실제로 사는 종목(ISA·연금의 국내 대체) —
   * 수량·선택 키(orderKey)는 이 종목 기준이다. 대체가 없으면 생략(plans/80 A3).
   */
  | { type: "ADD_BUY_ACCOUNT"; ticker: string; accountId: string; rowTicker?: string }
  | { type: "REMOVE_BUY_ACCOUNT"; ticker: string; accountId: string; rowTicker?: string }
  | { type: "EXECUTE_START" }
  | { type: "EXECUTE_SUCCESS"; results: ExecutionResult[] }
  | { type: "EXECUTE_ERROR"; msg: string; uncertain?: boolean }
  | { type: "CONFIRM_CLICK" }
  | { type: "UNCONFIRM" }
  | { type: "BULK_SET_QTY"; entries: Array<{ key: string; qty: number }> };
