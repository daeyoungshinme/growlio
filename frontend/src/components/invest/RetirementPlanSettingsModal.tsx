import { useId, useState, type Dispatch, type FormEvent, type SetStateAction } from "react";
import FormInput from "@/components/common/FormInput";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import { RETIREMENT_DEFAULTS, RETIREMENT_LIMITS } from "@/constants/retirementPlan";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import type { RetirementPlanForm } from "@/hooks/useRetirementPlanSettings";
import { fmtKrwPreview, localToday } from "@/utils/format";

type FieldKey = keyof RetirementPlanForm;
type Errors = Partial<Record<FieldKey, string>>;

interface FieldSpec {
  key: FieldKey;
  label: string;
  placeholder: string;
  hint?: string;
  isAmount?: boolean;
  isDecimal?: boolean;
  required?: boolean;
}

const FIELDS: FieldSpec[] = [
  {
    key: "retirement_monthly_expense_krw",
    label: "은퇴 후 월 생활비 (원)",
    placeholder: "3000000",
    hint: "지금 물가 기준으로 입력하세요. 시간이 지나면 물가상승률만큼 자동으로 올려 계산해요",
    isAmount: true,
    required: true,
  },
  {
    key: "retirement_target_year",
    label: "은퇴 연도",
    placeholder: "2045",
    hint: "적립 계획의 은퇴 목표시점과 같은 값이에요. 바꾸면 추천 비중도 다시 계산돼요",
    required: true,
  },
  { key: "birth_year", label: "출생연도", placeholder: "1985", required: true },
  {
    key: "retirement_inflation_pct",
    label: "물가상승률 (연 %)",
    placeholder: String(RETIREMENT_DEFAULTS.inflationPct),
    hint: "한국은행 물가안정목표는 연 2%예요",
    isDecimal: true,
  },
  {
    key: "retirement_post_return_pct",
    label: "은퇴 후 수익률 (연 %)",
    placeholder: String(RETIREMENT_DEFAULTS.postReturnPct),
    hint: "은퇴한 뒤 남은 돈을 굴릴 때의 수익률. 보통 은퇴 전보다 낮게 잡아요",
    isDecimal: true,
  },
  {
    key: "retirement_end_age",
    label: "몇 세까지 쓸 돈인가요",
    placeholder: String(RETIREMENT_DEFAULTS.endAge),
  },
  {
    key: "retirement_pension_monthly_krw",
    label: "월 예상 연금 (원)",
    placeholder: "1000000",
    hint: "국민연금 등을 지금 물가 기준으로. growlio에 등록한 연금저축·IRP는 이미 투자자산에 들어 있으니 빼고 입력하세요",
    isAmount: true,
  },
  {
    key: "retirement_pension_start_age",
    label: "연금 받기 시작하는 나이",
    placeholder: String(RETIREMENT_DEFAULTS.pensionStartAge),
  },
];

function rangeError(
  value: number | null,
  { min, max }: { min: number; max: number },
  integer: boolean,
): string | undefined {
  if (value === null) return undefined;
  if (value >= min && value <= max && (!integer || Number.isInteger(value))) return undefined;
  return `${min}~${max} 사이${integer ? " 정수" : ""}로 입력하세요`;
}

function validate(form: RetirementPlanForm): Errors {
  const num = (key: FieldKey) => (form[key] === "" ? null : Number(form[key]));
  const thisYear = Number(localToday().slice(0, 4));
  const retireYear = num("retirement_target_year");
  const birthYear = num("birth_year");
  const endAge = num("retirement_end_age");

  const errors: Errors = {
    retirement_inflation_pct: rangeError(
      num("retirement_inflation_pct"),
      RETIREMENT_LIMITS.inflationPct,
      false,
    ),
    retirement_post_return_pct: rangeError(
      num("retirement_post_return_pct"),
      RETIREMENT_LIMITS.postReturnPct,
      false,
    ),
    retirement_end_age: rangeError(endAge, RETIREMENT_LIMITS.endAge, true),
    retirement_pension_start_age: rangeError(
      num("retirement_pension_start_age"),
      RETIREMENT_LIMITS.pensionStartAge,
      true,
    ),
  };
  if ((num("retirement_monthly_expense_krw") ?? 0) <= 0)
    errors.retirement_monthly_expense_krw = "월 생활비를 입력하세요";
  if ((num("retirement_pension_monthly_krw") ?? 0) < 0)
    errors.retirement_pension_monthly_krw = "0원 이상으로 입력하세요";
  if (retireYear === null || rangeError(retireYear, { min: thisYear, max: thisYear + 100 }, true))
    errors.retirement_target_year = `${thisYear}년 이후 연도를 입력하세요`;
  if (birthYear === null || rangeError(birthYear, { min: 1900, max: thisYear }, true))
    errors.birth_year = "출생연도 4자리를 입력하세요";

  if (
    retireYear !== null &&
    birthYear !== null &&
    !errors.retirement_target_year &&
    !errors.birth_year &&
    !errors.retirement_end_age &&
    (endAge ?? RETIREMENT_DEFAULTS.endAge) <= retireYear - birthYear
  )
    errors.retirement_end_age = `은퇴 나이(${retireYear - birthYear}세)보다 많아야 해요`;
  return errors;
}

/** 은퇴 생활비 계획 설정 — 손대지 않은 가정값은 저장하지 않고 기본값을 쓴다 */
export default function RetirementPlanSettingsModal({
  form,
  setForm,
  saving,
  onSave,
  onClose,
}: {
  form: RetirementPlanForm;
  setForm: Dispatch<SetStateAction<RetirementPlanForm>>;
  saving: boolean;
  onSave: () => void;
  onClose: () => void;
}) {
  const formId = useId();
  const [submitted, setSubmitted] = useState(false);
  const errors = submitted ? validate(form) : {};

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (!saving && !Object.values(validate(form)).some(Boolean)) onSave();
  };

  return (
    <Modal title="은퇴 생활비 계획 설정" onClose={onClose} size="md">
      <ModalBody padding="px-6 pb-6 pt-2">
        <form id={formId} onSubmit={handleSubmit} noValidate className="space-y-4">
          {FIELDS.map(({ key, label, placeholder, hint, isAmount, isDecimal, required }) => (
            <FormInput
              key={key}
              id={`${formId}-${key}`}
              label={label}
              type="number"
              step={isDecimal ? "any" : undefined}
              inputMode={isDecimal ? "decimal" : "numeric"}
              required={required}
              value={form[key]}
              onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}
              placeholder={placeholder}
              hint={hint}
              error={errors[key]}
              preview={isAmount && form[key] ? fmtKrwPreview(Number(form[key])) : undefined}
            />
          ))}
        </form>
      </ModalBody>
      <ModalFooter>
        <button
          type="button"
          onClick={onClose}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 px-4 py-2 text-sm border border-gray-200 dark:border-gray-700 text-gray-700 dark:text-gray-300 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors`}
        >
          취소
        </button>
        <button
          type="submit"
          form={formId}
          disabled={saving}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 px-4 py-2 text-sm font-medium bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors`}
        >
          {saving ? "저장 중..." : "저장"}
        </button>
      </ModalFooter>
    </Modal>
  );
}
