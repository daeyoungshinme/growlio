import { useId, useMemo, useState } from "react";
import type { DCAProjectionPoint, GoalTimeline } from "@/api/invest";
import AccelerationScenarios from "@/components/invest/scenario/AccelerationScenarios";
import AmountUnitButtons from "@/components/common/AmountUnitButtons";
import { INPUT_SM, LABEL_SM } from "@/constants/inputStyles";
import { fmtKrw, fmtKrwPreview } from "@/utils/format";
import {
  compareScenarios,
  fmtDeltaMonths,
  fmtYearMonth,
  scenarioStart,
  SCENARIO_HORIZON_YEARS,
  type ScenarioInput,
} from "@/utils/scenarioCompare";

interface CompareProps {
  points: DCAProjectionPoint[];
  monthlyDepositAmount: number;
  goalAnnualReturnPct: number;
  goalAmount: number;
}

interface Draft {
  deposit: string;
  ret: string;
}

const toNumber = (raw: string) => {
  const n = Number(raw);
  return Number.isFinite(n) && n >= 0 ? n : 0;
};

function ScenarioFields({
  title,
  draft,
  onChange,
}: {
  title: string;
  draft: Draft;
  onChange: (next: Draft) => void;
}) {
  const depositId = useId();
  const returnId = useId();
  const deposit = toNumber(draft.deposit);
  return (
    <fieldset className="rounded-lg border border-gray-100 dark:border-gray-700 p-3">
      <legend className="px-1 text-sm font-semibold text-gray-800 dark:text-gray-200">
        {title}
      </legend>
      <label htmlFor={depositId} className={`block mb-1 ${LABEL_SM}`}>
        월 적립액
      </label>
      <input
        id={depositId}
        type="number"
        inputMode="numeric"
        min={0}
        value={draft.deposit}
        onChange={(e) => onChange({ ...draft, deposit: e.target.value })}
        className={`w-full ${INPUT_SM}`}
      />
      <p className="text-xs font-medium text-blue-600 dark:text-blue-400 mt-1">
        {fmtKrwPreview(deposit)}
      </p>
      <AmountUnitButtons onAdd={(d) => onChange({ ...draft, deposit: String(deposit + d) })} />
      <label htmlFor={returnId} className={`block mt-3 mb-1 ${LABEL_SM}`}>
        연 수익률(%)
      </label>
      <input
        id={returnId}
        type="number"
        inputMode="decimal"
        min={0}
        max={30}
        step={0.5}
        value={draft.ret}
        onChange={(e) => onChange({ ...draft, ret: e.target.value })}
        className={`w-full ${INPUT_SM}`}
      />
    </fieldset>
  );
}

/** 월 적립액·수익률을 바꿔 목표 달성 시점을 비교한다(plans/261 F). 저장하지 않는다 */
function ManualScenarioCompare({
  points,
  monthlyDepositAmount,
  goalAnnualReturnPct,
  goalAmount,
}: CompareProps) {
  const [drafts, setDrafts] = useState<[Draft, Draft]>(() => [
    { deposit: String(Math.round(monthlyDepositAmount * 1.5)), ret: String(goalAnnualReturnPct) },
    { deposit: String(monthlyDepositAmount), ret: String(Math.max(0, goalAnnualReturnPct - 2)) },
  ]);
  const start = useMemo(() => scenarioStart(points), [points]);

  const scenarios: ScenarioInput[] = [
    { monthlyDeposit: monthlyDepositAmount, annualReturnPct: goalAnnualReturnPct },
    ...drafts.map((d) => ({
      monthlyDeposit: toNumber(d.deposit),
      annualReturnPct: Math.min(30, toNumber(d.ret)),
    })),
  ];
  const results = start ? compareScenarios(start, goalAmount, scenarios) : [];
  const names = ["현재 설정", "시나리오 A", "시나리오 B"];

  if (!start) return <p className={LABEL_SM}>적립 계획 데이터가 없어 비교할 수 없습니다.</p>;

  return (
    <section className="space-y-4">
      <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-50">직접 바꿔 보기</h3>
      <p className={LABEL_SM}>
        {start.fromPlan ? "계획 시작값" : `${fmtYearMonth(start.month)} 자산`} {fmtKrw(start.value)}
        에서 출발해 목표 {fmtKrw(goalAmount)}에 닿는 시점을 비교합니다. 저장되지 않습니다.
      </p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {drafts.map((d, i) => (
          <ScenarioFields
            key={names[i + 1]}
            title={names[i + 1] ?? ""}
            draft={d}
            onChange={(next) =>
              setDrafts((prev) => {
                const copy: [Draft, Draft] = [prev[0], prev[1]];
                copy[i] = next;
                return copy;
              })
            }
          />
        ))}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead>
            <tr className="text-xs text-gray-500 dark:text-gray-400">
              <th className="text-left font-medium py-1">시나리오</th>
              <th className="text-right font-medium py-1">목표 달성</th>
              {SCENARIO_HORIZON_YEARS.map((y) => (
                <th key={y} className="text-right font-medium py-1">
                  {y}년 뒤
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700/60">
            {results.map((r, i) => {
              const s = scenarios[i];
              return (
                <tr key={names[i]}>
                  <td className="py-2 pr-2">
                    <p className="font-medium text-gray-800 dark:text-gray-200">{names[i]}</p>
                    {s && (
                      <p className="text-xs text-gray-500 dark:text-gray-400">
                        월 {fmtKrw(s.monthlyDeposit)} · 연 {s.annualReturnPct}%
                      </p>
                    )}
                  </td>
                  <td className="py-2 text-right">
                    <p className="text-gray-900 dark:text-gray-100">
                      {r.reachMonth ? fmtYearMonth(r.reachMonth) : "50년 안에 못 닿아요"}
                    </p>
                    {r.deltaMonths != null && (
                      <p
                        className={`text-xs ${r.deltaMonths < 0 ? "text-blue-600 dark:text-blue-400" : r.deltaMonths > 0 ? "text-amber-600 dark:text-amber-400" : "text-gray-500"}`}
                      >
                        {fmtDeltaMonths(r.deltaMonths)}
                      </p>
                    )}
                  </td>
                  {r.valueAtYears.map((v) => (
                    <td key={v.years} className="py-2 text-right text-gray-700 dark:text-gray-300">
                      {fmtKrw(v.value)}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className={LABEL_SM}>
        매달 같은 금액을 넣고 수익률이 일정하다고 가정한 이론값입니다. 실제 수익률은 해마다
        달라집니다.
      </p>
    </section>
  );
}

/**
 * 계획 › 적립 계획 "목표 시나리오"(plans/267 A3) — 위는 서버가 계산한 "N년 앞당기려면", 아래는 직접 입력 비교.
 * 예전 차트의 보수·공격 토글과 목표 달성 전망의 "더 빨리 달성하려면?"을 이 카드 하나로 모았다
 */
export default function ScenarioCompareCard({
  points,
  timeline,
  monthlyDepositAmount,
  goalAnnualReturnPct,
  goalAmount,
}: {
  points: DCAProjectionPoint[];
  timeline: GoalTimeline;
  monthlyDepositAmount: number | null | undefined;
  goalAnnualReturnPct: number | null | undefined;
  goalAmount: number | null | undefined;
}) {
  return (
    <div className="space-y-5">
      <AccelerationScenarios scenarios={timeline.acceleration_scenarios} />
      {monthlyDepositAmount != null && goalAnnualReturnPct != null && goalAmount != null && (
        <ManualScenarioCompare
          points={points}
          monthlyDepositAmount={monthlyDepositAmount}
          goalAnnualReturnPct={goalAnnualReturnPct}
          goalAmount={goalAmount}
        />
      )}
    </div>
  );
}
