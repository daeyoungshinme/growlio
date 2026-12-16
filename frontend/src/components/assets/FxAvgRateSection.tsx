import { useId, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { updateFxAvgRate } from "@/api/assets";
import type { FxRateSource } from "@/api/invest";
import { INPUT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { extractErrorMessage } from "@/utils/error";
import { fmtFxRate } from "@/utils/format";
import { invalidateFxAvgRateData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";

/** 서버 `FxAvgRateUpdate`와 같은 범위 */
const MIN_RATE = 500;
const MAX_RATE = 3000;

const ACTION_CLASS = `${TOUCH_TARGET_MIN_MOBILE_ONLY} px-2 text-xs font-medium text-blue-600 dark:text-blue-400 disabled:opacity-50`;

interface Props {
  accountId: string;
  rate: number | null;
  source: FxRateSource | null;
  /** 동기화가 환전 내역으로 자동 계산하는 증권사(메리츠·키움) */
  autoSupported: boolean;
}

/** 달러 평균 환전 환율 입력(plans/228) — 계좌 수정 저장과 따로 바로 반영한다. 직접 입력한 값은 동기화가 덮지 않는다. */
export default function FxAvgRateSection({ accountId, rate, source, autoSupported }: Props) {
  const queryClient = useQueryClient();
  const inputId = useId();
  const [saved, setSaved] = useState({ rate, source });
  const [value, setValue] = useState(source === "MANUAL" && rate != null ? String(rate) : "");

  const mutation = useMutation({
    mutationFn: (next: number | null) => updateFxAvgRate(accountId, next),
    onSuccess: (data, next) => {
      setSaved({ rate: data.fx_avg_rate ?? null, source: data.fx_avg_rate_source ?? null });
      if (next === null) setValue("");
      void invalidateFxAvgRateData(queryClient);
      toast(
        next !== null
          ? "평균 환전 환율을 저장했습니다"
          : autoSupported
            ? "다음 동기화 때 환전 내역을 처음부터 다시 읽어 계산합니다"
            : "평균 환전 환율을 지웠습니다",
        "success",
      );
    },
    onError: (e) => toast(extractErrorMessage(e, "평균 환전 환율을 저장하지 못했습니다"), "error"),
  });

  const parsed = Number(value);
  const valid = value.trim() !== "" && parsed >= MIN_RATE && parsed <= MAX_RATE;

  return (
    <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-3">
      <label htmlFor={inputId} className="text-sm text-gray-700 dark:text-gray-300">
        달러 평균 환전 환율
      </label>
      <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
        {saved.source === "BROKER" && saved.rate != null
          ? `환전 내역으로 계산한 값은 ${fmtFxRate(saved.rate)}입니다. 직접 입력하면 그 값을 씁니다.`
          : autoSupported
            ? "비워 두면 동기화할 때 환전 내역으로 자동 계산합니다."
            : "달러를 바꿀 때 적용된 평균 환율을 넣으면 환차손익을 계산합니다."}{" "}
        증권사 앱에 보이는 지금 환율이 아니라, 달러를 산 환율의 평균입니다.
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input
          id={inputId}
          type="number"
          inputMode="decimal"
          step="0.01"
          min={MIN_RATE}
          max={MAX_RATE}
          placeholder={autoSupported ? "자동 계산" : "예: 1380.5"}
          value={value}
          disabled={mutation.isPending}
          onChange={(e) => setValue(e.target.value)}
          className={`${INPUT_SM} w-32`}
        />
        <button
          type="button"
          onClick={() => mutation.mutate(parsed)}
          disabled={!valid || mutation.isPending}
          className={ACTION_CLASS}
        >
          환율 저장
        </button>
        {saved.source === "MANUAL" && (
          <button
            type="button"
            onClick={() => mutation.mutate(null)}
            disabled={mutation.isPending}
            className={ACTION_CLASS}
          >
            {autoSupported ? "자동 계산으로 되돌리기" : "지우기"}
          </button>
        )}
      </div>
      {value.trim() !== "" && !valid && (
        <p className="mt-1 text-xs text-red-600 dark:text-red-400">
          {MIN_RATE}~{MAX_RATE.toLocaleString("ko-KR")}원 사이로 입력해 주세요.
        </p>
      )}
    </div>
  );
}
