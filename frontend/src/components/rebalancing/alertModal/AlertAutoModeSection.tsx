import { useId, useState } from "react";
import { Loader2 } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import type { MarketConditionMode } from "@/api/alerts";
import type { AssetAccount } from "@/api/assets";
import type { MarketSignalResponse } from "@/api/marketSignals";
import type { RebalancingAlertFormState } from "@/hooks/useRebalancingAlertForm";
import { useTapToConfirm } from "@/hooks/useTapToConfirm";
import { FORM_LABEL_XS, INPUT_SM } from "@/constants/inputStyles";
import AutoExecutionAccountPicker from "./AutoExecutionAccountPicker";
import {
  STRATEGY_OPTIONS,
  BUY_WAIT_MINUTES_OPTIONS,
  MARKET_CONDITION_OPTIONS,
  TAX_IMPACT_GATE_OPTIONS,
} from "@/constants/rebalancingConfig";
import { overlapsServerRest, SERVER_REST_LABEL } from "@/constants/serverSchedule";
import { fmtKrw, fmtKrwPreview } from "@/utils/format";
import MarketSignalLevelBadge from "@/components/rebalancing/MarketSignalLevelBadge";
import { AutoDailyCapEditor } from "./AutoDailyCapEditor";
import { settingsQuery } from "@/api/queryOptions";
import SegmentedControl from "@/components/common/SegmentedControl";

const TRADE_TARGET_OPTIONS = [
  { value: "TARGET", label: "목표 비중까지" },
  { value: "BAND", label: "허용 범위 경계까지" },
] as const;

const inputClass = `w-full ${INPUT_SM}`;

interface Props {
  form: RebalancingAlertFormState;
  targetAccountId?: string;
  targetAccountName?: string;
  autoExecutionAccounts: AssetAccount[];
  canSwitchToPerAccount?: boolean;
  switchToPerAccountMut: { mutate: () => void; isPending: boolean };
  marketSignal?: MarketSignalResponse;
}

export function AlertAutoModeSection({
  form,
  targetAccountId,
  targetAccountName,
  autoExecutionAccounts,
  canSwitchToPerAccount,
  switchToPerAccountMut,
  marketSignal,
}: Props) {
  const [capEditOpen, setCapEditOpen] = useState(false);
  // 계좌별 전환은 지금 통합 설정을 실행 계좌 전용 설정으로 옮기거나(연결 계좌일 때) 지운다 — 한 번 더 눌러
  // 확인하게 하고 무엇이 바뀌는지 알린다(plans/63 P4-3, 반대 방향 전환과 같은 2단계 확인)
  const [confirmingSwitch, handleSwitchClick] = useTapToConfirm(() =>
    switchToPerAccountMut.mutate(),
  );
  const { data: settingsData } = useQuery(settingsQuery);
  const uid = useId();

  return (
    <div className="space-y-3 p-4 rounded-xl bg-orange-50 dark:bg-orange-950 border border-orange-200 dark:border-orange-800">
      <p className="text-xs text-orange-600 dark:text-orange-400 font-medium">
        ⚠️ 자동 실행 모드는 실제 매매 주문이 발생합니다. 조건 충족 시 계획을 이메일로 먼저
        알려드립니다 — 매수는 대기시간 후 자동 실행(취소 가능), 매도는 이메일 승인이 필요하며 당일
        장마감까지 미응답 시 자동 취소됩니다.
        {settingsData && (
          <>
            {" "}
            안전장치로 1건당 거래대금은 {fmtKrw(settingsData.auto_rebalancing_max_order_value_krw)}
            을 넘지 않도록 자동으로 축소됩니다.
          </>
        )}
      </p>
      {settingsData && (
        <p className="text-xs text-orange-600 dark:text-orange-400">
          하루 합산 거래한도(모든 포트폴리오 공통):{" "}
          <span className="font-medium">
            {settingsData.auto_rebalancing_daily_value_cap_krw != null
              ? fmtKrw(settingsData.auto_rebalancing_daily_value_cap_krw)
              : "미설정(무제한)"}
          </span>{" "}
          <button
            type="button"
            onClick={() => setCapEditOpen((v) => !v)}
            aria-expanded={capEditOpen}
            className="inline-flex items-center min-h-9 px-1.5 underline underline-offset-2 hover:text-orange-800 dark:hover:text-orange-200"
          >
            {capEditOpen ? "닫기" : "변경"}
          </button>
        </p>
      )}
      {capEditOpen && (
        <div className="p-3 rounded-lg bg-white dark:bg-gray-900 border border-orange-200 dark:border-orange-800">
          <AutoDailyCapEditor />
        </div>
      )}

      <div>
        {/* 선택 상자는 계좌 2개 이상일 때만 — 그 밖엔 가리킬 컨트롤이 없어 제목만 둔다 */}
        {!targetAccountId && autoExecutionAccounts.length > 1 ? (
          <label htmlFor={`${uid}-account`} className={FORM_LABEL_XS}>
            실행 계좌
          </label>
        ) : (
          <p className={FORM_LABEL_XS}>실행 계좌</p>
        )}
        {targetAccountId ? (
          <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-gray-100 dark:bg-gray-800 text-sm text-gray-700 dark:text-gray-300">
            <span>{targetAccountName ?? "이 계좌"}</span>
            <span className="text-xs text-gray-400 dark:text-gray-500">
              (계좌별 독립 설정 대상)
            </span>
          </div>
        ) : (
          <AutoExecutionAccountPicker
            id={`${uid}-account`}
            accounts={autoExecutionAccounts}
            value={form.accountId}
            onChange={form.setAccountId}
          />
        )}
      </div>

      {!targetAccountId && canSwitchToPerAccount && (
        <button
          onClick={handleSwitchClick}
          disabled={switchToPerAccountMut.isPending}
          className="w-full flex items-center justify-center gap-1.5 py-2 text-xs text-blue-600 dark:text-blue-400 border border-blue-200 dark:border-blue-800 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-950 disabled:opacity-50 transition-colors"
        >
          {switchToPerAccountMut.isPending && <Loader2 size={12} className="animate-spin" />}
          {confirmingSwitch
            ? "한 번 더 눌러 전환 (지금 설정은 실행 계좌 설정으로 옮겨져요)"
            : "여러 계좌에 각각 자동 실행 설정하기 →"}
        </button>
      )}
      {!targetAccountId && canSwitchToPerAccount && confirmingSwitch && (
        <p className="text-xs text-gray-500 dark:text-gray-400">
          실행 계좌가 이 포트폴리오에 연결돼 있지 않으면 지금 설정은 삭제되고, 나머지 계좌는 새로
          설정해야 해요.
        </p>
      )}

      <div className="space-y-2">
        {STRATEGY_OPTIONS.map(({ value: s, label, desc }) => (
          <label
            key={s}
            className={`flex items-start gap-2 p-2.5 rounded-lg border cursor-pointer transition-colors ${
              form.strategy === s
                ? "border-blue-500 bg-blue-50 dark:bg-blue-950"
                : "border-gray-300 dark:border-gray-600 hover:border-gray-400"
            }`}
          >
            <input
              type="radio"
              name="strategy"
              value={s}
              checked={form.strategy === s}
              onChange={() => form.setStrategy(s)}
              className="mt-0.5 accent-blue-600"
            />
            <div>
              <div className="text-xs font-medium text-gray-800 dark:text-gray-200">{label}</div>
              <div className="text-xs text-gray-400 dark:text-gray-500">{desc}</div>
            </div>
          </label>
        ))}
      </div>

      <div>
        <label htmlFor={`${uid}-time`} className={FORM_LABEL_XS}>
          자동 실행 시각 (KST)
        </label>
        <input
          id={`${uid}-time`}
          type="time"
          step={300}
          value={form.autoExecutionTime}
          onChange={(e) => form.setAutoExecutionTime(e.target.value)}
          className={inputClass}
        />
        <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">
          지정 시각에 자동 실행됩니다 — 종목별 소속 시장(국내 KRX 09:00~15:30 KST / 해외 NYSE
          09:30~16:00 ET)에 맞춰 실행 여부가 자동 판단되므로, 해외 종목 위주라면 밤 시간도 지정할 수
          있습니다.{" "}
          {form.isDcaPreset && form.dcaAmountKrw
            ? "이 시각에 닫혀 있는 시장의 몫은 다음 개장 때 체결돼요(예: 저녁 시각이면 국내 몫은 다음 날 아침)."
            : "국내·해외가 섞인 포트폴리오는 이 시각에 열려 있는 시장의 종목만 체결되고, 닫힌 시장의 매수는 만료되어 알림으로 안내합니다."}
        </p>
        {overlapsServerRest(form.autoExecutionTime, form.buyWaitMinutes) && (
          <p
            role="status"
            className="mt-1 text-xs text-amber-600 dark:text-amber-400 leading-relaxed"
          >
            {SERVER_REST_LABEL}은 서버가 쉬는 시간이에요. 매수 대기시간까지 새벽 1시를 넘기면 주문이
            실행되지 않을 수 있으니, 해외 종목은 23:30~24:00 사이로 정해 주세요.
          </p>
        )}
      </div>

      <div>
        <label htmlFor={`${uid}-buy-wait`} className={FORM_LABEL_XS}>
          매수 대기시간
        </label>
        <select
          id={`${uid}-buy-wait`}
          className={inputClass}
          value={form.buyWaitMinutes}
          onChange={(e) => form.setBuyWaitMinutes(Number(e.target.value))}
        >
          {BUY_WAIT_MINUTES_OPTIONS.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">
          매수 계획을 이메일로 알린 뒤 이 시간만큼 대기 후 자동 실행됩니다. 그동안 앱이나 이메일에서
          취소할 수 있습니다.
        </p>
      </div>

      <div>
        <label htmlFor={`${uid}-order-type`} className={FORM_LABEL_XS}>
          주문 유형
        </label>
        <select
          id={`${uid}-order-type`}
          className={inputClass}
          value={form.orderType}
          onChange={(e) => form.setOrderType(e.target.value as "MARKET" | "LIMIT")}
        >
          <option value="MARKET">시장가</option>
          <option value="LIMIT">지정가</option>
        </select>
        {form.orderType === "LIMIT" && (
          <p className="mt-1.5 text-xs text-amber-600 dark:text-amber-400 leading-relaxed">
            자동 실행 시 분석 시점의 현재가를 지정가로 사용합니다. 가격 변동으로 미체결될 수
            있습니다.
          </p>
        )}
      </div>

      {/* ── 시장 신호 연동 ── */}
      <div className="pt-1 border-t border-orange-200/30 dark:border-orange-800/30">
        <div className="flex items-center justify-between mb-2">
          <p className="text-xs font-medium text-gray-700 dark:text-gray-300">시장 신호 연동</p>
          {marketSignal && (
            <div className="flex items-center gap-1.5 text-xs text-gray-400">
              현재: <MarketSignalLevelBadge level={marketSignal.composite_level} size="xs" />
            </div>
          )}
        </div>
        <select
          className={inputClass}
          value={form.marketConditionMode}
          onChange={(e) => form.setMarketConditionMode(e.target.value as MarketConditionMode)}
        >
          {MARKET_CONDITION_OPTIONS.map(({ value, label, desc }) => (
            <option key={value} value={value}>
              {label} — {desc}
            </option>
          ))}
        </select>
      </div>

      {/* ── 세금영향 게이트 ── */}
      <div className="pt-1 border-t border-orange-200/30 dark:border-orange-800/30">
        <p className="text-xs font-medium text-gray-700 dark:text-gray-300 mb-2">세금영향 게이트</p>
        <select
          className={inputClass}
          value={form.taxImpactGateMode}
          onChange={(e) => form.setTaxImpactGateMode(e.target.value as "DISABLED" | "ENABLED")}
        >
          {TAX_IMPACT_GATE_OPTIONS.map(({ value, label, desc }) => (
            <option key={value} value={value}>
              {label} — {desc}
            </option>
          ))}
        </select>
        {form.taxImpactGateMode === "ENABLED" && (
          <div className="mt-2">
            <label htmlFor={`${uid}-max-tax`} className={FORM_LABEL_XS}>
              추정 양도세 상한 (원)
            </label>
            <input
              type="number"
              inputMode="numeric"
              min={1}
              step={10000}
              id={`${uid}-max-tax`}
              placeholder="예: 500000"
              value={form.maxTaxImpactKrw ?? ""}
              onChange={(e) =>
                form.setMaxTaxImpactKrw(e.target.value === "" ? null : Number(e.target.value))
              }
              className={inputClass}
            />
            {form.maxTaxImpactKrw != null && form.maxTaxImpactKrw > 0 && (
              <p className="mt-1 text-xs font-medium text-blue-600 dark:text-blue-400">
                {fmtKrwPreview(form.maxTaxImpactKrw)}
              </p>
            )}
            <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">
              매도로 인한 추정 양도세가 이 금액을 넘으면 이번 자동 실행 계획을 만들지 않고
              보류합니다 (참고용 추정치 — 앱에서 알림으로 안내).
            </p>
          </div>
        )}
      </div>

      {/* ── 거래 방식(plans/145) ── */}
      <div className="pt-1 border-t border-orange-200/30 dark:border-orange-800/30 space-y-3">
        <p className="text-xs font-medium text-gray-700 dark:text-gray-300">거래 방식</p>
        {form.triggerCondition !== "SCHEDULE_ONLY" && (
          <div>
            <SegmentedControl
              ariaLabel="이탈 종목을 어디까지 되돌릴지"
              options={TRADE_TARGET_OPTIONS}
              value={form.tradeToBand ? "BAND" : "TARGET"}
              onChange={(v) => form.setTradeToBand(v === "BAND")}
              stretch
            />
            <p className="mt-1 text-xs text-gray-400 dark:text-gray-500 leading-relaxed">
              {form.tradeToBand
                ? "이탈한 종목을 허용 범위 경계까지만 사고팔아 거래량·수수료·세금이 줄어듭니다. 대신 목표 비중과의 차이가 조금 남습니다."
                : "이탈한 종목을 목표 비중까지 한 번에 맞춥니다."}
            </p>
          </div>
        )}
        {!(form.isDcaPreset && form.dcaAmountKrw) && (
          <div>
            <label htmlFor={`${uid}-min-trade`} className={FORM_LABEL_XS}>
              최소 거래 금액 (원, 선택)
            </label>
            <input
              type="number"
              inputMode="numeric"
              min={1}
              step={10000}
              id={`${uid}-min-trade`}
              placeholder="예: 100000 (비우면 제한 없음)"
              value={form.minTradeKrw ?? ""}
              onChange={(e) =>
                form.setMinTradeKrw(
                  e.target.value === ""
                    ? null
                    : Math.max(0, Math.floor(Number(e.target.value))) || null,
                )
              }
              className={inputClass}
            />
            {form.minTradeKrw != null && form.minTradeKrw > 0 && (
              <p className="mt-1 text-xs font-medium text-blue-600 dark:text-blue-400">
                {fmtKrwPreview(form.minTradeKrw)}
              </p>
            )}
            <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">
              이보다 작은 주문은 계획에서 빼서 자잘한 매매를 막습니다.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
