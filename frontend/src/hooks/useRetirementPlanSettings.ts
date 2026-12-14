import { useQueryClient } from "@tanstack/react-query";
import { updateGoalSettings, type GoalSettingsPayload, type SettingsData } from "@/api/settings";
import { settingsQuery } from "@/api/queryOptions";
import { RETIREMENT_DEFAULTS } from "@/constants/retirementPlan";
import { numberFieldPayload, useEditableSettingsForm } from "@/hooks/useEditableSettingsForm";
import { extractErrorMessage } from "@/utils/error";
import { invalidateDcaData, invalidateSettingsData } from "@/utils/queryInvalidation";
import { localToday } from "@/utils/format";
import { toTodayPrice } from "@/utils/retirementPlan";
import { toast } from "@/utils/toast";

export interface RetirementPlanForm {
  retirement_monthly_expense_krw: string;
  retirement_target_year: string;
  birth_year: string;
  retirement_inflation_pct: string;
  retirement_post_return_pct: string;
  retirement_end_age: string;
  retirement_pension_monthly_krw: string;
  retirement_pension_start_age: string;
}

const EMPTY_FORM: RetirementPlanForm = {
  retirement_monthly_expense_krw: "",
  retirement_target_year: "",
  birth_year: "",
  retirement_inflation_pct: "",
  retirement_post_return_pct: "",
  retirement_end_age: "",
  retirement_pension_monthly_krw: "",
  retirement_pension_start_age: "",
};

/** 입력일 뒤 오른 물가를 반영하는 금액 칸 */
const AMOUNT_KEYS = ["retirement_monthly_expense_krw", "retirement_pension_monthly_krw"] as const;

const text = (v: number | null | undefined) => (v == null ? "" : String(v));

/** 금액은 카드와 같은 지금 물가로 채운다 — 안 고치면 보내지 않으므로 저장된 값과 입력일은 그대로다 */
function toForm(s: SettingsData): RetirementPlanForm {
  const inflationPct = s.retirement_inflation_pct ?? RETIREMENT_DEFAULTS.inflationPct;
  const todayPrice = (amount: number | null | undefined, setOn: string | null | undefined) =>
    amount == null ? "" : text(toTodayPrice(amount, setOn, inflationPct, localToday()));
  return {
    retirement_monthly_expense_krw: todayPrice(
      s.retirement_monthly_expense_krw,
      s.retirement_expense_set_on,
    ),
    retirement_target_year: text(s.retirement_target_year),
    birth_year: text(s.birth_year),
    retirement_inflation_pct: text(inflationPct),
    retirement_post_return_pct: text(
      s.retirement_post_return_pct ?? RETIREMENT_DEFAULTS.postReturnPct,
    ),
    retirement_end_age: text(s.retirement_end_age ?? RETIREMENT_DEFAULTS.endAge),
    retirement_pension_monthly_krw: todayPrice(
      s.retirement_pension_monthly_krw,
      s.retirement_pension_set_on,
    ),
    retirement_pension_start_age: text(
      s.retirement_pension_start_age ?? RETIREMENT_DEFAULTS.pensionStartAge,
    ),
  };
}

/**
 * 은퇴 생활비 계획 편집·저장. **바뀐 칸만 보낸다** — 은퇴 연도·출생연도가 섞이면 서버가 추천 캐시를 지워 수십 초짜리
 * 재계산이 돌고, 손대지 않은 기본값이 저장된다(NULL = 기본값).
 */
export function useRetirementPlanSettings() {
  const queryClient = useQueryClient();
  const state = useEditableSettingsForm<RetirementPlanForm>(EMPTY_FORM);
  const { form, initialForm, setSaving, setEditing, startEditing } = state;

  const openEdit = async () => {
    try {
      startEditing(toForm(await queryClient.fetchQuery(settingsQuery)));
    } catch (e) {
      toast(extractErrorMessage(e), "error");
    }
  };

  const saveSettings = async () => {
    const payload: GoalSettingsPayload = {};
    for (const key of Object.keys(form) as (keyof RetirementPlanForm)[]) {
      const initial = initialForm?.[key];
      if (form[key] !== initial) payload[key] = numberFieldPayload(form[key], initial);
    }
    // 물가상승률만 바꾸면 이미 지난 기간까지 새 비율로 다시 계산돼, 방금 창에서 본 금액과 달라진다
    // → 보이는 금액을 함께 보내 기준일을 오늘로 옮긴다
    if ("retirement_inflation_pct" in payload)
      for (const key of AMOUNT_KEYS) if (form[key]) payload[key] = Number(form[key]);
    if (Object.keys(payload).length === 0) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      await updateGoalSettings(payload);
      toast("설정이 저장되었습니다", "success");
      setEditing(false);
      // 은퇴 연도·출생연도는 추천·홈 목표 카드도 쓴다. 나머지는 이 카드만 쓰므로 설정만 다시 받는다
      if ("retirement_target_year" in payload || "birth_year" in payload)
        await invalidateDcaData(queryClient, { goalRecommendation: true });
      else await invalidateSettingsData(queryClient);
    } catch (e) {
      toast(extractErrorMessage(e, "저장에 실패했습니다"), "error");
    } finally {
      setSaving(false);
    }
  };

  return { ...state, openEdit, saveSettings };
}
