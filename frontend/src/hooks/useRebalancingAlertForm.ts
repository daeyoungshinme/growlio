import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  deleteAccountRebalancingAlert,
  deleteRebalancingAlert,
  fetchAccountRebalancingAlert,
  fetchRebalancingAlert,
  upsertAccountRebalancingAlert,
  upsertRebalancingAlert,
  type MarketConditionMode,
  type RebalancingAlert,
  type ScheduleType,
  type DcaAllocationMode,
  type TaxImpactGateMode,
  type TriggerCondition,
} from "@/api/alerts";
import { type AccountTaxType, type InvestmentHorizon } from "@/api/assets";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";
import { effectiveNotifyTime } from "@/constants/serverSchedule";
import { invalidateRebalancingAlertData } from "@/utils/queryInvalidation";
import { extractErrorMessage, getHttpStatus } from "@/utils/error";
import { toast } from "@/utils/toast";
import { recommendDriftThresholdPct } from "@/utils/rebalancingThresholdRecommendation";
import { isAutoExecutableAccount } from "@/utils/accounts";
import { accountsQuery, marketSignalQuery } from "@/api/queryOptions";
import { DCA_AMOUNT_MIN_KRW, isDcaAutoBuyPreset } from "@/utils/dcaAutoBuy";

const NEEDS_DAY_OF_MONTH: ScheduleType[] = ["MONTHLY", "QUARTERLY", "SEMIANNUAL", "ANNUAL"];

interface UseRebalancingAlertFormOpts {
  portfolioId: string;
  accountIds?: string[] | null;
  /** 지정 시 이 계좌 전용 알림(PER_ACCOUNT 스코프)을 조회/저장한다 (실행계좌 선택과는 별개 개념). */
  targetAccountId?: string;
}

export function useRebalancingAlertQueries({
  portfolioId,
  accountIds,
  targetAccountId,
}: UseRebalancingAlertFormOpts) {
  const {
    data: alert,
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: targetAccountId
      ? QUERY_KEYS.rebalancingAlertByAccount(portfolioId, targetAccountId)
      : QUERY_KEYS.rebalancingAlert(portfolioId),
    queryFn: () =>
      targetAccountId
        ? fetchAccountRebalancingAlert(portfolioId, targetAccountId)
        : fetchRebalancingAlert(portfolioId),
    staleTime: STALE_TIME.MEDIUM,
    retry: (failureCount, error: unknown) => {
      const status = getHttpStatus(error);
      return status === 404 ? false : failureCount < 2;
    },
  });

  const { data: accounts = [], isLoading: accountsLoading } = useQuery(accountsQuery);

  const { data: marketSignal } = useQuery(marketSignalQuery);

  const autoExecutionAccounts = accounts.filter(
    (a) =>
      isAutoExecutableAccount(a.asset_type) &&
      a.is_active &&
      (accountIds == null || accountIds.includes(a.id)),
  );

  const targetAccount = targetAccountId
    ? accounts.find((a) => a.id === targetAccountId)
    : undefined;
  const targetAccountIsAutoEligible = targetAccountId
    ? !!targetAccount && isAutoExecutableAccount(targetAccount.asset_type)
    : true;

  return {
    alert: alert ?? null,
    isLoading: isLoading || (targetAccountId ? accountsLoading : false),
    // 404(알림 없음)는 null로 온다 — 이건 진짜 조회 실패다. 기본 폼을 보여주면 저장 시 기존 AUTO 설정을 덮어쓴다.
    loadFailed: isError && alert === undefined,
    retryLoad: refetch,
    autoExecutionAccounts,
    targetAccountIsAutoEligible,
    targetAccountTaxType: targetAccount?.tax_type,
    targetAccountInvestmentHorizon: targetAccount?.investment_horizon,
    marketSignal,
  };
}

interface UseRebalancingAlertFormStateOpts {
  alert: RebalancingAlert | null;
  portfolioId: string;
  /** 지정 시 계좌별 독립 설정(PER_ACCOUNT) API로 저장/삭제한다. */
  targetAccountId?: string;
  /** 대상 계좌의 tax_type/investment_horizon — 신규 알림 생성 시 임계값 추천에 사용. */
  targetAccountTaxType?: AccountTaxType;
  targetAccountInvestmentHorizon?: InvestmentHorizon | null;
  onClose: () => void;
}

export function useRebalancingAlertFormState({
  alert,
  portfolioId,
  targetAccountId,
  targetAccountTaxType,
  targetAccountInvestmentHorizon,
  onClose,
}: UseRebalancingAlertFormStateOpts) {
  const qc = useQueryClient();

  // 계좌 유형 기반 추천값 — 신규 알림 생성 시에만 초기값으로 사용, 기존 알림은 저장된 값을 유지한다.
  const recommendedThreshold = recommendDriftThresholdPct(
    targetAccountTaxType,
    targetAccountInvestmentHorizon,
  );

  const [scheduleType, setScheduleType] = useState<ScheduleType>(alert?.schedule_type ?? "DAILY");
  const [dayOfWeek, setDayOfWeek] = useState(alert?.schedule_day_of_week ?? 0);
  const [dayOfMonth, setDayOfMonth] = useState(alert?.schedule_day_of_month ?? 1);
  const [triggerCondition, setTriggerCondition] = useState<TriggerCondition>(
    alert?.trigger_condition ?? "DRIFT_ONLY",
  );
  const [threshold, setThreshold] = useState(alert?.threshold_pct ?? recommendedThreshold);
  const [relativeThreshold, setRelativeThreshold] = useState<number | null>(
    alert?.relative_threshold_pct ?? null,
  );
  const [mode, setMode] = useState<"NOTIFY" | "AUTO">(alert?.mode ?? "NOTIFY");
  const [strategy, setStrategy] = useState<"FULL" | "BUY_ONLY" | "TWO_PHASE">(
    alert?.strategy ?? "BUY_ONLY",
  );
  const [accountId, setAccountId] = useState<string>(alert?.account_id ?? targetAccountId ?? "");
  const [orderType, setOrderType] = useState<"MARKET" | "LIMIT">(alert?.order_type ?? "MARKET");
  const [marketConditionMode, setMarketConditionMode] = useState<MarketConditionMode>(
    alert?.market_condition_mode ?? "DISABLED",
  );
  const [autoExecutionTime, setAutoExecutionTime] = useState<string>(
    alert?.auto_execution_time ?? "09:05",
  );
  const [notifyTime, setNotifyTime] = useState<string>(
    effectiveNotifyTime(alert?.notify_time ?? "08:30"),
  );
  const [buyWaitMinutes, setBuyWaitMinutes] = useState<number>(alert?.buy_wait_minutes ?? 10);
  const [taxImpactGateMode, setTaxImpactGateMode] = useState<TaxImpactGateMode>(
    alert?.tax_impact_gate_mode ?? "DISABLED",
  );
  const [maxTaxImpactKrw, setMaxTaxImpactKrw] = useState<number | null>(
    alert?.max_tax_impact_krw ?? null,
  );
  const [dcaAmountKrw, setDcaAmountKrw] = useState<number | null>(alert?.dca_amount_krw ?? null);
  const [dcaAllocationMode, setDcaAllocationMode] = useState<DcaAllocationMode>(
    alert?.dca_allocation_mode ?? "TARGET",
  );
  const [tradeToBand, setTradeToBand] = useState<boolean>(alert?.trade_to_band ?? false);
  const [minTradeKrw, setMinTradeKrw] = useState<number | null>(alert?.min_trade_krw ?? null);
  // 정액은 적립식 프리셋 조합에서만 저장된다(백엔드가 다른 조합이면 422) — 화면 값도 같은 규칙으로 판정
  const isDcaPreset = isDcaAutoBuyPreset({
    schedule_type: scheduleType,
    trigger_condition: triggerCondition,
    mode,
    strategy,
  });

  // 저장된 알림과 화면 값이 다른지 — "지금 계획 생성"은 임계치·트리거 등을 저장된 행에서 읽으므로,
  // 미저장 변경이 있으면 저장 값과 화면 값이 섞인 계획이 만들어진다(plans/63 P4-2)
  const isDirty =
    !!alert &&
    (threshold !== alert.threshold_pct ||
      relativeThreshold !== (alert.relative_threshold_pct ?? null) ||
      scheduleType !== alert.schedule_type ||
      triggerCondition !== (alert.trigger_condition ?? "DRIFT_ONLY") ||
      mode !== alert.mode ||
      strategy !== alert.strategy ||
      accountId !== (alert.account_id ?? targetAccountId ?? "") ||
      orderType !== alert.order_type ||
      marketConditionMode !== (alert.market_condition_mode ?? "DISABLED") ||
      buyWaitMinutes !== (alert.buy_wait_minutes ?? 10) ||
      taxImpactGateMode !== (alert.tax_impact_gate_mode ?? "DISABLED") ||
      maxTaxImpactKrw !== (alert.max_tax_impact_krw ?? null) ||
      (isDcaPreset ? dcaAmountKrw : null) !== (alert.dca_amount_krw ?? null) ||
      dcaAllocationMode !== (alert.dca_allocation_mode ?? "TARGET") ||
      tradeToBand !== (alert.trade_to_band ?? false) ||
      minTradeKrw !== (alert.min_trade_krw ?? null));

  const upsertMut = useMutation({
    mutationFn: () => {
      if (mode === "AUTO" && !accountId) {
        throw new Error("자동 실행 모드에는 실행 계좌를 선택해야 합니다");
      }
      if (
        mode === "AUTO" &&
        taxImpactGateMode === "ENABLED" &&
        !(maxTaxImpactKrw && maxTaxImpactKrw > 0)
      ) {
        throw new Error("세금영향 게이트를 켰다면 추정 양도세 상한을 입력해야 합니다");
      }
      if (isDcaPreset && dcaAmountKrw !== null && dcaAmountKrw < DCA_AMOUNT_MIN_KRW) {
        throw new Error(
          `적립 금액은 ${DCA_AMOUNT_MIN_KRW.toLocaleString("ko-KR")}원 이상이어야 합니다`,
        );
      }

      const body = {
        threshold_pct: threshold,
        // 상대 기준은 이탈 판정에만 쓰인다 — 스케줄만이면 저장하지 않는다(서버 판정도 무시)
        relative_threshold_pct: triggerCondition === "SCHEDULE_ONLY" ? null : relativeThreshold,
        schedule_type: scheduleType,
        schedule_day_of_week: scheduleType === "WEEKLY" ? dayOfWeek : null,
        schedule_day_of_month: NEEDS_DAY_OF_MONTH.includes(scheduleType) ? dayOfMonth : null,
        trigger_condition: triggerCondition,
        mode,
        strategy,
        account_id: mode === "AUTO" && accountId ? accountId : null,
        order_type: orderType,
        market_condition_mode: mode === "AUTO" ? marketConditionMode : "DISABLED",
        auto_execution_time: mode === "AUTO" && autoExecutionTime ? autoExecutionTime : null,
        notify_time: notifyTime,
        buy_wait_minutes: buyWaitMinutes,
        tax_impact_gate_mode: mode === "AUTO" ? taxImpactGateMode : "DISABLED",
        max_tax_impact_krw:
          mode === "AUTO" && taxImpactGateMode === "ENABLED" ? maxTaxImpactKrw : null,
        dca_amount_krw: isDcaPreset ? dcaAmountKrw : null,
        // 분할 방식은 정액일 때만, 경계 거래는 이탈 기준으로 주문하는 자동 실행에서만 의미가 있다
        dca_allocation_mode: isDcaPreset && dcaAmountKrw ? dcaAllocationMode : "TARGET",
        trade_to_band:
          mode === "AUTO" && triggerCondition !== "SCHEDULE_ONLY" ? tradeToBand : false,
        // 정액 적립은 금액을 나눠 사는 것이라 최소 거래액으로 지우면 그 종목 몫이 조용히 사라진다(plans/146 A5)
        min_trade_krw: mode === "AUTO" && !(isDcaPreset && dcaAmountKrw) ? minTradeKrw : null,
      };
      return targetAccountId
        ? upsertAccountRebalancingAlert(portfolioId, targetAccountId, body)
        : upsertRebalancingAlert(portfolioId, body);
    },
    onSuccess: () => {
      void invalidateRebalancingAlertData(qc, portfolioId);
      toast("설정이 저장되었습니다", "success");
      onClose();
    },
    onError: (e) => toast(extractErrorMessage(e, "설정 저장에 실패했습니다")),
  });

  const deleteMut = useMutation({
    mutationFn: () =>
      targetAccountId
        ? deleteAccountRebalancingAlert(portfolioId, targetAccountId)
        : deleteRebalancingAlert(portfolioId),
    onSuccess: () => {
      void invalidateRebalancingAlertData(qc, portfolioId);
      toast("설정이 해제되었습니다", "success");
      onClose();
    },
    onError: (e) => toast(extractErrorMessage(e, "설정 해제에 실패했습니다")),
  });

  return {
    // form state
    scheduleType,
    setScheduleType,
    dayOfWeek,
    setDayOfWeek,
    dayOfMonth,
    setDayOfMonth,
    triggerCondition,
    setTriggerCondition,
    threshold,
    setThreshold,
    relativeThreshold,
    setRelativeThreshold,
    recommendedThreshold,
    isNewAlert: !alert,
    isDirty,
    mode,
    setMode,
    strategy,
    setStrategy,
    accountId,
    setAccountId,
    orderType,
    setOrderType,
    marketConditionMode,
    setMarketConditionMode,
    autoExecutionTime,
    setAutoExecutionTime,
    notifyTime,
    setNotifyTime,
    buyWaitMinutes,
    setBuyWaitMinutes,
    taxImpactGateMode,
    setTaxImpactGateMode,
    maxTaxImpactKrw,
    setMaxTaxImpactKrw,
    dcaAmountKrw,
    setDcaAmountKrw,
    dcaAllocationMode,
    setDcaAllocationMode,
    tradeToBand,
    setTradeToBand,
    minTradeKrw,
    setMinTradeKrw,
    isDcaPreset,
    // mutations
    upsertMut,
    deleteMut,
    isPending: upsertMut.isPending || deleteMut.isPending,
  };
}

/** 알림 모달의 각 섹션 컴포넌트(alertModal/)가 공유하는 폼 상태 타입. */
export type RebalancingAlertFormState = ReturnType<typeof useRebalancingAlertFormState>;
