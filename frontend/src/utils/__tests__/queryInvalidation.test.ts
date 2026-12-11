import { describe, it, expect, vi } from "vitest";
import { QueryClient } from "@tanstack/react-query";
import { QUERY_KEYS } from "@/constants/queryKeys";
import {
  invalidateSyncData,
  invalidateAccountData,
  invalidateTransactionData,
  invalidatePortfolioData,
  invalidateDcaData,
  invalidateAlertData,
  invalidateStockPriceAlertData,
  invalidateRebalancingAlertData,
  invalidateRebalancingHistoryData,
  invalidateGoalRecommendationData,
  invalidateChallengeData,
  invalidateSettingsData,
  invalidateTradeData,
  invalidateDartKeyData,
  invalidateRebalancingPlanData,
  invalidateTacticalData,
  invalidateFxExtraNeedData,
  invalidateAccountListData,
  refetchActiveData,
} from "../queryInvalidation";

function makeQueryClient() {
  return {
    invalidateQueries: vi.fn().mockResolvedValue(undefined),
  };
}

describe("invalidateSyncData", () => {
  it("accounts, portfolio-overview, dashboard, dividend, insights, drift-summary 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateSyncData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("accounts");
    expect(keys).toContain("portfolio-overview");
    expect(keys).toContain("dashboard");
    expect(keys).toContain("dividend-by-ticker");
    expect(keys).toContain("insights");
    expect(keys).toContain("drift-summary");
    // 효율성 분석 카드 — 보유가 바뀌면 매매안도 바뀐다 (plans/156 B1)
    expect(keys).toContain("rebalancing-strategy");
  });
});

describe("invalidateAccountData", () => {
  it("accounts, portfolio-overview, dashboard 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateAccountData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("accounts");
    expect(keys).toContain("portfolio-overview");
    expect(keys).toContain("dashboard");
    // 연금·IRP 계좌 추가/삭제·tax_type 변경은 연금 납입 현황을 바꾼다
    expect(keys).toContain("pension-contribution");
  });

  it("포지션 수정·계좌 삭제가 보유 기반 카드(drift·risk·insights)도 무효화 (plans/95 F1)", async () => {
    const qc = makeQueryClient();
    await invalidateAccountData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toEqual(expect.arrayContaining(["drift-summary", "portfolio-risk", "insights"]));
  });
});

describe("보유 기반 쿼리 공용 목록 (plans/113 B3)", () => {
  async function keysOf(fn: (qc: never) => Promise<unknown>) {
    const qc = makeQueryClient();
    await fn(qc as never);
    return qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0] as string);
  }

  it("sync와 계좌 CUD가 거래 입력 종목 목록·배당 약한 달 추천도 지운다", async () => {
    for (const fn of [invalidateSyncData, invalidateAccountData]) {
      const keys = await keysOf(fn);
      expect(keys).toEqual(expect.arrayContaining(["account-positions", "monthly-optimization"]));
    }
  });

  it("종목 등락률은 overview 프리픽스 밖이라 sync·계좌 CUD가 따로 지운다 (plans/213 C4)", async () => {
    expect(QUERY_KEYS.dailyChanges[0]).not.toBe(QUERY_KEYS.portfolioOverviewBase[0]);
    for (const fn of [invalidateSyncData, invalidateAccountData]) {
      expect(await keysOf(fn)).toContain(QUERY_KEYS.dailyChanges[0]);
    }
  });

  it("계좌 CUD는 sync가 지우는 키를 모두 지운다", async () => {
    const syncKeys = await keysOf(invalidateSyncData);
    const accountKeys = await keysOf(invalidateAccountData);
    expect(accountKeys).toEqual(expect.arrayContaining(syncKeys));
    expect(accountKeys).toEqual(expect.arrayContaining(["transactions", "pension-contribution"]));
  });
});

describe("invalidateTransactionData", () => {
  it("transactions, dashboard, challenges 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateTransactionData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("transactions");
    expect(keys).toContain("dashboard");
    expect(keys).toContain("challenges");
    // 백엔드 isa_service가 입금·배당 거래를 합산 — 절세 액션 플랜만 갱신되고 ISA 카드는 stale하던 버그
    expect(keys).toContain("isa-status");
    expect(keys).toContain("pension-contribution");
    // DIVIDEND 거래가 수령 배당 합계를 바꾼다 — 배당 탭·배당 계획이 1시간 stale하던 버그
    expect(keys).toContain("dividend-summary");
    expect(keys).toContain("dividend-plan");
  });
});

describe("invalidateChallengeData", () => {
  it("challenges, dashboard 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateChallengeData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("challenges");
    expect(keys).toContain("dashboard");
  });
});

describe("invalidateSettingsData", () => {
  it("settings 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateSettingsData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("settings");
  });
});

describe("invalidatePortfolioData", () => {
  it("portfolios, accounts 무효화", async () => {
    const qc = makeQueryClient();
    await invalidatePortfolioData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("portfolios");
    expect(keys).toContain("accounts");
    expect(keys).toContain("rebalancing-alerts");
    expect(keys).toContain("portfolio-expected-metrics");
  });
});

describe("invalidatePortfolioData — 삭제 (plans/128 C5)", () => {
  it("삭제면 환율 알림 목록·대기 플랜도 다시 받는다", async () => {
    const qc = makeQueryClient();
    await invalidatePortfolioData(qc as any, { deleted: true });
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain(QUERY_KEYS.exchangeRateAlerts[0]);
    expect(keys).toContain(QUERY_KEYS.rebalancingPlans[0]);
  });

  it("삭제가 아니면 환율 알림 목록은 건드리지 않는다", async () => {
    const qc = makeQueryClient();
    await invalidatePortfolioData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).not.toContain(QUERY_KEYS.exchangeRateAlerts[0]);
  });
});

describe("invalidateDcaData", () => {
  it("dca-analysis, settings, dashboard 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateDcaData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("dca-analysis");
    expect(keys).toContain("settings");
    expect(keys).toContain("dashboard");
    expect(keys).not.toContain("goal-recommendation");
  });

  it("goalRecommendation 옵션이면 추천도 무효화하고 settings는 한 번만", async () => {
    const qc = makeQueryClient();
    await invalidateDcaData(qc as any, { goalRecommendation: true });
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("goal-recommendation");
    expect(keys.filter((k) => k === "settings")).toHaveLength(1);
  });
});

describe("invalidateTacticalData", () => {
  it("alertsReset 옵션일 때만 리밸런싱 알림 무효화", async () => {
    const plain = makeQueryClient();
    await invalidateTacticalData(plain as any);
    expect(plain.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0])).not.toContain(
      "rebalancing-alerts",
    );

    const linked = makeQueryClient();
    await invalidateTacticalData(linked as any, { alertsReset: true });
    const linkedKeys = linked.invalidateQueries.mock.calls.map((c) => c[0].queryKey);
    expect(linkedKeys.map((k) => k[0])).toContain("rebalancing-alerts");
    // 포트폴리오·계좌별 알림 캐시(["rebalancing-alert", pid, ...])를 prefix로 덮는다 (plans/99 B2)
    expect(linkedKeys).toContainEqual(["rebalancing-alert"]);
    expect(linkedKeys).toContainEqual(["fx-plan"]);
  });

  it("낙폭 추매 카드도 무효화 — 적립 자동매수 보류 안내가 전술 국면을 따른다", async () => {
    const qc = makeQueryClient();
    await invalidateTacticalData(qc as any);
    expect(qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey)).toContainEqual(
      QUERY_KEYS.dipBuy,
    );
  });
});

describe("invalidateAlertData", () => {
  it("exchange-rate-alerts와 지금 할 일(발동한 환전 계획 알림 행) 무효화 — plans/126 C1", async () => {
    const qc = makeQueryClient();
    await invalidateAlertData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey);
    expect(keys).toContainEqual(QUERY_KEYS.exchangeRateAlerts);
    expect(keys).toContainEqual(QUERY_KEYS.actionItems);
  });
});

describe("invalidateFxExtraNeedData", () => {
  it("항목·적립 환전 계획(보관 계좌 달러)·환율 알림·지금 할 일 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateFxExtraNeedData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey);
    for (const key of [
      QUERY_KEYS.fxExtraNeeds,
      QUERY_KEYS.fxPlanBase,
      QUERY_KEYS.exchangeRateAlerts,
      QUERY_KEYS.actionItems,
    ]) {
      expect(keys).toContainEqual(key);
    }
  });
});

describe("invalidateAccountData — 추가 환전 보관 계좌 (plans/126 C1)", () => {
  it("계좌 이름 변경·삭제가 추가 환전 항목의 보관 계좌 표시를 바꾸므로 함께 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateAccountData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey);
    expect(keys).toContainEqual(QUERY_KEYS.fxExtraNeeds);
  });
});

describe("invalidateAccountListData", () => {
  it("계좌 목록만 무효화 — 보유 기반 쿼리는 첫 동기화 뒤에", async () => {
    const qc = makeQueryClient();
    await invalidateAccountListData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey);
    expect(keys).toEqual([QUERY_KEYS.accounts]);
  });
});

describe("refetchActiveData", () => {
  it("화면에 붙은 쿼리만 다시 받는다 — 무효화하지 않는다", async () => {
    const qc = { refetchQueries: vi.fn().mockResolvedValue(undefined), invalidateQueries: vi.fn() };
    await refetchActiveData(qc as any);
    expect(qc.refetchQueries).toHaveBeenCalledWith({ type: "active" });
    expect(qc.invalidateQueries).not.toHaveBeenCalled();
  });
});

describe("invalidateStockPriceAlertData", () => {
  it("stock-price-alerts 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateStockPriceAlertData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("stock-price-alerts");
  });
});

describe("invalidateRebalancingAlertData", () => {
  it("rebalancing-alerts, rebalancing-alert(portfolioId) 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateRebalancingAlertData(qc as any, "portfolio-123");
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("rebalancing-alerts");
    expect(keys).toContain("rebalancing-alert");
    expect(keys).toContain("drift-summary");
    const alertCall = qc.invalidateQueries.mock.calls.find(
      (c) => c[0].queryKey[0] === "rebalancing-alert",
    );
    expect(alertCall![0].queryKey[1]).toBe("portfolio-123");
  });
});

describe("invalidateRebalancingHistoryData", () => {
  it("rebalancing-history 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateRebalancingHistoryData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("rebalancing-history");
  });
});

describe("invalidateGoalRecommendationData", () => {
  it("goal-recommendation(접두사 매칭), settings, 낙폭 추매(후보 ETF) 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateGoalRecommendationData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("goal-recommendation");
    expect(keys).toContain("settings");
    expect(keys).toContain("dip-buy");
  });
});

describe("invalidateTradeData", () => {
  it("trades + period-purchases + 해외 실현손익·세금·지금 할 일 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateTradeData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    // 해외 SELL 기록은 미지원 계좌의 양도세 실현손익이 된다 — 기록 직후 "지금 할 일" 절세 항목이 갱신돼야 함
    expect(keys).toEqual([
      "trades",
      "period-purchases",
      "overseas-realized",
      "tax-summary",
      "tax-action-plan",
      "action-items",
      // 백엔드도 매매 기록 CUD에서 인사이트 캐시를 지운다(plans/117 B4·118 C5)
      "insights",
    ]);
  });

  it("계좌 sync·CUD도 기간별 매수(스냅샷 추정)를 갱신", async () => {
    for (const fn of [invalidateSyncData, invalidateAccountData]) {
      const qc = makeQueryClient();
      await fn(qc as any);
      const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
      expect(keys).toContain("period-purchases");
    }
  });
});

describe("invalidateRebalancingPlanData", () => {
  it("취소·실패는 대기 플랜·이력만 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateRebalancingPlanData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("rebalancing-plans");
    expect(keys).toContain("rebalancing-history");
    expect(keys).not.toContain("drift-summary");
  });

  it("승인 즉시 체결(executed)이면 보유·드리프트·지금 할 일까지 무효화", async () => {
    const qc = makeQueryClient();
    await invalidateRebalancingPlanData(qc as any, { executed: true });
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey[0]);
    expect(keys).toContain("drift-summary");
    expect(keys).toContain("action-items");
    expect(keys).toContain("dashboard");
  });
});

describe("실제 QueryClient 프리픽스 매칭", () => {
  function seeded() {
    const qc = new QueryClient();
    qc.setQueryData(QUERY_KEYS.transactions("acc-1"), []);
    qc.setQueryData(QUERY_KEYS.allTransactions(2026), []);
    qc.setQueryData(QUERY_KEYS.portfolioRisk, {});
    return qc;
  }
  const invalidated = (qc: QueryClient, key: readonly unknown[]) =>
    qc.getQueryState(key)?.isInvalidated;

  it("거래 CUD 후 계좌별 거래내역 캐시도 무효화된다", async () => {
    const qc = seeded();
    await invalidateTransactionData(qc);
    expect(invalidated(qc, QUERY_KEYS.transactions("acc-1"))).toBe(true);
    expect(invalidated(qc, QUERY_KEYS.allTransactions(2026))).toBe(true);
  });

  it("계좌 CUD 후 계좌별 거래내역 캐시도 무효화된다", async () => {
    const qc = seeded();
    await invalidateAccountData(qc);
    expect(invalidated(qc, QUERY_KEYS.transactions("acc-1"))).toBe(true);
  });

  it("sync 후 포트폴리오별 리스크 캐시도 무효화된다", async () => {
    const qc = seeded();
    await invalidateSyncData(qc);
    expect(invalidated(qc, QUERY_KEYS.portfolioRisk)).toBe(true);
  });
});

describe("자산 합계 기준 카드 무효화 (plans/110 D4)", () => {
  const keysOf = (spy: { mock: { calls: unknown[][] } }) =>
    spy.mock.calls.map((call) => JSON.stringify((call[0] as { queryKey: unknown }).queryKey));

  it("sync는 적립 분석·챌린지·ISA·배당 계획도 지운다", async () => {
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries").mockResolvedValue();
    await invalidateSyncData(qc);
    const keys = keysOf(spy);
    for (const key of [
      QUERY_KEYS.dcaAnalysis,
      QUERY_KEYS.challenges,
      QUERY_KEYS.isaStatus,
      QUERY_KEYS.dividendPlan,
    ]) {
      expect(keys).toContain(JSON.stringify(key));
    }
  });

  it("계좌 수정도 같은 카드를 지운다", async () => {
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries").mockResolvedValue();
    await invalidateAccountData(qc);
    const keys = keysOf(spy);
    for (const key of [QUERY_KEYS.dcaAnalysis, QUERY_KEYS.challenges, QUERY_KEYS.dividendPlan]) {
      expect(keys).toContain(JSON.stringify(key));
    }
  });

  it("챌린지 변경은 설정도 지운다 — 백엔드가 리마인더를 켤 수 있다", async () => {
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries").mockResolvedValue();
    await invalidateChallengeData(qc);
    expect(keysOf(spy)).toContain(JSON.stringify(QUERY_KEYS.settings));
  });
});

describe("invalidateDartKeyData", () => {
  it("DART 키 저장·삭제는 설정과 배당 쿼리를 함께 지운다(plans/118 C2)", async () => {
    const qc = makeQueryClient();
    await invalidateDartKeyData(qc as any);
    const keys = qc.invalidateQueries.mock.calls.map((c) => c[0].queryKey);
    expect(keys).toEqual(
      expect.arrayContaining([
        QUERY_KEYS.settings,
        QUERY_KEYS.dividendSummaryBase,
        QUERY_KEYS.dividendByTickerBase,
        QUERY_KEYS.dividendPositionsBase,
        QUERY_KEYS.dividendPlan,
      ]),
    );
  });
});

describe("같은 틱 무효화 병합 (plans/125 D1)", () => {
  it("헬퍼 둘을 연달아 불러도 겹치는 키는 한 번만 무효화한다", async () => {
    const qc = makeQueryClient();
    await Promise.all([invalidatePortfolioData(qc as any), invalidateSyncData(qc as any)]);
    const keys = qc.invalidateQueries.mock.calls.map((c) => JSON.stringify(c[0].queryKey));
    expect(keys.filter((k) => k === JSON.stringify(QUERY_KEYS.actionItems))).toHaveLength(1);
    expect(keys.filter((k) => k === JSON.stringify(QUERY_KEYS.driftSummary))).toHaveLength(1);
    expect(keys.filter((k) => k === JSON.stringify(QUERY_KEYS.fxPlanBase))).toHaveLength(1);
  });

  it("다음 틱의 무효화는 따로 보낸다", async () => {
    const qc = makeQueryClient();
    await invalidateChallengeData(qc as any);
    await invalidateChallengeData(qc as any);
    const challengeCalls = qc.invalidateQueries.mock.calls.filter(
      (c) => JSON.stringify(c[0].queryKey) === JSON.stringify(QUERY_KEYS.challenges),
    );
    expect(challengeCalls).toHaveLength(2);
  });
});

describe("dedupeQueryKeys", () => {
  it("상위 프리픽스가 있으면 하위 키를 생략한다", async () => {
    const { dedupeQueryKeys } = await import("../queryInvalidation");
    expect(
      dedupeQueryKeys([
        ["portfolio-overview", "lite"],
        ["portfolio-overview"],
        ["accounts"],
        ["accounts"],
      ]),
    ).toEqual([["portfolio-overview"], ["accounts"]]);
  });
});
