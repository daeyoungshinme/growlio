import type { RebalancingAlertFormState } from "@/hooks/useRebalancingAlertForm";
import { autoExecutionTimeWarning } from "@/constants/serverSchedule";

/** 고른 자동 실행 시각에 주문이 나가지 않거나 늦어질 수 있으면 이유를 알린다(빠른 설정·고급 설정 공용). */
export function AutoExecutionTimeNotice({ form }: { form: RebalancingAlertFormState }) {
  const warning = autoExecutionTimeWarning(
    form.autoExecutionTime,
    form.buyWaitMinutes,
    form.isDcaPreset && !!form.dcaAmountKrw,
  );
  if (!warning) return null;
  return (
    <p role="status" className="mt-1 text-xs text-amber-600 dark:text-amber-400 leading-relaxed">
      {warning}
    </p>
  );
}
