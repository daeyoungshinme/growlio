import { useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Settings2 } from "lucide-react";
import type { DCAAnalysisData } from "@/api/invest";
import { settingsQuery } from "@/api/queryOptions";
import { updateGoalSettings, type SettingsData } from "@/api/settings";
import ConfirmModal from "@/components/common/ConfirmModal";
import CollapsibleSection from "@/components/common/CollapsibleSection";
import EmptyState from "@/components/common/EmptyState";
import SkeletonCard from "@/components/common/SkeletonCard";
import RetirementPlanSettingsModal from "@/components/invest/RetirementPlanSettingsModal";
import { RETIREMENT_DEFAULTS, RETIREMENT_LIMITS } from "@/constants/retirementPlan";
import { TOUCH_HEIGHT_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { useCollapsible } from "@/hooks/useCollapsible";
import { useRetirementPlanSettings } from "@/hooks/useRetirementPlanSettings";
import { extractErrorMessage } from "@/utils/error";
import { fmtKrw, fmtMonth, localToday } from "@/utils/format";
import { invalidateDcaData } from "@/utils/queryInvalidation";
import {
  computeRetirementGap,
  computeRetirementPlan,
  toTodayPrice,
  type RetirementInputs,
  type RetirementPlan,
} from "@/utils/retirementPlan";
import { toast } from "@/utils/toast";

/** 물가 민감도 폭(%p) */
const INFLATION_SPREAD = 1;
/** 목표 금액으로 적용할 때 올림 단위 */
const GOAL_ROUND_UNIT = 10_000;
/** 이 비율 안의 차이는 같은 금액으로 본다 — 남은 개월이 줄며 필요 자금이 매달 조금씩 달라진다 */
const GOAL_SIMILAR_RATIO = 0.01;

const WARN = "text-amber-600 dark:text-amber-400";
const GOOD = "text-emerald-600 dark:text-emerald-400";
const SECTION = "border-t border-gray-100 dark:border-gray-700 pt-3";
const SECTION_TITLE = "text-sm font-semibold text-gray-900 dark:text-gray-50 mb-1";

/** 계산에 꼭 필요한 값이 없으면 null */
function toInputs(s: SettingsData, today: string): RetirementInputs | null {
  if (!s.retirement_monthly_expense_krw || !s.retirement_target_year || !s.birth_year) return null;
  const inflationPct = s.retirement_inflation_pct ?? RETIREMENT_DEFAULTS.inflationPct;
  return {
    monthlyExpenseKrw: toTodayPrice(
      s.retirement_monthly_expense_krw,
      s.retirement_expense_set_on,
      inflationPct,
      today,
    ),
    inflationPct,
    postReturnPct: s.retirement_post_return_pct ?? RETIREMENT_DEFAULTS.postReturnPct,
    endAge: s.retirement_end_age ?? RETIREMENT_DEFAULTS.endAge,
    pensionMonthlyKrw: toTodayPrice(
      s.retirement_pension_monthly_krw ?? 0,
      s.retirement_pension_set_on,
      inflationPct,
      today,
    ),
    pensionStartAge: s.retirement_pension_start_age ?? RETIREMENT_DEFAULTS.pensionStartAge,
    retireYear: s.retirement_target_year,
    birthYear: s.birth_year,
  };
}

/** 입력한 뒤 물가를 반영해 **화면에 보이는 금액**이 달라졌으면 그 설명, 아니면 null(만원 미만 차이는 같은 숫자로 보인다) */
function raisedNote(s: SettingsData, inputs: RetirementInputs): string | null {
  const parts = [
    {
      label: "생활비",
      entered: s.retirement_monthly_expense_krw,
      setOn: s.retirement_expense_set_on,
      now: inputs.monthlyExpenseKrw,
    },
    {
      label: "연금",
      entered: s.retirement_pension_monthly_krw,
      setOn: s.retirement_pension_set_on,
      now: inputs.pensionMonthlyKrw,
    },
  ].flatMap(({ label, entered, setOn, now }) =>
    entered && setOn && fmtKrw(now) !== fmtKrw(entered)
      ? [`${label} ${fmtKrw(entered)}(${fmtMonth(setOn)} 입력) → ${fmtKrw(now)}`]
      : [],
  );
  if (parts.length === 0) return null;
  return `입력한 뒤 오른 물가를 연 ${inputs.inflationPct}%로 반영했어요: ${parts.join(", ")}. 실제와 다르면 설정 편집에서 고쳐 주세요.`;
}

function missingMessage(s: SettingsData): string {
  if (!s.retirement_monthly_expense_krw)
    return "지금 물가 기준 월 생활비를 입력하면 은퇴할 때 필요한 금액을 계산해요.";
  return "은퇴 연도와 출생연도를 입력하면 필요한 금액을 계산할 수 있어요.";
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1.5 text-sm">
      <dt className="text-gray-500 dark:text-gray-400">{label}</dt>
      <dd className="text-right font-semibold text-gray-900 dark:text-gray-50">{children}</dd>
    </div>
  );
}

/** 현재 목표 금액·지금 적립 속도와 비교 */
function PlanComparison({
  plan,
  analysis,
  goalAmount,
  onApply,
}: {
  plan: RetirementPlan;
  analysis: DCAAnalysisData | undefined;
  goalAmount: number | null;
  onApply: (amount: number) => void;
}) {
  const assets = analysis?.goal_timeline.current_assets_krw;
  const deposit = analysis?.settings.monthly_deposit_amount;
  const returnPct = analysis?.settings.goal_annual_return_pct;
  const pace =
    assets != null && deposit != null && returnPct != null
      ? {
          ...computeRetirementGap(plan, assets, deposit, returnPct),
          assumption: `투자자산 ${fmtKrw(assets)}에서 매달 ${fmtKrw(deposit)} 적립, 연 ${returnPct}% 수익을 가정했어요.`,
        }
      : null;

  const applyAmount = Math.ceil(plan.requiredKrw / GOAL_ROUND_UNIT) * GOAL_ROUND_UNIT;
  const goalDiff = goalAmount ? goalAmount - applyAmount : null;
  const goalSimilar = goalDiff !== null && Math.abs(goalDiff) <= applyAmount * GOAL_SIMILAR_RATIO;

  return (
    <div className={SECTION}>
      <h3 className={SECTION_TITLE}>지금 계획과 비교</h3>
      <dl className="divide-y divide-gray-100 dark:divide-gray-700">
        <Row label="현재 목표 금액">
          {goalAmount ? fmtKrw(goalAmount) : "미설정"}
          {goalDiff !== null && (
            <span
              className={`block text-xs font-medium ${goalDiff < 0 && !goalSimilar ? WARN : GOOD}`}
            >
              {goalSimilar
                ? "필요 자금과 비슷해요"
                : `필요 자금보다 ${fmtKrw(Math.abs(goalDiff))} ${goalDiff < 0 ? "적어요" : "많아요"}`}
            </span>
          )}
        </Row>
        {pace && (
          <Row label="지금 속도로 모을 금액">
            {fmtKrw(pace.projectedKrw)}
            <span className={`block text-xs font-medium ${pace.shortfallKrw > 0 ? WARN : GOOD}`}>
              {pace.shortfallKrw > 0
                ? `${fmtKrw(pace.shortfallKrw)} 부족해요`
                : "필요 자금을 채울 수 있어요"}
            </span>
          </Row>
        )}
        {pace && pace.shortfallKrw > 0 && (
          <Row label="부족분을 메우려면">매달 {fmtKrw(pace.extraMonthlyKrw)} 더 적립</Row>
        )}
      </dl>
      <p className="text-xs text-gray-500 dark:text-gray-400 mt-1">
        {pace?.assumption ?? "적립 계획을 설정하면 지금 속도로 얼마나 모을 수 있는지도 보여드려요."}
      </p>
      {applyAmount > 0 && !goalSimilar && (
        <button
          type="button"
          onClick={() => onApply(applyAmount)}
          className={`mt-3 px-4 py-2 ${TOUCH_HEIGHT_MIN_MOBILE_ONLY} text-sm font-medium text-blue-600 dark:text-blue-400 border border-blue-200 dark:border-blue-800 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-950 transition-colors`}
        >
          필요 자금을 목표 금액으로 적용
        </button>
      )}
    </div>
  );
}

function ExpenseTable({ plan, hasPension }: { plan: RetirementPlan; hasPension: boolean }) {
  return (
    <div className={SECTION}>
      <h3 className={SECTION_TITLE}>물가에 따라 늘어나는 월 생활비</h3>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-xs text-gray-500 dark:text-gray-400">
            <th scope="col" className="pb-1 text-left font-medium">
              시점
            </th>
            <th scope="col" className="pb-1 text-right font-medium">
              월 생활비
            </th>
            {hasPension && (
              <th scope="col" className="pb-1 text-right font-medium">
                연금 빼고
              </th>
            )}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100 dark:divide-gray-700 text-gray-900 dark:text-gray-50">
          {plan.milestones.map((m) => (
            <tr key={m.age}>
              <th scope="row" className="py-1.5 text-left font-normal">
                {m.age}세{" "}
                <span className="text-xs text-gray-500 dark:text-gray-400">{m.year}년</span>
              </th>
              <td className="py-1.5 text-right font-semibold">{fmtKrw(m.expenseKrw)}</td>
              {hasPension && <td className="py-1.5 text-right">{fmtKrw(m.withdrawalKrw)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function InflationSensitivity({ inputs, today }: { inputs: RetirementInputs; today: string }) {
  const { min, max } = RETIREMENT_LIMITS.inflationPct;
  const rates = [-INFLATION_SPREAD, 0, INFLATION_SPREAD].map((d) => {
    const pct = Math.min(max, Math.max(min, inputs.inflationPct + d));
    return Math.round(pct * 100) / 100;
  });
  return (
    <div className={SECTION}>
      <h3 className={SECTION_TITLE}>물가가 달라지면 필요한 총자금</h3>
      <dl className="divide-y divide-gray-100 dark:divide-gray-700">
        {[...new Set(rates)].map((pct) => {
          const r = computeRetirementPlan({ ...inputs, inflationPct: pct }, today);
          if (!r.ok) return null;
          return (
            <Row
              key={pct}
              label={`물가 연 ${pct}%${pct === inputs.inflationPct ? " (현재 가정)" : ""}`}
            >
              {fmtKrw(r.plan.requiredKrw)}
            </Row>
          );
        })}
      </dl>
    </div>
  );
}

function PlanResult({
  inputs,
  today,
  note,
  analysis,
  goalAmount,
  onApply,
}: {
  inputs: RetirementInputs;
  today: string;
  note: string | null;
  analysis: DCAAnalysisData | undefined;
  goalAmount: number | null;
  onApply: (amount: number) => void;
}) {
  const [detailOpen, toggleDetail] = useCollapsible(false, "growlio:invest:retirementDetailOpen");
  const result = computeRetirementPlan(inputs, today);
  if (!result.ok) {
    return (
      <p className={`text-sm ${WARN}`}>
        {result.reason === "PAST_YEAR"
          ? `은퇴 연도(${inputs.retireYear}년)가 지났어요. 설정에서 다시 입력해 주세요.`
          : `계획 종료 나이(${inputs.endAge}세)가 은퇴 나이보다 많아야 해요. 설정에서 고쳐 주세요.`}
      </p>
    );
  }
  const { plan } = result;
  const hasPension = inputs.pensionMonthlyKrw > 0;

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <p className="text-xs text-gray-500 dark:text-gray-400 mb-1">
            {inputs.retireYear}년 은퇴({plan.retireAge}세) 때 월 생활비
          </p>
          <p className="text-xl font-bold text-gray-900 dark:text-gray-50">
            {fmtKrw(plan.expenseAtRetirementKrw)}
          </p>
          <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
            지금 물가로 {fmtKrw(inputs.monthlyExpenseKrw)} · 물가 연 {inputs.inflationPct}%
          </p>
        </div>
        <div>
          <p className="text-xs text-gray-500 dark:text-gray-400 mb-1">
            은퇴할 때 필요한 총자금 ({inputs.endAge}세까지)
          </p>
          <p className="text-xl font-bold text-indigo-600 dark:text-indigo-400">
            {fmtKrw(plan.requiredKrw)}
          </p>
          <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
            지금 돈 가치로 {fmtKrw(plan.requiredTodayKrw)}
          </p>
        </div>
      </div>
      {note && <p className="text-xs text-gray-500 dark:text-gray-400">{note}</p>}

      <PlanComparison plan={plan} analysis={analysis} goalAmount={goalAmount} onApply={onApply} />

      {/* 생활비 표·물가 민감도·가정은 참고용이라 접는다(plans/267 B4) */}
      <div className={SECTION}>
        <CollapsibleSection
          isOpen={detailOpen}
          onToggle={toggleDetail}
          label="자세히 보기"
          collapsedHint="나이별 월 생활비, 물가가 달라질 때 필요한 총자금, 계산 가정"
        >
          <div className="space-y-5">
            <ExpenseTable plan={plan} hasPension={hasPension} />
            <InflationSensitivity inputs={inputs} today={today} />
            <p className="text-xs text-gray-500 dark:text-gray-400">
              은퇴 후 남은 돈은 연 {inputs.postReturnPct}%로 굴린다고 가정했어요.
              {hasPension &&
                ` 연금은 ${inputs.pensionStartAge}세부터 월 ${fmtKrw(inputs.pensionMonthlyKrw)}(지금 물가)을 받고 물가만큼 오른다고 봤어요.`}{" "}
              세금·건강보험료와 갑작스러운 의료비는 넣지 않았고, 부동산은 투자자산에서 빠져 있어요.
            </p>
          </div>
        </CollapsibleSection>
      </div>
    </div>
  );
}

/** 계획 › 적립 계획 "은퇴 생활비 계획" 본문(접기 껍데기는 InvestPlanPage) */
export default function RetirementPlanCard({
  analysis,
}: {
  /** 적립 분석 — 현재 투자자산·월 적립액·목표 수익률로 은퇴 시점 예상 자산을 낸다 */
  analysis: DCAAnalysisData | undefined;
}) {
  const queryClient = useQueryClient();
  const { data: settings, isLoading, refetch } = useQuery(settingsQuery);
  const edit = useRetirementPlanSettings();
  const [applyAmount, setApplyAmount] = useState<number | null>(null);
  const [applying, setApplying] = useState(false);

  if (isLoading) return <SkeletonCard rows={4} height="h-5" />;
  // 설정을 못 받은 채 "미설정"으로 보이면 이미 저장한 값이 없는 줄 안다
  if (!settings)
    return (
      <EmptyState
        title="은퇴 설정을 불러오지 못했습니다."
        action={{ label: "다시 시도", onClick: () => void refetch() }}
        compact
      />
    );

  const today = localToday();
  const inputs = toInputs(settings, today);

  const applyGoal = async () => {
    if (applyAmount === null) return;
    setApplying(true);
    try {
      await updateGoalSettings({ goal_amount: applyAmount });
      toast("목표 금액을 바꿨습니다", "success");
      setApplyAmount(null);
      await invalidateDcaData(queryClient, { goalRecommendation: true });
    } catch (e) {
      toast(extractErrorMessage(e, "목표 금액을 바꾸지 못했습니다"), "error");
    } finally {
      setApplying(false);
    }
  };

  return (
    <div>
      {inputs ? (
        <>
          <div className="flex justify-end mb-2">
            <button
              type="button"
              onClick={() => void edit.openEdit()}
              className={`shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 ${TOUCH_HEIGHT_MIN_MOBILE_ONLY} text-sm font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-700 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors`}
            >
              <Settings2 size={15} />
              설정 편집
            </button>
          </div>
          <PlanResult
            inputs={inputs}
            today={today}
            note={raisedNote(settings, inputs)}
            analysis={analysis}
            goalAmount={settings.goal_amount}
            onApply={setApplyAmount}
          />
        </>
      ) : (
        <EmptyState
          title={missingMessage(settings)}
          action={{ label: "입력하기", onClick: () => void edit.openEdit() }}
          compact
        />
      )}

      {edit.editing && (
        <RetirementPlanSettingsModal
          form={edit.form}
          setForm={edit.setForm}
          saving={edit.saving}
          onSave={() => void edit.saveSettings()}
          onClose={edit.handleCloseModal}
        />
      )}
      {edit.showCloseConfirm && (
        <ConfirmModal
          message="저장하지 않은 변경사항이 있습니다. 닫으시겠습니까?"
          confirmLabel="닫기"
          cancelLabel="계속 편집"
          danger={false}
          onConfirm={() => {
            edit.setShowCloseConfirm(false);
            edit.setEditing(false);
          }}
          onCancel={() => edit.setShowCloseConfirm(false)}
        />
      )}
      {applyAmount !== null && (
        <ConfirmModal
          message={`목표 금액을 ${settings.goal_amount ? `${fmtKrw(settings.goal_amount)}에서 ` : ""}${fmtKrw(applyAmount)}으로 바꿀까요? 홈의 목표 진행률과 달성 예상 시점, 추천 비중이 새 금액으로 다시 계산돼요.`}
          confirmLabel={applying ? "적용 중..." : "적용"}
          danger={false}
          confirmDisabled={applying}
          onConfirm={() => void applyGoal()}
          onCancel={() => setApplyAmount(null)}
        />
      )}
    </div>
  );
}
