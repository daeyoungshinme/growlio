import { useId } from "react";
import { Link } from "react-router-dom";
import { ChevronDown } from "lucide-react";
import type { FxVerdict, FxVerdictLevel, FxVerdictReason } from "@/api/invest";
import {
  TOUCH_TARGET_COMPACT_MOBILE_ONLY,
  TOUCH_TARGET_MIN_MOBILE_ONLY,
} from "@/constants/uiSizes";
import { useCollapsible } from "@/hooks/useCollapsible";
import { fmtUsdWhole } from "@/utils/format";
import { rebalancingUrl } from "@/utils/rebalancingUrl";

/*
 * "지금 환전해도 되나" 판정(plans/253). 단계는 서버가 정한다(1·3·5년 위치 + 20일선 급등락).
 * 자리를 덜 차지하게 판정은 환율 옆 배지, 위치는 한 줄 요약, 급등락·참고는 요약 줄 끝 "근거" 버튼으로 나눠 보인다(253 후속).
 * "예측이 아님" 고지는 위치 블록 아래에 한 번만 있다.
 */

const LEVEL_LABEL: Record<FxVerdictLevel, { text: string; className: string }> = {
  GOOD: {
    text: "지금 환전 괜찮아요",
    className: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300",
  },
  PARTIAL: {
    text: "나눠서 일부만",
    className: "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300",
  },
  WAIT: {
    text: "급하지 않으면 기다리기",
    className: "bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300",
  },
};

const TONE_DOT: Record<FxVerdictReason["tone"], string> = {
  GOOD: "bg-emerald-500",
  NEUTRAL: "bg-gray-400 dark:bg-gray-500",
  BAD: "bg-rose-500",
};

/** 위치 블록 머리줄의 판정 배지 — 1년 zone 배지 자리에 들어간다 */
export function FxVerdictBadge({ level }: { level: FxVerdictLevel }) {
  const label = LEVEL_LABEL[level];
  return (
    <span className={`rounded-full px-2.5 py-0.5 text-sm font-semibold ${label.className}`}>
      {label.text}
    </span>
  );
}

/** 위치와 상관없이 지금 환전할 금액(대기 매수·7일 안 적립 부족분) — 행동이 필요해 접지 않는다 */
export function FxUrgentBanner({
  verdict,
  waitingFxUsd,
}: {
  verdict: FxVerdict;
  /** 환전을 기다리는 적립 매수가 있으면 이력 링크를 함께 보인다 */
  waitingFxUsd: number;
}) {
  if (verdict.urgent_usd <= 0) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
      <span>
        <span className="font-semibold">{fmtUsdWhole(verdict.urgent_usd)}</span>는 환율과 상관없이
        지금 환전하세요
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
  );
}

/**
 * 배지 아래 위치 요약 한 줄 + 줄 끝 "근거" 버튼(열면 아래에 목록). POSITION 근거는 요약 줄이, URGENT는 배너가
 * 대신하므로 목록에는 급등락(MOMENTUM)·참고(MACRO)만 넣는다. 넣을 게 없으면 버튼을 숨긴다.
 * 별도 접기 줄을 두면 한 줄을 더 차지해 요약 줄 끝에 붙인다(253 후속).
 */
export function FxVerdictDetails({ verdict, summary }: { verdict: FxVerdict; summary: string }) {
  const [open, toggle] = useCollapsible(false, "growlio:fxPlan:verdictOpen");
  const listId = useId();
  const reasons = verdict.reasons.filter((r) => r.kind === "MOMENTUM" || r.kind === "MACRO");
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-2 text-xs text-gray-500 dark:text-gray-400">
        <span className="tabular-nums">{summary}</span>
        {reasons.length > 0 && (
          <button
            type="button"
            onClick={toggle}
            aria-expanded={open}
            aria-controls={listId}
            aria-label="판정 근거"
            className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} -my-2 gap-0.5 font-medium text-blue-600 dark:text-blue-400`}
          >
            근거
            <ChevronDown
              size={14}
              aria-hidden="true"
              className={`transition-transform duration-200 ${open ? "rotate-180" : ""}`}
            />
          </button>
        )}
      </div>
      {open && reasons.length > 0 && (
        <ul id={listId} className="space-y-1">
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
    </div>
  );
}
