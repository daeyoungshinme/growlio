import { useQueryClient } from "@tanstack/react-query";
import { updateGoalSettings, type GoalSettingsPayload, type SettingsData } from "@/api/settings";
import { settingsQuery } from "@/api/queryOptions";
import { RETIREMENT_DEFAULTS } from "@/constants/retirementPlan";
import { numberFieldPayload, useEditableSettingsForm } from "@/hooks/useEditableSettingsForm";
import { extractErrorMessage } from "@/utils/error";
import { invalidateDcaData, invalidateSettingsData } from "@/utils/queryInvalidation";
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

const text = (v: number | null | undefined) => (v == null ? "" : String(v));

function toForm(s: SettingsData): RetirementPlanForm {
  return {
    retirement_monthly_expense_krw: text(s.retirement_monthly_expense_krw),
    retirement_target_year: text(s.retirement_target_year),
    birth_year: text(s.birth_year),
    retirement_inflation_pct: text(s.retirement_inflation_pct ?? RETIREMENT_DEFAULTS.inflationPct),
    retirement_post_return_pct: text(
      s.retirement_post_return_pct ?? RETIREMENT_DEFAULTS.postReturnPct,
    ),
    retirement_end_age: text(s.retirement_end_age ?? RETIREMENT_DEFAULTS.endAge),
    retirement_pension_monthly_krw: text(s.retirement_pension_monthly_krw),
    retirement_pension_start_age: text(
      s.retirement_pension_start_age ?? RETIREMENT_DEFAULTS.pensionStartAge,
    ),
  };
}

/**
 * 은퇴 생활비 계획 편집·저장. **바뀐 칸만 보낸다** — 출생연도를 그대로 다시 보내면 서버가 직접 고른 연령대를 덮고,
 * 지난 은퇴 연도를 다시 보내면 422가 난다. 손대지 않은 기본값도 저장하지 않는다(NULL = 기본값).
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
