import { describe, it, expect } from "vitest";
import { staleRecommendationRefetch } from "@/api/queryOptions";
import { REFETCH_INTERVAL } from "@/constants/queryConfig";

// 서버가 지난 추천을 주고 뒤에서 다시 계산하는 동안만 짧게 다시 받는다 (plans/212 B4)
describe("staleRecommendationRefetch", () => {
  it("지난 결과면 짧은 간격으로 다시 받는다", () => {
    expect(staleRecommendationRefetch({ state: { data: { is_stale: true } } })).toBe(
      REFETCH_INTERVAL.STALE_RECOMMENDATION,
    );
  });

  it("새 결과·구버전 서버 응답·데이터 없음이면 끈다", () => {
    expect(staleRecommendationRefetch({ state: { data: { is_stale: false } } })).toBe(false);
    expect(staleRecommendationRefetch({ state: { data: {} } })).toBe(false);
    expect(staleRecommendationRefetch({ state: { data: undefined } })).toBe(false);
  });
});
