import { useId, useState } from "react";
import { Loader2 } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  updateGoalRecommendationOptions,
  type AgeGroup,
  type GoalRiskTolerance,
} from "@/api/settings";
import { RISK_TOLERANCE_OPTIONS } from "@/constants/goalRiskTolerance";
import { invalidateGoalRecommendationData } from "@/utils/queryInvalidation";
import EmptyState from "@/components/common/EmptyState";
import SkeletonCard from "@/components/common/SkeletonCard";
import { toast } from "@/utils/toast";
import { extractErrorMessage } from "@/utils/error";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { FORM_LABEL_XS } from "@/constants/inputStyles";
import { settingsQuery } from "@/api/queryOptions";

const CAGR_LOOKBACK_OPTIONS = [3, 5, 10];

const AGE_GROUP_OPTIONS: { value: AgeGroup; label: string }[] = [
  { value: "TWENTIES", label: "20대" },
  { value: "THIRTIES", label: "30대" },
  { value: "FORTIES", label: "40대" },
  { value: "FIFTIES", label: "50대" },
  { value: "SIXTIES_PLUS", label: "60대 이상" },
];

interface Props {
  onClose: () => void;
}

/** 목표 역산 추천 엔진 튜닝 설정(투자성향/종목당 최대비중/CAGR 산출기간) — 후보 ETF 관리와는
 * 별도 모달로 분리해 각 모달의 책임을 단순하게 유지한다. */
export default function GoalRecommendationOptionsModal({ onClose }: Props) {
  const queryClient = useQueryClient();
  const uid = useId();

  const { data: settingsData, isLoading, refetch } = useQuery(settingsQuery);

  const [riskTolerance, setRiskTolerance] = useState<GoalRiskTolerance | null>(null);
  const [maxWeightPctInput, setMaxWeightPctInput] = useState<string | null>(null);
  const [cagrLookbackYears, setCagrLookbackYears] = useState<number | null>(null);
  const [shortTermEquityFloorPctInput, setShortTermEquityFloorPctInput] = useState<string | null>(
    null,
  );
  const [ageGroupInput, setAgeGroupInput] = useState<AgeGroup | "" | null>(null);
  const [bondCeilingPctInput, setBondCeilingPctInput] = useState<string | null>(null);
  const [cashCeilingPctInput, setCashCeilingPctInput] = useState<string | null>(null);

  const savedRiskTolerance = settingsData?.goal_risk_tolerance ?? "CONSERVATIVE";
  const savedMaxWeightPct = settingsData?.goal_max_weight_pct ?? 40.0;
  const savedCagrLookbackYears = settingsData?.goal_cagr_lookback_years ?? 10;
  const savedShortTermEquityFloorPct = settingsData?.goal_short_term_equity_floor_pct ?? 80.0;
  const savedAgeGroup = settingsData?.age_group ?? null;
  const birthYear = settingsData?.birth_year ?? null;
  const savedBondCeilingPct = settingsData?.goal_bond_ceiling_pct ?? null;
  const savedCashCeilingPct = settingsData?.goal_cash_ceiling_pct ?? null;

  const currentRiskTolerance = riskTolerance ?? savedRiskTolerance;
  const currentCagrLookbackYears = cagrLookbackYears ?? savedCagrLookbackYears;

  const currentMaxWeightPctStr = maxWeightPctInput ?? String(savedMaxWeightPct);
  const currentMaxWeightPct =
    maxWeightPctInput === null ? savedMaxWeightPct : Number(maxWeightPctInput);
  const currentShortTermEquityFloorPctStr =
    shortTermEquityFloorPctInput ?? String(savedShortTermEquityFloorPct);
  const currentShortTermEquityFloorPct =
    shortTermEquityFloorPctInput === null
      ? savedShortTermEquityFloorPct
      : shortTermEquityFloorPctInput.trim() === ""
        ? NaN // Number("")는 0이라 비운 칸이 0% 하한으로 저장됐다 — 무효 입력으로 둔다
        : Number(shortTermEquityFloorPctInput);
  const currentAgeGroup: AgeGroup | null =
    ageGroupInput === null ? savedAgeGroup : ageGroupInput === "" ? null : ageGroupInput;

  const currentBondCeilingPctStr =
    bondCeilingPctInput ?? (savedBondCeilingPct === null ? "" : String(savedBondCeilingPct));
  const currentBondCeilingPct: number | null =
    bondCeilingPctInput === null
      ? savedBondCeilingPct
      : bondCeilingPctInput === ""
        ? null
        : Number(bondCeilingPctInput);
  const currentCashCeilingPctStr =
    cashCeilingPctInput ?? (savedCashCeilingPct === null ? "" : String(savedCashCeilingPct));
  const currentCashCeilingPct: number | null =
    cashCeilingPctInput === null
      ? savedCashCeilingPct
      : cashCeilingPctInput === ""
        ? null
        : Number(cashCeilingPctInput);

  const maxWeightValid =
    Number.isFinite(currentMaxWeightPct) && currentMaxWeightPct >= 10 && currentMaxWeightPct <= 100;
  const shortTermFloorValid =
    Number.isFinite(currentShortTermEquityFloorPct) &&
    currentShortTermEquityFloorPct >= 0 &&
    currentShortTermEquityFloorPct <= 100;
  const bondCeilingValid =
    currentBondCeilingPct === null ||
    (Number.isFinite(currentBondCeilingPct) &&
      currentBondCeilingPct >= 0 &&
      currentBondCeilingPct <= 100);
  const cashCeilingValid =
    currentCashCeilingPct === null ||
    (Number.isFinite(currentCashCeilingPct) &&
      currentCashCeilingPct >= 0 &&
      currentCashCeilingPct <= 100);

  const isDirty =
    currentRiskTolerance !== savedRiskTolerance ||
    currentMaxWeightPct !== savedMaxWeightPct ||
    currentCagrLookbackYears !== savedCagrLookbackYears ||
    currentShortTermEquityFloorPct !== savedShortTermEquityFloorPct ||
    currentAgeGroup !== savedAgeGroup ||
    currentBondCeilingPct !== savedBondCeilingPct ||
    currentCashCeilingPct !== savedCashCeilingPct;

  const saveMutation = useMutation({
    mutationFn: updateGoalRecommendationOptions,
    onSuccess: async () => {
      toast("추천 설정이 저장되었습니다", "success");
      await invalidateGoalRecommendationData(queryClient);
      onClose();
    },
    onError: (e) => toast(extractErrorMessage(e), "error"),
  });

  // 저장은 전체 교체라, 설정을 못 받은 채 기본값으로 채운 폼을 저장하면 기존 설정을 전부 덮어쓴다(plans/223)
  if (!settingsData) {
    return (
      <Modal onClose={onClose} title="추천 설정" size="sm">
        <ModalBody padding="p-4">
          {isLoading ? (
            <SkeletonCard rows={4} />
          ) : (
            <EmptyState
              compact
              title="추천 설정을 불러오지 못했습니다."
              action={{ label: "다시 시도", onClick: () => void refetch() }}
            />
          )}
        </ModalBody>
      </Modal>
    );
  }

  return (
    <Modal onClose={onClose} title="추천 설정" size="sm">
      <ModalBody padding="p-4" className="space-y-4">
        <p className="text-xs text-gray-500 dark:text-gray-400">
          목표 달성 추천 비중을 계산하는 방식을 조정합니다. 저장하지 않으면 기존 설정이 유지됩니다.
        </p>

        <div>
          <label htmlFor={`${uid}-risk`} className={FORM_LABEL_XS}>
            투자성향
          </label>
          <select
            id={`${uid}-risk`}
            value={currentRiskTolerance}
            onChange={(e) => setRiskTolerance(e.target.value as GoalRiskTolerance)}
            className="w-full border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-2.5 py-1.5 text-xs focus:outline-hidden focus:ring-2 focus:ring-purple-500"
          >
            {RISK_TOLERANCE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          <p className="text-xs text-gray-400 mt-1">
            목표 달성에 필요한 최소 수익률보다 더 높은 수익률을 목표로 삼을수록 변동성도 커집니다.
          </p>
        </div>

        <div>
          <label htmlFor={`${uid}-max-weight`} className={FORM_LABEL_XS}>
            종목당 최대 비중
          </label>
          <div className="flex items-center gap-2">
            <input
              id={`${uid}-max-weight`}
              type="number"
              inputMode="numeric"
              min={10}
              max={100}
              step={5}
              value={currentMaxWeightPctStr}
              onChange={(e) => setMaxWeightPctInput(e.target.value)}
              className="w-24 border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-2.5 py-1.5 text-xs focus:outline-hidden focus:ring-2 focus:ring-purple-500"
            />
            <span className="text-xs text-gray-500 dark:text-gray-400">% (10~100)</span>
          </div>
          <p className="text-xs text-gray-400 mt-1">
            특정 종목에 쏠리지 않는 조합이 추천된 경우라면 상한을 낮춰도 비중이 그대로일 수 있어요.
          </p>
        </div>

        <div>
          <label htmlFor={`${uid}-cagr`} className={FORM_LABEL_XS}>
            기대수익률(CAGR, 원화 기준) 산출 기간
          </label>
          <select
            id={`${uid}-cagr`}
            value={currentCagrLookbackYears}
            onChange={(e) => setCagrLookbackYears(Number(e.target.value))}
            className="w-full border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-2.5 py-1.5 text-xs focus:outline-hidden focus:ring-2 focus:ring-purple-500"
          >
            {CAGR_LOOKBACK_OPTIONS.map((years) => (
              <option key={years} value={years}>
                최근 {years}년
              </option>
            ))}
          </select>
          <p className="text-xs text-gray-400 mt-1">
            보수적 성향에서는 변동성이 가장 낮은 조합을 그대로 추천하므로 기간을 바꿔도 비중이
            그대로일 수 있어요.
          </p>
        </div>

        <div>
          <label htmlFor={`${uid}-short-floor`} className={FORM_LABEL_XS}>
            단기(최대 3년) 목표 최소 주식 비중
          </label>
          <div className="flex items-center gap-2">
            <input
              type="number"
              inputMode="numeric"
              min={0}
              max={100}
              step={5}
              id={`${uid}-short-floor`}
              value={currentShortTermEquityFloorPctStr}
              onChange={(e) => setShortTermEquityFloorPctInput(e.target.value)}
              className="w-24 border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-2.5 py-1.5 text-xs focus:outline-hidden focus:ring-2 focus:ring-purple-500"
            />
            <span className="text-xs text-gray-500 dark:text-gray-400">% (0~100)</span>
          </div>
          <p className="text-xs text-gray-400 mt-1">
            나머지 비중은 채권/현금성 ETF 및 현금성 자산(CMA·파킹통장)으로 채워집니다. 0으로
            설정하면 이 하한 없이 계산됩니다.
          </p>
        </div>

        <div>
          <label htmlFor={`${uid}-bond-ceiling`} className={FORM_LABEL_XS}>
            채권 비중 상한 (전체 자산 기준 추천)
          </label>
          <div className="flex items-center gap-2">
            <input
              type="number"
              inputMode="numeric"
              min={0}
              max={100}
              step={5}
              placeholder="상한 없음"
              id={`${uid}-bond-ceiling`}
              value={currentBondCeilingPctStr}
              onChange={(e) => setBondCeilingPctInput(e.target.value)}
              className="w-24 border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-2.5 py-1.5 text-xs focus:outline-hidden focus:ring-2 focus:ring-purple-500"
            />
            <span className="text-xs text-gray-500 dark:text-gray-400">
              % (0~100, 비워두면 상한 없음)
            </span>
          </div>
        </div>

        <div>
          <label htmlFor={`${uid}-cash-ceiling`} className={FORM_LABEL_XS}>
            현금성 비중 상한 (전체 자산 기준 추천)
          </label>
          <div className="flex items-center gap-2">
            <input
              type="number"
              inputMode="numeric"
              min={0}
              max={100}
              step={5}
              placeholder="상한 없음"
              id={`${uid}-cash-ceiling`}
              value={currentCashCeilingPctStr}
              onChange={(e) => setCashCeilingPctInput(e.target.value)}
              className="w-24 border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-2.5 py-1.5 text-xs focus:outline-hidden focus:ring-2 focus:ring-purple-500"
            />
            <span className="text-xs text-gray-500 dark:text-gray-400">
              % (0~100, 비워두면 상한 없음)
            </span>
          </div>
          <p className="text-xs text-gray-400 mt-1">
            "전체" 탭 추천에만 적용됩니다. 두 상한을 함께 설정하면 나머지(주식) 비중 하한이 자동으로
            계산됩니다 — 예: 채권 30% + 현금성 20%면 주식은 최소 50%.
          </p>
        </div>

        <div>
          {birthYear != null ? (
            <p className={FORM_LABEL_XS}>연령대 (연령대별 추천)</p>
          ) : (
            <label htmlFor={`${uid}-age`} className={FORM_LABEL_XS}>
              연령대 (연령대별 추천)
            </label>
          )}
          {/* 출생연도가 있으면 서버가 연령대를 파생 저장하므로(PUT /settings/goal) 여기서 따로 고르면
              다음 목표 저장 때 덮어써진다 — 입력을 한 곳(적립 계획 목표 설정)으로 모은다(U12). */}
          {birthYear != null ? (
            <p className="text-xs text-gray-700 dark:text-gray-300 bg-gray-50 dark:bg-gray-800 rounded-lg px-2.5 py-2">
              {birthYear}년생 ·{" "}
              {AGE_GROUP_OPTIONS.find((o) => o.value === savedAgeGroup)?.label ?? "연령대 계산 중"}
              <span className="block text-gray-400 mt-0.5">
                출생연도는 계획 탭 › 적립 계획의 목표 설정에서 바꿀 수 있어요.
              </span>
            </p>
          ) : (
            <select
              id={`${uid}-age`}
              value={currentAgeGroup ?? ""}
              onChange={(e) => setAgeGroupInput((e.target.value || "") as AgeGroup | "")}
              className="w-full border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-2.5 py-1.5 text-xs focus:outline-hidden focus:ring-2 focus:ring-purple-500"
            >
              <option value="">선택 안 함</option>
              {AGE_GROUP_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          )}
          <p className="text-xs text-gray-400 mt-1">
            "연령대" 탭에서 해당 연령대에 맞는 투자성향과 주식비중으로 추천을 받을 수 있습니다.
          </p>
        </div>
      </ModalBody>
      <ModalFooter>
        <button
          type="button"
          onClick={onClose}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 sm:flex-none px-4 py-2 text-sm border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors`}
        >
          닫기
        </button>
        {isDirty && (
          <button
            type="button"
            disabled={
              saveMutation.isPending ||
              !maxWeightValid ||
              !shortTermFloorValid ||
              !bondCeilingValid ||
              !cashCeilingValid
            }
            onClick={() =>
              saveMutation.mutate({
                risk_tolerance: currentRiskTolerance,
                max_weight_pct: currentMaxWeightPct,
                cagr_lookback_years: currentCagrLookbackYears,
                short_term_equity_floor_pct: currentShortTermEquityFloorPct,
                age_group: currentAgeGroup,
                bond_ceiling_pct: currentBondCeilingPct,
                cash_ceiling_pct: currentCashCeilingPct,
              })
            }
            className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 sm:flex-none gap-1 px-4 py-2 text-sm font-medium text-white bg-purple-600 hover:bg-purple-700 disabled:opacity-50 rounded-lg transition-colors`}
          >
            {saveMutation.isPending && <Loader2 size={12} className="animate-spin" />}
            저장
          </button>
        )}
      </ModalFooter>
    </Modal>
  );
}
