import { Link } from "react-router-dom";
import type { FxVerdict, FxVerdictLevel, FxVerdictReason } from "@/api/invest";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { fmtUsdWhole } from "@/utils/format";
import { rebalancingUrl } from "@/utils/rebalancingUrl";

const LEVEL_LABEL: Record<FxVerdictLevel, { text: string; className: string }> = {
  GOOD: {
    text: "지금 환전 괜찮아요",
    className: "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300",
  },
  PARTIAL: {
    text: "나눠서 일부만 환전해 보세요",
    className: "bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-200",
  },
  WAIT: {
    text: "급하지 않으면 기다려 보세요",
    className: "bg-rose-50 text-rose-800 dark:bg-rose-950/40 dark:text-rose-300",
  },
};

const TONE_DOT: Record<FxVerdictReason["tone"], string> = {
  GOOD: "bg-emerald-500",
  NEUTRAL: "bg-gray-400 dark:bg-gray-500",
  BAD: "bg-rose-500",
};

interface Props {
  verdict: FxVerdict;
  /** 환전을 기다리는 적립 매수가 있으면 이력 링크를 함께 보인다 */
  waitingFxUsd: number;
}

/**
 * "지금 환전해도 되나" 판정(plans/253). 단계는 서버가 정한다(1·3·5년 위치 + 20일선 급등락).
 * 급한 금액은 단계와 별개로 위에 따로 보인다. 거시 참고 줄은 단계에 쓰이지 않는다.
 */
export default function FxVerdictBlock({ verdict, waitingFxUsd }: Props) {
  const label = LEVEL_LABEL[verdict.level];
  // 급한 사유는 위 배너가 보여 주므로 근거 목록에서는 뺀다
  const reasons = verdict.reasons.filter((r) => r.kind !== "URGENT");
  return (
    <section aria-label="지금 환전 판정" className="space-y-2">
      {verdict.urgent_usd > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
          <span>
            <span className="font-semibold">{fmtUsdWhole(verdict.urgent_usd)}</span>는 환율과
            상관없이 지금 환전하세요
            {verdict.urgent_reason && <> — {verdict.urgent_reason}</>}
          </span>
          {waitingFxUsd > 0 && (
            <Link
              to={rebalancingUrl({ tab: "이력" })}
              className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} font-medium text-amber-900 underline dark:text-amber-200`}
            >
              대기 중인 매수 보기
            </Link>
          )}
        </div>
      )}
      <p className={`rounded-lg px-3 py-2.5 text-base font-semibold ${label.className}`}>
        {verdict.urgent_usd > 0 ? `나머지는 — ${label.text}` : label.text}
      </p>
      {reasons.length > 0 && (
        <ul className="space-y-1 px-1">
          {reasons.map((r) => (
            <li
              key={r.text}
              className={`flex items-start gap-2 text-sm ${
                r.kind === "MACRO"
                  ? "text-gray-500 dark:text-gray-400"
                  : "text-gray-700 dark:text-gray-300"
              }`}
            >
              <span
                aria-hidden="true"
                className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${TONE_DOT[r.tone]}`}
              />
              <span>{r.text}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-gray-400 dark:text-gray-500">
        과거 환율 위치로 본 참고 판정이며 예측이 아닙니다.
      </p>
    </section>
  );
}
