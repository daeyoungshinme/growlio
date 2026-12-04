import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import SegmentedControl from "@/components/common/SegmentedControl";
import {
  upsertDipBuySettings,
  type DipBuyNotifyMode,
  type DipBuyReserveSource,
  type DipBuySettings,
  type DipBuySettingsInput,
} from "@/api/dipBuy";
import type { AssetAccount } from "@/api/assets";
import { accountsQuery } from "@/api/queryOptions";
import { dipBuySettingsSchema } from "@/schemas/dipBuy";
import { FORM_LABEL, INPUT_SM, SELECT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_MIN } from "@/constants/uiSizes";
import { useExchangeRate } from "@/hooks/useExchangeRate";
import { isDipBuyReserveAccount, isStockAccount } from "@/utils/accounts";
import { invalidateDipBuyData } from "@/utils/queryInvalidation";
import { fmtKrw, fmtKrwPreview, fmtUsd } from "@/utils/format";
import { extractErrorMessage } from "@/utils/error";
import { toast } from "@/utils/toast";

interface Props {
  /** null = 처음 정하기 */
  settings: DipBuySettings | null;
  onClose: () => void;
}

const NOTIFY_OPTIONS: readonly { value: DipBuyNotifyMode; label: string }[] = [
  { value: "ON_REACH", label: "구간 도달 다음 날" },
  { value: "MONTHLY_DAY", label: "매달 정한 날" },
];

const SOURCE_OPTIONS: readonly { value: DipBuyReserveSource; label: string }[] = [
  { value: "MANUAL", label: "직접 입력" },
  { value: "ACCOUNTS", label: "계좌에서 가져오기" },
];

const DAY_OPTIONS = Array.from({ length: 28 }, (_, i) => i + 1);

const toNumber = (v: string) => (v.trim() === "" ? undefined : Number(v.replace(/,/g, "")));

/** 계좌 목록 값으로 낸 현금 미리보기 — 서버는 은행 계좌를 최신 스냅샷으로 세고 여행 달러를 빼므로 조금 다를 수 있다 */
function estimateCashKrw(account: AssetAccount, usdRate: number): number {
  if (isStockAccount(account.asset_type)) {
    return (account.deposit_krw ?? 0) + (account.deposit_usd ?? 0) * usdRate;
  }
  const amount = account.manual_amount ?? 0;
  return account.manual_currency === "USD" ? amount * usdRate : amount;
}

function accountCashLabel(account: AssetAccount, usdRate: number): string {
  const krw = fmtKrw(estimateCashKrw(account, usdRate));
  const usd = isStockAccount(account.asset_type) ? (account.deposit_usd ?? 0) : 0;
  return usd > 0 ? `${krw} (달러 ${fmtUsd(usd)} 포함)` : krw;
}

/** 낙폭 추매 여윳돈(직접 입력 또는 고른 계좌의 현금)·알림 방식(사용자당 하나, 포트폴리오와 무관) — plans/148·176 */
export default function DipBuySettingsModal({ settings, onClose }: Props) {
  const formId = useId();
  const reserveId = useId();
  const keepId = useId();
  const accountsLabelId = useId();
  const dayId = useId();
  const qc = useQueryClient();
  // 미리보기용 — 환율을 아직 못 받았으면 달러를 빼고 보인다(저장 후 카드는 서버 환산값)
  const usdRate = useExchangeRate() ?? 0;
  const initialSource = settings?.reserve_source ?? "MANUAL";
  const [source, setSource] = useState<DipBuyReserveSource>(initialSource);
  // 계좌 모드였으면 reserve_krw는 계산값 — 직접 입력 칸엔 저장해 둔 직접 입력값을 채운다
  const manualSaved =
    initialSource === "ACCOUNTS" ? settings?.manual_reserve_krw : settings?.reserve_krw;
  const [reserve, setReserve] = useState(
    manualSaved != null ? String(Math.round(manualSaved)) : "",
  );
  const [accountIds, setAccountIds] = useState<string[]>(settings?.reserve_account_ids ?? []);
  const [keep, setKeep] = useState(
    settings?.reserve_keep_krw ? String(Math.round(settings.reserve_keep_krw)) : "",
  );
  const { data: accounts = [], isLoading: accountsLoading } = useQuery({
    ...accountsQuery,
    enabled: source === "ACCOUNTS",
  });
  const eligible = accounts.filter((a) => a.is_active && isDipBuyReserveAccount(a.asset_type));
  const [mode, setMode] = useState<DipBuyNotifyMode>(settings?.notify_mode ?? "ON_REACH");
  const [day, setDay] = useState(settings?.notify_day ?? 25);
  const [isActive, setIsActive] = useState(settings?.is_active ?? true);
  const [error, setError] = useState<string | null>(null);

  const saveMutation = useMutation({
    mutationFn: (data: DipBuySettingsInput) => upsertDipBuySettings(data),
    onSuccess: () => {
      void invalidateDipBuyData(qc);
      toast(settings ? "추매 여윳돈 설정을 고쳤습니다" : "추매 여윳돈을 정했습니다", "success");
      onClose();
    },
    onError: (e) => setError(extractErrorMessage(e, "저장에 실패했습니다")),
  });

  const reserveValue = toNumber(reserve);
  const keepValue = toNumber(keep) ?? 0;
  const selected = eligible.filter((a) => accountIds.includes(a.id));
  const selectedCash = selected.reduce((sum, a) => sum + estimateCashKrw(a, usdRate), 0);

  const toggleAccount = (id: string, checked: boolean) =>
    setAccountIds((prev) => (checked ? [...prev, id] : prev.filter((v) => v !== id)));

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const fromAccounts = source === "ACCOUNTS";
    const parsed = dipBuySettingsSchema.safeParse({
      reserve_krw: fromAccounts ? undefined : reserveValue,
      notify_mode: mode,
      notify_day: mode === "MONTHLY_DAY" ? day : null,
      is_active: isActive,
      reserve_source: source,
      // 지금 고를 수 없는(삭제된) 계좌는 보내지 않는다 — 서버가 400으로 막는다
      reserve_account_ids: fromAccounts ? selected.map((a) => a.id) : accountIds,
      reserve_keep_krw: keepValue,
    });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "입력값을 확인해주세요");
      return;
    }
    saveMutation.mutate(parsed.data);
  };

  return (
    <Modal title={settings ? "추매 여윳돈 설정" : "추매 여윳돈 정하기"} onClose={onClose} size="sm">
      <ModalBody>
        <form id={formId} onSubmit={handleSubmit} className="space-y-4">
          <p className="text-xs text-gray-500 dark:text-gray-400 break-keep">
            매달 적립과 별도로 모아 둔 여윳돈이에요. 지수별 규칙이 이 돈을 나눠 써요.
          </p>
          <div>
            <p className={FORM_LABEL}>여윳돈 정하는 방법</p>
            <SegmentedControl
              options={SOURCE_OPTIONS}
              value={source}
              onChange={setSource}
              ariaLabel="여윳돈 정하는 방법"
              stretch
            />
          </div>
          {source === "MANUAL" ? (
            <div>
              <label htmlFor={reserveId} className={FORM_LABEL}>
                추매용 여윳돈 (원)
              </label>
              <input
                id={reserveId}
                value={reserve}
                onChange={(e) => setReserve(e.target.value)}
                inputMode="numeric"
                placeholder="10000000"
                className={`${INPUT_SM} w-full`}
              />
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400 break-keep">
                {reserveValue != null && reserveValue > 0
                  ? fmtKrwPreview(reserveValue)
                  : "추매했어요로 기록하면 여기서 빠져요."}
              </p>
            </div>
          ) : (
            <>
              <div role="group" aria-labelledby={accountsLabelId}>
                <p id={accountsLabelId} className={FORM_LABEL}>
                  여윳돈을 둔 계좌
                </p>
                {accountsLoading ? (
                  <p className="text-xs text-gray-500 dark:text-gray-400">계좌를 불러오는 중...</p>
                ) : eligible.length === 0 ? (
                  <p className="text-xs text-gray-500 dark:text-gray-400 break-keep">
                    고를 수 있는 증권·은행·예금 계좌가 없어요. 자산 › 계좌관리에서 먼저 추가해
                    주세요.
                  </p>
                ) : (
                  <ul className="space-y-1">
                    {eligible.map((account) => (
                      <li key={account.id}>
                        <label
                          className={`${TOUCH_TARGET_MIN} flex w-full items-center gap-2 rounded-lg px-2 text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-800`}
                        >
                          <input
                            type="checkbox"
                            checked={accountIds.includes(account.id)}
                            onChange={(e) => toggleAccount(account.id, e.target.checked)}
                          />
                          <span className="min-w-0 flex-1 truncate">{account.name}</span>
                          <span className="shrink-0 text-xs text-gray-500 dark:text-gray-400">
                            {accountCashLabel(account, usdRate)}
                          </span>
                        </label>
                      </li>
                    ))}
                  </ul>
                )}
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400 break-keep">
                  증권 계좌는 예수금(달러는 원화로 환산), 은행·예금 계좌는 잔액을 써요. 마지막
                  동기화·수정 값이라 계좌를 동기화하면 함께 바뀌어요.
                </p>
              </div>
              <div>
                <label htmlFor={keepId} className={FORM_LABEL}>
                  남겨둘 금액 (원)
                </label>
                <input
                  id={keepId}
                  value={keep}
                  onChange={(e) => setKeep(e.target.value)}
                  inputMode="numeric"
                  placeholder="0"
                  className={`${INPUT_SM} w-full`}
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400 break-keep">
                  적립 자동매수용 돈처럼 추매에 쓰지 않을 금액이에요.
                  {keepValue > 0 && ` ${fmtKrwPreview(keepValue)}`}
                </p>
              </div>
              {selected.length > 0 && (
                <p className="rounded-lg bg-gray-50 dark:bg-gray-900/40 px-3 py-2 text-sm text-gray-800 dark:text-gray-200 break-keep">
                  여윳돈 약 {fmtKrw(Math.max(0, selectedCash - keepValue))}
                  <span className="block text-xs text-gray-500 dark:text-gray-400">
                    계좌 {selected.length}개 {fmtKrw(selectedCash)}
                    {keepValue > 0 && ` − 남겨둘 금액 ${fmtKrw(keepValue)}`}
                  </span>
                </p>
              )}
            </>
          )}
          <div>
            <p className={FORM_LABEL}>알림 시점</p>
            <SegmentedControl
              options={NOTIFY_OPTIONS}
              value={mode}
              onChange={setMode}
              ariaLabel="알림 시점"
              stretch
            />
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400 break-keep">
              {mode === "ON_REACH"
                ? "미국장 마감 종가로 새 구간에 들어가면 다음 날 아침에 한 번 알려드려요."
                : "정한 날 1~3일 전과 당일 아침에 알려드려요. 휴장일이면 다음 거래일이에요."}
            </p>
          </div>
          {mode === "MONTHLY_DAY" && (
            <div>
              <label htmlFor={dayId} className={FORM_LABEL}>
                매달 알림일
              </label>
              <select
                id={dayId}
                value={day}
                onChange={(e) => setDay(Number(e.target.value))}
                className={`${SELECT_SM} w-full`}
              >
                {DAY_OPTIONS.map((d) => (
                  <option key={d} value={d}>
                    {d}일
                  </option>
                ))}
              </select>
            </div>
          )}
          <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
            />
            추매 안내 받기
          </label>
          {error && (
            <p role="alert" className="text-sm text-red-600 dark:text-red-400">
              {error}
            </p>
          )}
        </form>
      </ModalBody>
      <ModalFooter>
        <button
          type="button"
          onClick={onClose}
          className={`${TOUCH_TARGET_MIN} flex-1 px-5 py-2 rounded-lg text-sm font-medium border border-gray-200 dark:border-gray-700 text-gray-700 dark:text-gray-300`}
        >
          취소
        </button>
        <button
          type="submit"
          form={formId}
          disabled={saveMutation.isPending}
          className={`${TOUCH_TARGET_MIN} flex-1 bg-blue-600 text-white px-5 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors`}
        >
          {saveMutation.isPending ? "저장 중..." : "저장"}
        </button>
      </ModalFooter>
    </Modal>
  );
}
