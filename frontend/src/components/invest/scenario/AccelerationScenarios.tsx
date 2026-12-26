import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import type { GoalAccelerationScenario } from "@/api/invest";
import { goalRecommendationOverallQuery } from "@/api/queryOptions";
import { TOUCH_HEIGHT_MIN } from "@/constants/uiSizes";
import { fmtKrw, fmtMonth, fmtPct } from "@/utils/format";
import { rebalancingUrl } from "@/utils/rebalancingUrl";

/**
 * 목표 시나리오 카드 위쪽 "N년 앞당기려면"(plans/267 A2 — 예전 목표 달성 전망의 "더 빨리 달성하려면?").
 * 전체 추천은 무거운 계산이라 접힌 카드를 펼쳐 이 컴포넌트가 그려질 때만 조회한다(CollapsibleCard는 닫히면 자식을 그리지 않는다)
 */
export default function AccelerationScenarios({
  scenarios,
}: {
  scenarios: readonly GoalAccelerationScenario[];
}) {
  const {
    data: recommendation,
    isLoading: recommendationLoading,
    isError: recommendationError,
  } = useQuery(goalRecommendationOverallQuery);
  const recommendationExpectedReturnPct =
    recommendation?.is_configured && recommendation.expected_return_pct !== null
      ? recommendation.expected_return_pct
      : null;

  if (scenarios.length === 0 && !recommendationLoading && recommendationExpectedReturnPct === null)
    return null;

  return (
    <section>
      <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-50 mb-2">
        목표를 앞당기려면
      </h3>
      {/* 추천은 콜드 계산이 수십 초 — 그동안 시나리오의 달성 가능 판정이 비어 보이므로 상태를 알린다 */}
      {recommendationLoading && (
        <p role="status" className="text-xs text-gray-500 dark:text-gray-400 mb-3">
          추천 비중의 기대수익률을 계산하고 있어요(처음엔 수십 초 걸릴 수 있어요)…
        </p>
      )}
      {recommendationError && !recommendation && (
        <p className="text-xs text-amber-600 dark:text-amber-400 mb-3">
          추천 기대수익률을 불러오지 못해 달성 가능 여부는 표시하지 않았어요.
        </p>
      )}
      {recommendation?.is_configured && (
        <p className="text-xs text-gray-600 dark:text-gray-300 mb-3">
          추천 비중의 기대수익률{" "}
          <span className="font-semibold text-indigo-600 dark:text-indigo-400">
            {fmtPct(recommendation.expected_return_pct)}
          </span>{" "}
          · 목표 달성 필요{" "}
          <span className="font-semibold text-gray-900 dark:text-gray-50">
            {fmtPct(recommendation.required_return_pct)}
          </span>
        </p>
      )}

      {scenarios.length > 0 && (
        <div className="space-y-2">
          {scenarios.map((s) => {
            // 추천 기대수익률 − 필요 수익률(%p) — 둘 중 하나라도 없으면 판정하지 않는다
            const returnMarginPct =
              s.required_return_pct !== null && recommendationExpectedReturnPct !== null
                ? recommendationExpectedReturnPct - s.required_return_pct
                : null;
            return (
              <div
                key={s.years_earlier}
                className="p-2.5 rounded-lg bg-gray-50 dark:bg-gray-800 space-y-2"
              >
                <div className="flex items-center justify-between">
                  <p className="text-xs font-medium text-gray-900 dark:text-gray-50">
                    {s.years_earlier}년 앞당기기
                  </p>
                  <p className="text-xs text-gray-500 dark:text-gray-400">
                    {fmtMonth(s.new_expected_goal_date)} 달성
                  </p>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <p className="text-xs text-gray-400 dark:text-gray-500">적립액을 늘리면</p>
                    <p className="text-sm font-semibold text-gray-900 dark:text-gray-50">
                      월 {fmtKrw(s.required_monthly_deposit)}
                    </p>
                    <p className="text-xs text-amber-600 dark:text-amber-400">
                      +{fmtKrw(s.extra_monthly_deposit)}/월 (연 {fmtKrw(s.required_annual_deposit)})
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-gray-400 dark:text-gray-500">또는 수익률을 높이면</p>
                    {s.required_return_pct !== null ? (
                      <>
                        <p className="text-sm font-semibold text-gray-900 dark:text-gray-50">
                          연 {s.required_return_pct}%
                        </p>
                        <p className="text-xs text-amber-600 dark:text-amber-400">
                          +{s.extra_return_pct}%p
                        </p>
                      </>
                    ) : (
                      <p className="text-xs text-gray-400 dark:text-gray-500">
                        이 방법으로는 달성이 어려워요
                      </p>
                    )}
                  </div>
                </div>
                {returnMarginPct !== null && (
                  <p
                    className={`text-xs font-medium ${returnMarginPct >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-gray-400 dark:text-gray-500"}`}
                  >
                    {returnMarginPct >= 0
                      ? "추천 포트폴리오로 달성 가능"
                      : `추천 포트폴리오로는 ${(-returnMarginPct).toFixed(1)}%p 부족`}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}

      <Link
        to={rebalancingUrl({ tab: "목표 조정", mode: "추천" })}
        className={`flex items-center gap-1.5 ${TOUCH_HEIGHT_MIN} text-xs font-medium text-violet-600 dark:text-violet-400 hover:underline mt-1`}
      >
        수익률을 높이는 포트폴리오 추천 보기 <ArrowRight size={12} />
      </Link>
    </section>
  );
}
