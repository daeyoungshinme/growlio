import { Lock } from "lucide-react";
import ErrorBoundary from "@/components/ErrorBoundary";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import type { AssetAccount, AssetAccountCreate } from "@/api/assets";
import { INPUT_SM, TEXTAREA_SM } from "@/constants/inputStyles";
import CollapsibleSection from "@/components/common/CollapsibleSection";
import { useBrokerCredentialVerify } from "@/hooks/useBrokerCredentialVerify";
import { useCollapsible } from "@/hooks/useCollapsible";
import { useCurrencyInput } from "@/hooks/useCurrencyInput";
import { useForm } from "@/hooks/useForm";
import { STOCK_TYPE_LABELS } from "@/constants";
import { BROKER_CREDENTIAL_CONFIG, isBrokerDataSource } from "@/constants/brokerCredentials";
import StockAccountTaxFields from "./StockAccountTaxFields";
import StockDepositFields from "./StockDepositFields";
import FxAvgRateSection from "./FxAvgRateSection";
import TxImportSection from "./TxImportSection";
import BrokerCredentialFields from "./BrokerCredentialFields";
import CredentialDisconnectButton from "./CredentialDisconnectButton";

const STOCK_ASSET_TYPE_OPTIONS: Record<string, string> = {
  STOCK_KIS: "주식 (KIS 한국투자증권)",
  STOCK_KIWOOM: "주식 (키움증권)",
  STOCK_TOSS: "주식 (토스증권)",
  STOCK_MERITZ: "주식 (메리츠증권)",
  STOCK_OTHER: "주식 (타증권사 / 수동)",
  CASH_OTHER: "예수금 (기타)",
};

function defaultAssetTypeForSource(source: string): string {
  if (source === "KIS_API") return "STOCK_KIS";
  if (source === "KIWOOM_API") return "STOCK_KIWOOM";
  if (source === "TOSS_API") return "STOCK_TOSS";
  if (source === "MERITZ_API") return "STOCK_MERITZ";
  return "STOCK_OTHER";
}

const INSTITUTION_FOR_SOURCE: Record<string, string> = {
  KIS_API: "한국투자증권",
  KIWOOM_API: "키움증권",
  TOSS_API: "토스증권",
  MERITZ_API: "메리츠증권",
};

// 모의투자 환경이 있는 브로커만 모의/실투자 토글·배지를 보인다(토스·메리츠는 실계좌뿐)
const MOCK_CAPABLE_SOURCES = ["KIS_API", "KIWOOM_API"];

interface Props {
  initialAccount?: AssetAccount;
  onClose: () => void;
  onSubmit: (data: AssetAccountCreate) => void;
  isLoading: boolean;
}

export default function StockAccountModal({ initialAccount, onClose, onSubmit, isLoading }: Props) {
  const isEdit = !!initialAccount;

  const { form, set } = useForm<AssetAccountCreate>({
    name: initialAccount?.name ?? "",
    asset_type: initialAccount?.asset_type ?? "STOCK_KIS",
    data_source: initialAccount?.data_source ?? "KIS_API",
    institution: initialAccount?.institution ?? "한국투자증권",
    is_mock_mode: initialAccount?.is_mock_mode ?? true,
    notes: initialAccount?.notes ?? "",
    include_in_total: initialAccount?.include_in_total ?? true,
    krw_overseas_order: initialAccount?.krw_overseas_order ?? false,
    tax_type: initialAccount?.tax_type ?? "GENERAL",
    investment_horizon: initialAccount?.investment_horizon ?? undefined,
    isa_open_date: initialAccount?.isa_open_date ?? undefined,
    isa_type: initialAccount?.isa_type ?? "GENERAL",
  });

  const {
    depositKrw,
    depositUsd,
    usdRate,
    usdAsKrw,
    totalKrw,
    hasAnyDeposit,
    usdPending,
    krwChanged,
    usdChanged,
    setDepositKrw,
    setDepositUsd,
  } = useCurrencyInput(
    isEdit ? (initialAccount?.deposit_krw ?? undefined) : undefined,
    isEdit ? (initialAccount?.deposit_usd ?? undefined) : undefined,
  );

  const isKis = form.data_source === "KIS_API";
  const isToss = form.data_source === "TOSS_API";
  const isMeritz = form.data_source === "MERITZ_API";
  const isKiwoom = form.data_source === "KIWOOM_API";
  const KIS_ACCOUNT_NO_REGEX = /^\d{8}-\d{2}$|^\d{10}$/;
  const kisAccountNoValid =
    !isKis || isEdit || (!!form.kis_account_no && KIS_ACCOUNT_NO_REGEX.test(form.kis_account_no));
  const kisValid =
    !isKis || isEdit || (kisAccountNoValid && !!form.kis_app_key && !!form.kis_app_secret);

  const tossValid =
    !isToss ||
    isEdit ||
    (!!form.toss_account_no && !!form.toss_client_id && !!form.toss_client_secret);

  // 키움 계좌번호 형식은 백엔드도 검증하지 않고 주문 API에 그대로 전달하므로 존재 여부만 확인
  const kiwoomValid =
    !isKiwoom ||
    isEdit ||
    (!!form.kiwoom_account_no?.trim() && !!form.kiwoom_app_key && !!form.kiwoom_app_secret);

  // 메리츠 API는 계좌번호를 쓰지 않지만(앱키에 계좌가 묶임) 계좌 구분용으로 키움처럼 필수로 받는다
  const meritzValid =
    !isMeritz ||
    isEdit ||
    (!!form.meritz_account_no?.trim() && !!form.meritz_app_key && !!form.meritz_app_secret);

  const brokerVerify = useBrokerCredentialVerify(form);

  const [depositSectionOpen, toggleDepositSection] = useCollapsible(true);
  const [credentialSectionOpen, toggleCredentialSection] = useCollapsible(true);
  const [taxSectionOpen, toggleTaxSection] = useCollapsible(isEdit);

  // 데이터 소스를 바꾸면 다른 브로커의 자격증명 입력값·검증 상태와(수동이 아니면) 예수금을 비운다
  const handleSourceChange = (source: string) => {
    set("data_source", source);
    set("asset_type", defaultAssetTypeForSource(source));
    set("institution", INSTITUTION_FOR_SOURCE[source] ?? "");
    if (source !== "MANUAL") {
      set("manual_amount", undefined);
      setDepositKrw(undefined);
      setDepositUsd(undefined);
    }
    for (const [broker, config] of Object.entries(BROKER_CREDENTIAL_CONFIG)) {
      if (broker === source) continue;
      set(config.accountNo.field, undefined);
      set(config.key.field, undefined);
      set(config.secret.field, undefined);
      brokerVerify[broker as keyof typeof brokerVerify].reset();
    }
  };

  const handleCreateSubmit = () => {
    let submitForm = form;
    if (form.data_source === "MANUAL") {
      // 예수금도 따로 보낸다 — manual_amount만 보내면 종목 저장 시 매입금액 합계로 덮여 예수금이 사라지고,
      // 달러가 원화로 합쳐져 환전 계획의 보유 달러에서도 빠진다 (plans/101 A6). manual_amount는 첫 스냅샷용
      submitForm = {
        ...form,
        manual_amount: totalKrw > 0 ? totalKrw : undefined,
        deposit_krw: depositKrw ?? 0,
        deposit_usd: depositUsd ?? 0,
      };
    } else if (!MOCK_CAPABLE_SOURCES.includes(form.data_source ?? "")) {
      // 모의투자가 없는 브로커에 토글 기본값(true)이 저장되지 않게
      submitForm = { ...form, is_mock_mode: false };
    }
    onSubmit(submitForm);
  };

  const handleEditSubmit = () => {
    if (!initialAccount) return;
    const data: AssetAccountCreate = {
      name: form.name,
      asset_type: initialAccount.asset_type,
      // 수정 때 지운 칸은 null로 보내야 서버가 지운다
      institution: form.institution || (initialAccount ? null : undefined),
      notes: form.notes || (initialAccount ? null : undefined),
      include_in_total: form.include_in_total,
      krw_overseas_order:
        initialAccount.asset_type === "STOCK_KIWOOM" ? form.krw_overseas_order : undefined,
      // 바꾼 예수금만 보낸다 — 연 시점 값을 다시 보내면 그 사이 동기화된 예수금을 옛 값으로 되돌리고, 서버가 금액을
      // 고친 것으로 보고 기준 시각을 찍는다(plans/178 A2)
      ...(krwChanged || usdChanged
        ? { deposit_krw: depositKrw ?? 0, deposit_usd: depositUsd ?? 0 }
        : {}),
      tax_type: form.tax_type,
      investment_horizon: form.investment_horizon ?? null,
      isa_open_date: form.tax_type === "ISA" ? (form.isa_open_date ?? null) : undefined,
      isa_type: form.tax_type === "ISA" ? form.isa_type : undefined,
    };
    if (form.kis_app_key) data.kis_app_key = form.kis_app_key;
    if (form.kis_app_secret) data.kis_app_secret = form.kis_app_secret;
    if (form.kiwoom_app_key) data.kiwoom_app_key = form.kiwoom_app_key;
    if (form.kiwoom_app_secret) data.kiwoom_app_secret = form.kiwoom_app_secret;
    if (form.toss_client_id) data.toss_client_id = form.toss_client_id;
    if (form.toss_client_secret) data.toss_client_secret = form.toss_client_secret;
    if (form.meritz_app_key) data.meritz_app_key = form.meritz_app_key;
    if (form.meritz_app_secret) data.meritz_app_secret = form.meritz_app_secret;
    onSubmit(data);
  };

  const handleSubmit = isEdit ? handleEditSubmit : handleCreateSubmit;

  const createDisabled =
    isLoading ||
    !form.name ||
    !kisValid ||
    !tossValid ||
    !kiwoomValid ||
    !meritzValid ||
    (!isEdit &&
      isBrokerDataSource(form.data_source) &&
      brokerVerify[form.data_source].verifyState !== "ok") ||
    (form.data_source === "MANUAL" && usdPending);
  const editDisabled = isLoading || !form.name || usdPending;

  const accountNo =
    initialAccount?.kis_account_no ??
    initialAccount?.kiwoom_account_no ??
    initialAccount?.toss_account_no ??
    initialAccount?.meritz_account_no;
  const typeLabel =
    STOCK_TYPE_LABELS[initialAccount?.asset_type ?? ""] ?? initialAccount?.asset_type;

  return (
    <ErrorBoundary variant="section">
      <Modal
        onClose={onClose}
        title={isEdit ? "증권계좌 수정" : "증권사 계좌 등록"}
        size="md"
        closeOnBackdrop
      >
        <ModalBody>
          <p className="text-xs text-gray-400 dark:text-gray-500 mb-4">
            {isEdit
              ? "계좌 정보를 수정합니다. 계좌번호·유형·데이터 소스는 변경할 수 없습니다."
              : "주식 계좌를 등록하면 포트폴리오에서 조회할 수 있습니다"}
          </p>

          {isEdit && (
            <div className="mb-4 p-3 bg-gray-50 dark:bg-gray-800 rounded-lg border border-gray-200 dark:border-gray-700 flex items-center gap-2 flex-wrap">
              <span className="flex items-center gap-1 text-xs text-gray-400 dark:text-gray-500">
                <Lock size={11} /> 변경 불가
              </span>
              <span className="px-2 py-0.5 bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-300 text-xs rounded-full">
                {typeLabel}
              </span>
              {accountNo && (
                <span className="text-xs text-gray-500 dark:text-gray-400 font-mono">
                  {accountNo}
                </span>
              )}
              {MOCK_CAPABLE_SOURCES.includes(initialAccount?.data_source ?? "") && (
                <span
                  className={`px-2 py-0.5 text-xs rounded-full ${initialAccount?.is_mock_mode ? "bg-amber-50 dark:bg-amber-950 text-amber-600 dark:text-amber-400" : "bg-green-50 dark:bg-green-950 text-green-600 dark:text-green-400"}`}
                >
                  {initialAccount?.is_mock_mode ? "모의투자" : "실투자"}
                </span>
              )}
            </div>
          )}

          <div className="space-y-3">
            <div>
              <label
                htmlFor="stock-name"
                className="text-sm font-medium text-gray-700 dark:text-gray-300"
              >
                계좌명 *
              </label>
              <input
                id="stock-name"
                className={`mt-1 w-full ${INPUT_SM}`}
                value={form.name}
                onChange={(e) => set("name", e.target.value)}
                placeholder="예: KIS 주식계좌"
              />
            </div>

            {!isEdit && (
              <>
                <div>
                  <label
                    htmlFor="stock-data-source"
                    className="text-sm font-medium text-gray-700 dark:text-gray-300"
                  >
                    데이터 소스
                  </label>
                  <select
                    id="stock-data-source"
                    className={`mt-1 w-full ${INPUT_SM}`}
                    value={form.data_source}
                    onChange={(e) => handleSourceChange(e.target.value)}
                  >
                    <option value="MANUAL">수동 입력</option>
                    <option value="KIS_API">KIS 한국투자증권 (자동)</option>
                    <option value="KIWOOM_API">키움증권 (자동)</option>
                    <option value="TOSS_API">토스증권 (자동)</option>
                    <option value="MERITZ_API">메리츠증권 (자동)</option>
                  </select>
                </div>
                <div>
                  <label
                    htmlFor="stock-asset-type"
                    className="text-sm font-medium text-gray-700 dark:text-gray-300"
                  >
                    자산 유형 *
                  </label>
                  <select
                    id="stock-asset-type"
                    className={`mt-1 w-full ${INPUT_SM}`}
                    value={form.asset_type}
                    onChange={(e) => set("asset_type", e.target.value)}
                  >
                    {Object.entries(STOCK_ASSET_TYPE_OPTIONS).map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </div>
              </>
            )}

            <div>
              <label
                htmlFor="stock-institution"
                className="text-sm font-medium text-gray-700 dark:text-gray-300"
              >
                금융기관명
              </label>
              <input
                id="stock-institution"
                className={`mt-1 w-full ${INPUT_SM}`}
                value={form.institution ?? ""}
                onChange={(e) => set("institution", e.target.value)}
                placeholder="예: 한국투자증권, 키움증권"
              />
            </div>

            <StockAccountTaxFields
              form={form}
              set={set}
              isOpen={taxSectionOpen}
              onToggle={toggleTaxSection}
            />

            {/* 예수금 */}
            {(form.data_source === "MANUAL" || isEdit) && (
              <CollapsibleSection
                label="예수금"
                isOpen={depositSectionOpen}
                onToggle={toggleDepositSection}
              >
                <StockDepositFields
                  mode={form.data_source === "MANUAL" ? "create" : "edit"}
                  depositKrw={depositKrw}
                  depositUsd={depositUsd}
                  setDepositKrw={setDepositKrw}
                  setDepositUsd={setDepositUsd}
                  usdRate={usdRate}
                  usdAsKrw={usdAsKrw}
                  totalKrw={totalKrw}
                  hasAnyDeposit={hasAnyDeposit}
                />
              </CollapsibleSection>
            )}

            {/* 계좌 연동 자격증명 */}
            {isBrokerDataSource(form.data_source) && (
              <CollapsibleSection
                label="계좌 연동 자격증명"
                isOpen={credentialSectionOpen}
                onToggle={toggleCredentialSection}
              >
                <div className="space-y-3">
                  <BrokerCredentialFields
                    source={form.data_source}
                    form={form}
                    set={set}
                    isEdit={isEdit}
                    accountNoError={
                      isKis && form.kis_account_no && !kisAccountNoValid
                        ? "형식 오류: 12345678-01 형식으로 입력하세요"
                        : undefined
                    }
                    verifyState={brokerVerify[form.data_source].verifyState}
                    verifyError={brokerVerify[form.data_source].verifyError}
                    onVerify={brokerVerify[form.data_source].onVerify}
                    onCredentialChange={brokerVerify[form.data_source].reset}
                  />

                  {initialAccount && (
                    <CredentialDisconnectSlot account={initialAccount} source={form.data_source} />
                  )}

                  {!isEdit && MOCK_CAPABLE_SOURCES.includes(form.data_source ?? "") && (
                    <div className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        id="mock-mode"
                        checked={form.is_mock_mode ?? true}
                        onChange={(e) => {
                          set("is_mock_mode", e.target.checked);
                          if (form.data_source === "KIS_API" || form.data_source === "KIWOOM_API")
                            brokerVerify[form.data_source].reset();
                        }}
                        className="w-4 h-4 text-blue-600"
                      />
                      <label
                        htmlFor="mock-mode"
                        className="text-sm text-gray-700 dark:text-gray-300"
                      >
                        테스트/모의투자 환경 사용
                      </label>
                    </div>
                  )}
                </div>
              </CollapsibleSection>
            )}

            <div>
              <label
                htmlFor="stock-notes"
                className="text-sm font-medium text-gray-700 dark:text-gray-300"
              >
                메모
              </label>
              <textarea
                id="stock-notes"
                value={form.notes ?? ""}
                onChange={(e) => set("notes", e.target.value)}
                placeholder="선택 입력"
                rows={2}
                className={`mt-1 w-full ${TEXTAREA_SM}`}
              />
            </div>

            <div className="flex items-center gap-2">
              <input
                type="checkbox"
                id="stock-include-in-total"
                checked={form.include_in_total ?? true}
                onChange={(e) => set("include_in_total", e.target.checked)}
                className="w-4 h-4 text-blue-600"
              />
              <label
                htmlFor="stock-include-in-total"
                className="text-sm text-gray-700 dark:text-gray-300"
              >
                전체 자산 합계에 포함
              </label>
            </div>

            {isKiwoom && (
              <div>
                <div className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    id="stock-krw-overseas-order"
                    checked={form.krw_overseas_order ?? false}
                    onChange={(e) => set("krw_overseas_order", e.target.checked)}
                    className="w-4 h-4 text-blue-600"
                  />
                  <label
                    htmlFor="stock-krw-overseas-order"
                    className="text-sm text-gray-700 dark:text-gray-300"
                  >
                    원화주문 서비스 신청 계좌
                  </label>
                </div>
                <p className="mt-1 ml-6 text-xs text-gray-500 dark:text-gray-400">
                  키움에서 원화주문을 신청했다면 켜 주세요. 적립 해외 매수 때 달러가 모자라도 원화
                  예수금으로 살 수 있다고 보고 환전 대기로 막지 않으며, 환전 계획의 필요 달러에서도
                  뺍니다. 실제 결제 통화는 키움 계좌 설정을 따릅니다.
                </p>
              </div>
            )}

            {isEdit && initialAccount.tx_import_supported && (
              <TxImportSection account={initialAccount} />
            )}
            {isEdit && (
              <FxAvgRateSection
                accountId={initialAccount.id}
                rate={initialAccount.fx_avg_rate ?? null}
                source={initialAccount.fx_avg_rate_source ?? null}
                autoSupported={initialAccount.fx_history_supported ?? false}
              />
            )}
          </div>
        </ModalBody>
        <ModalFooter>
          <button
            onClick={onClose}
            className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 sm:flex-none sm:ml-auto px-4 py-2 text-sm border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors`}
          >
            취소
          </button>
          <button
            onClick={handleSubmit}
            disabled={isEdit ? editDisabled : createDisabled}
            className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 sm:flex-none px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors`}
          >
            {isLoading ? "저장 중..." : isEdit ? "저장" : "등록"}
          </button>
        </ModalFooter>
      </Modal>
    </ErrorBoundary>
  );
}

/** 수정 모드에서 현재 연동 방식에 해당하는 계좌별 API 키가 저장돼 있으면 삭제(연동 해제) 버튼을 노출. */
function CredentialDisconnectSlot({ account, source }: { account: AssetAccount; source?: string }) {
  if (source === "KIS_API" && account.has_own_kis_credentials) {
    return <CredentialDisconnectButton accountId={account.id} broker="kis" />;
  }
  if (source === "KIWOOM_API" && account.has_own_kiwoom_credentials) {
    return <CredentialDisconnectButton accountId={account.id} broker="kiwoom" />;
  }
  if (source === "TOSS_API" && account.has_own_toss_credentials) {
    return <CredentialDisconnectButton accountId={account.id} broker="toss" />;
  }
  if (source === "MERITZ_API" && account.has_own_meritz_credentials) {
    return <CredentialDisconnectButton accountId={account.id} broker="meritz" />;
  }
  return null;
}
