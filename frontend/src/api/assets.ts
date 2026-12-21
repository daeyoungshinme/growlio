import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from "./client";
import type { AssetClass, IndexRegion } from "./settings";

export interface RealEstateDetails {
  address?: string;
  property_type?: string; // 아파트|오피스텔|상가|토지|단독주택|기타
  purchase_price_krw?: number;
  purchase_date?: string; // YYYY-MM-DD
  mortgage_balance_krw?: number;
}

export interface AssetAccount {
  id: string;
  name: string;
  asset_type: string;
  data_source: string;
  institution: string | null;
  kis_account_no: string | null;
  kiwoom_account_no: string | null;
  toss_account_no?: string | null;
  meritz_account_no?: string | null;
  is_mock_mode: boolean;
  manual_amount: number | null;
  manual_currency: string;
  manual_updated_at: string | null;
  deposit_krw: number | null;
  deposit_usd: number | null;
  real_estate_details: RealEstateDetails | null;
  include_in_total: boolean;
  /** 키움 원화주문 서비스 신청 계좌 — 해외 매수를 원화로 결제(자동 환전) */
  krw_overseas_order?: boolean;
  is_active: boolean;
  sort_order: number;
  notes: string | null;
  created_at: string;
  has_own_kis_credentials: boolean;
  has_own_kiwoom_credentials: boolean;
  has_own_toss_credentials?: boolean;
  has_own_meritz_credentials?: boolean;
  target_portfolio_id?: string | null;
  tax_type?: AccountTaxType;
  investment_horizon?: InvestmentHorizon | null;
  isa_open_date?: string | null;
  isa_type?: IsaType | null;
  isa_manual_cumulative_pnl_krw?: number | null;
  isa_baseline_captured_at?: string | null;
  last_synced_at?: string | null;
  last_sync_error?: string | null;
  /** 지금 접속한 서버가 이 계좌의 증권사 API를 부르지 않음(운영의 키움 — 동기화·주문은 로컬 PC에서만) */
  sync_paused?: boolean;
  /** 증권사 입출금·배당 자동 가져오기(plans/203). supported는 이 증권사가 지원하는지 */
  tx_import_enabled?: boolean;
  tx_import_since?: string | null;
  tx_imported_at?: string | null;
  tx_import_supported?: boolean;
  /** 달러 평균 환전 환율(plans/228) — BROKER(환전 내역으로 계산) | MANUAL(직접 입력) */
  fx_avg_rate?: number | null;
  fx_avg_rate_source?: "BROKER" | "MANUAL" | null;
  fx_history_supported?: boolean;
  /** 매매 수수료율(%, plans/236) — 매매 기록 수수료 자동 계산 */
  trade_fee_pct_domestic?: number | null;
  trade_fee_pct_overseas?: number | null;
}

// GENERAL: 일반 | ISA: ISA | PENSION_SAVINGS: 연금저축 | IRP: IRP | OVERSEAS_DEDICATED: 해외전용
export type AccountTaxType = "GENERAL" | "ISA" | "PENSION_SAVINGS" | "IRP" | "OVERSEAS_DEDICATED";

export type InvestmentHorizon = "SHORT_TERM" | "MID_TERM" | "LONG_TERM";

// GENERAL: 일반형(비과세 200만원) | PREFERENTIAL: 서민형·농어민형(비과세 400만원)
export type IsaType = "GENERAL" | "PREFERENTIAL";

export const ACCOUNT_TAX_TYPE_LABELS: Record<AccountTaxType, string> = {
  GENERAL: "일반",
  ISA: "ISA",
  PENSION_SAVINGS: "연금저축",
  IRP: "IRP",
  OVERSEAS_DEDICATED: "해외전용",
};

export const INVESTMENT_HORIZON_LABELS: Record<InvestmentHorizon, string> = {
  SHORT_TERM: "단기",
  MID_TERM: "중기",
  LONG_TERM: "장기",
};

export const ISA_TYPE_LABELS: Record<IsaType, string> = {
  GENERAL: "일반형 (비과세 200만원)",
  PREFERENTIAL: "서민형·농어민형 (비과세 400만원)",
};

export interface AssetAccountCreate {
  name: string;
  asset_type: string;
  data_source?: string;
  institution?: string | null;
  tax_type?: AccountTaxType;
  investment_horizon?: InvestmentHorizon | null;
  isa_open_date?: string | null;
  isa_type?: IsaType | null;
  kis_account_no?: string;
  kis_app_key?: string;
  kis_app_secret?: string;
  kiwoom_account_no?: string;
  kiwoom_app_key?: string;
  kiwoom_app_secret?: string;
  toss_account_no?: string;
  toss_client_id?: string;
  toss_client_secret?: string;
  meritz_account_no?: string;
  meritz_app_key?: string;
  meritz_app_secret?: string;
  is_mock_mode?: boolean;
  manual_amount?: number;
  deposit_krw?: number;
  deposit_usd?: number;
  notes?: string | null;
  sort_order?: number;
  real_estate_details?: RealEstateDetails;
  include_in_total?: boolean;
  krw_overseas_order?: boolean;
}

export const fetchAccounts = () => apiGet<AssetAccount[]>("/assets");

export const createAccount = (data: AssetAccountCreate) => apiPost<AssetAccount>("/assets", data);

export const updateAccount = (
  id: string,
  data: Partial<
    AssetAccountCreate & {
      is_active: boolean;
      deposit_krw: number;
      real_estate_details: RealEstateDetails;
    }
  >,
) => apiPut<AssetAccount>(`/assets/${id}`, data);

export const deleteAccount = (id: string) => apiDelete(`/assets/${id}`);

export const syncAccount = (id: string) => apiPost(`/assets/${id}/sync`);

export interface FailedSyncAccount {
  account_id: string;
  account_name: string;
  error: string;
}

export interface SyncAllStatus {
  status: "idle" | "running" | "done" | "error";
  total?: number;
  done?: number;
  failed?: number;
  failed_accounts?: FailedSyncAccount[];
  /** 이 서버가 동기화하지 않아 건너뛴 계좌 수 */
  skipped?: number;
  error?: string;
}

export const syncAllAccounts = () => apiPost<{ total: number; status: string }>("/assets/sync-all");

export const getSyncAllStatus = () => apiGet<SyncAllStatus>("/assets/sync-all/status");

export const updateIsaPnlOverride = (accountId: string, cumulativePnlKrw: number | null) =>
  apiPatch<AssetAccount>(`/assets/${accountId}/isa-pnl-override`, {
    cumulative_pnl_krw: cumulativePnlKrw,
  });

/** 입출금·배당 자동 가져오기 켜기/끄기 — since를 비우면 오늘부터. 가져오기는 다음 동기화부터 */
export const updateTxImport = (accountId: string, enabled: boolean, since?: string | null) =>
  apiPatch<AssetAccount>(`/assets/${accountId}/tx-import`, { enabled, since: since || null });

/** 달러 평균 환전 환율 직접 입력 — null이면 해제(지원 증권사는 다음 동기화부터 자동) */
export const updateFxAvgRate = (accountId: string, rate: number | null) =>
  apiPatch<AssetAccount>(`/assets/${accountId}/fx-avg-rate`, { rate });

export const updateTradeFeeRate = (
  accountId: string,
  region: "DOMESTIC" | "OVERSEAS",
  pct: number | null,
) => apiPatch<AssetAccount>(`/assets/${accountId}/trade-fee-rate`, { region, pct });

export const batchSetTargetPortfolio = (
  portfolioId: string | null,
  accountIds: string[],
): Promise<AssetAccount[]> =>
  apiPatch<AssetAccount[]>("/assets/batch-target-portfolio", {
    portfolio_id: portfolioId,
    account_ids: accountIds,
  });

export const verifyKisCredentials = (data: {
  kis_app_key: string;
  kis_app_secret: string;
  is_mock: boolean;
}) => apiPost<{ valid: boolean; message: string }>("/assets/verify-kis-credentials", data);

export type CredentialBroker = "kis" | "kiwoom" | "toss" | "meritz";

/** 계좌에 저장된 브로커 API 키 삭제(연동 해제). KIS는 이후 설정의 공통 키로 폴백, 키움/토스/메리츠는 동기화 중단. */
export const deleteAccountCredentials = (accountId: string, broker: CredentialBroker) =>
  apiDelete(`/assets/${accountId}/${broker}-credentials`);

export const verifyKiwoomCredentials = (data: {
  kiwoom_app_key: string;
  kiwoom_app_secret: string;
  is_mock: boolean;
}) => apiPost<{ valid: boolean; message: string }>("/assets/verify-kiwoom-credentials", data);

export const verifyTossCredentials = (data: {
  toss_client_id: string;
  toss_client_secret: string;
}) => apiPost<{ valid: boolean; message: string }>("/assets/verify-toss-credentials", data);

export const verifyMeritzCredentials = (data: {
  meritz_app_key: string;
  meritz_app_secret: string;
}) => apiPost<{ valid: boolean; message: string }>("/assets/verify-meritz-credentials", data);

export interface StockSuggestion {
  ticker: string;
  name: string;
  market: string;
  exchange: string;
  /** 종목명 패턴 기반 추정치 — 확정 근거 아님, 사용자가 후보 ETF 관리에서 직접 수정 가능해야 함 */
  asset_class?: AssetClass;
  /** 상장거래소·큐레이션 목록 기반 추정치 — 위와 동일하게 사용자 수정 가능해야 함 */
  index_region?: IndexRegion;
}

export const searchStocks = (q: string, signal?: AbortSignal): Promise<StockSuggestion[]> =>
  apiGet<StockSuggestion[]>("/stocks/search", { params: { q }, signal });

export const fetchIndexRegion = (
  ticker: string,
  market: string,
): Promise<{ index_region: IndexRegion }> =>
  apiGet<{ index_region: IndexRegion }>("/stocks/index-region", { params: { ticker, market } });

export const fetchExchangeRate = (): Promise<{ usd_krw: number; is_fallback?: boolean }> =>
  apiGet<{ usd_krw: number; is_fallback?: boolean }>("/stocks/exchange-rate");

/** 지난 날짜(주말·휴일이면 직전 거래일) USD/KRW 종가 — 조회 실패면 usd_krw=null (plans/156) */
export const fetchUsdKrwOn = (
  date: string,
): Promise<{ usd_krw: number | null; rate_date: string | null }> =>
  apiGet<{ usd_krw: number | null; rate_date: string | null }>("/stocks/exchange-rate/on", {
    params: { date },
  });

export interface StockPrice {
  price_krw: number | null;
  price_usd: number | null;
  usd_rate: number | null;
}

export const fetchStockPrice = (
  ticker: string,
  market: string,
  accountId?: string,
): Promise<StockPrice> =>
  apiGet<StockPrice>("/stocks/price", { params: { ticker, market, account_id: accountId } });

export const fetchStockPricesBatch = (
  items: { ticker: string; market: string; account_id?: string }[],
): Promise<Record<string, StockPrice>> =>
  apiPost<Record<string, StockPrice>>("/stocks/prices-batch", { items });

// ── 계좌 보유 종목(수동 편집·현재가 동기화) ─────────────────────────────────

export interface AccountPositionsSummary {
  total_invested: number;
  total_value: number;
  total_pnl: number;
  total_pnl_pct: number;
}

/** 필드 구성은 화면마다 필요한 만큼만 쓰므로 행 타입은 호출부가 지정한다(편집기는 `usePositionsEditor.Position`). */
export interface AccountPositionsResponse<P = { ticker: string; name: string; qty: number }> {
  positions: P[];
  summary: AccountPositionsSummary;
}

export const fetchAccountPositions = <P = { ticker: string; name: string; qty: number }>(
  accountId: string,
): Promise<AccountPositionsResponse<P>> =>
  apiGet<AccountPositionsResponse<P>>(`/assets/${accountId}/positions`);

export const replaceAccountPositions = <P>(accountId: string, positions: P[]) =>
  apiPut(`/assets/${accountId}/positions`, positions);

export const syncAccountPositionPrices = <P>(
  accountId: string,
): Promise<AccountPositionsResponse<P>> =>
  apiPost<AccountPositionsResponse<P>>(`/assets/${accountId}/positions/sync-prices`);
