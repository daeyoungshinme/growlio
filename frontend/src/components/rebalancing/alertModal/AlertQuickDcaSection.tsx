import { useId } from "react";
import type { AssetAccount } from "@/api/assets";
import type { RebalancingAlertFormState } from "@/hooks/useRebalancingAlertForm";
import { INPUT_SM } from "@/constants/inputStyles";
import AutoExecutionAccountPicker from "./AutoExecutionAccountPicker";
import { AutoExecutionTimeNotice } from "./AutoExecutionTimeNotice";
import { DcaAmountField } from "./DcaAmountField";

const inputClass = `w-full ${INPUT_SM}`;

interface Props {
  form: RebalancingAlertFormState;
  portfolioId: string;
  autoExecutionAccounts: AssetAccount[];
  onSwitchToAdvanced: () => void;
}

/** "정기 적립식 자동매수" 빠른 설정 — 매월 며칠/실행 계좌만 고르면 되도록 스케줄/조건/모드/전략은
 * RebalancingAlertModal이 미리 고정값으로 세팅해둔 상태에서 렌더된다 (DCA_AUTO_BUY_THRESHOLD_PCT 등). */
export function AlertQuickDcaSection({
  form,
  portfolioId,
  autoExecutionAccounts,
  onSwitchToAdvanced,
}: Props) {
  const uid = useId();
  return (
    <div className="space-y-4">
      <p className="text-xs text-blue-700 dark:text-blue-300 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-lg px-3 py-2 leading-relaxed">
        매월 지정한 날짜에 정한 금액(비우면 예수금 전체)을 포트폴리오 목표 비중대로 나눠 자동
        매수합니다. 미리 계좌에 입금해두세요 (Growlio가 은행 이체·환전을 대신 해주지는 않습니다).
        토스 계좌는 자동매수를 지원하지 않습니다.
      </p>

      <div>
        <label
          htmlFor={`${uid}-day`}
          className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2"
        >
          매수 일자
        </label>
        <div className="flex items-center gap-2">
          <select
            id={`${uid}-day`}
            value={form.dayOfMonth}
            onChange={(e) => form.setDayOfMonth(Number(e.target.value))}
            className="border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-3 py-1.5 text-sm focus:outline-hidden focus:ring-2 focus:ring-blue-500"
          >
            {Array.from({ length: 28 }, (_, i) => i + 1).map((d) => (
              <option key={d} value={d}>
                {d}일
              </option>
            ))}
          </select>
          <span className="text-xs text-gray-400 dark:text-gray-500">매달 이 날짜에 매수</span>
        </div>
      </div>

      <div>
        {/* 선택 상자는 계좌 2개 이상일 때만 — 그 밖엔 가리킬 컨트롤이 없어 제목만 둔다 */}
        {autoExecutionAccounts.length > 1 ? (
          <label
            htmlFor={`${uid}-account`}
            className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2"
          >
            실행 계좌
          </label>
        ) : (
          <p className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
            실행 계좌
          </p>
        )}
        <AutoExecutionAccountPicker
          id={`${uid}-account`}
          accounts={autoExecutionAccounts}
          value={form.accountId}
          onChange={form.setAccountId}
        />
      </div>

      <DcaAmountField
        form={form}
        portfolioId={portfolioId}
        autoExecutionAccounts={autoExecutionAccounts}
      />

      <details className="text-xs text-gray-500 dark:text-gray-400">
        <summary className="cursor-pointer select-none">고급 옵션 (실행 시각)</summary>
        <div className="mt-2">
          <input
            type="time"
            step={300}
            value={form.autoExecutionTime}
            onChange={(e) => form.setAutoExecutionTime(e.target.value)}
            className={inputClass}
          />
          <p className="mt-1">
            지정 시각에 매수 계획이 생성되고, 대기 후 자동 실행됩니다. 그 시각에 닫혀 있는 시장의
            몫은 다음 개장 때 체결돼요(예: 저녁 시각이면 국내 몫은 다음 날 아침).
          </p>
          <AutoExecutionTimeNotice form={form} />
        </div>
      </details>

      <button
        type="button"
        onClick={onSwitchToAdvanced}
        className="text-xs text-gray-400 dark:text-gray-500 hover:text-gray-600 dark:hover:text-gray-300 underline underline-offset-2"
      >
        드리프트 조건·매도 등 직접 설정하기 (고급)
      </button>
    </div>
  );
}
