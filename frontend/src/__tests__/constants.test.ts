import { describe, it, expect, vi } from "vitest";
import { QUERY_KEYS } from "@/constants/queryKeys";
import {
  DOMESTIC_MARKETS,
  OVERSEAS_MARKETS,
  OVERSEAS_MARKET_SET,
  POSITION_MARKETS,
  isDomesticMarket,
  isOverseasMarket,
  isUsMarket,
} from "@/constants/markets";
import { backtestDefaultEndDate, backtestDefaultStartDate } from "@/constants/defaults";
import { STALE_TIME, REFETCH_INTERVAL, PERSIST_CACHE_KEY } from "@/constants/queryConfig";
import { ASSET_MANAGEMENT_TABS, PORTFOLIO_TABS } from "@/constants/tabs";
import { relativeThresholdOptions } from "@/constants/rebalancingConfig";
import { NAV_ITEMS, NAV_ORDER } from "@/constants/nav";

// ────────────────────────────────────────────
// queryKeys
// ────────────────────────────────────────────
describe("QUERY_KEYS", () => {
  it("정적 키들이 배열 형태로 정의되어 있다", () => {
    expect(QUERY_KEYS.dashboard).toEqual(["dashboard"]);
    expect(QUERY_KEYS.portfolioOverviewBase).toEqual(["portfolio-overview"]);
    expect(QUERY_KEYS.portfolioOverviewLite).toEqual(["portfolio-overview", "lite"]);
    expect(QUERY_KEYS.portfolios).toEqual(["portfolios"]);
    expect(QUERY_KEYS.accounts).toEqual(["accounts"]);
    expect(QUERY_KEYS.transactionSummary).toEqual(["transactions", "summary"]);
    expect(QUERY_KEYS.dividendByTickerBase).toEqual(["dividend-by-ticker"]);
    expect(QUERY_KEYS.dividendSummaryBase).toEqual(["dividend-summary"]);
    expect(QUERY_KEYS.dividendPositionsBase).toEqual(["dividend-positions"]);
    expect(QUERY_KEYS.dcaAnalysis).toEqual(["dca-analysis"]);
    expect(QUERY_KEYS.settings).toEqual(["settings"]);
    expect(QUERY_KEYS.exchangeRate).toEqual(["exchange-rate"]);
    expect(QUERY_KEYS.exchangeRateAlerts).toEqual(["exchange-rate-alerts"]);
    expect(QUERY_KEYS.stockPriceAlerts).toEqual(["stock-price-alerts"]);
    expect(QUERY_KEYS.rebalancingAlerts).toEqual(["rebalancing-alerts"]);
    expect(QUERY_KEYS.rebalancingHistory).toEqual(["rebalancing-history"]);
    expect(QUERY_KEYS.alertHistoryPages).toEqual(["alert-history", "pages"]);
    expect(QUERY_KEYS.insights).toEqual(["insights"]);
    expect(QUERY_KEYS.monthlyOptimization).toEqual(["monthly-optimization"]);
    expect(QUERY_KEYS.marketSignal).toEqual(["market-signal"]);
    expect(QUERY_KEYS.overseasPositionsTaxBase).toEqual(["overseas-positions-tax"]);
  });

  it("동적 키 팩토리 함수들이 올바른 키를 반환한다", () => {
    expect(QUERY_KEYS.accountPositions("acc-1")).toEqual(["account-positions", "acc-1"]);
    expect(QUERY_KEYS.transactions("acc-2")).toEqual(["transactions", "acc-2"]);
    expect(QUERY_KEYS.allTransactions(2024)).toEqual(["transactions", "all", 2024]);
    expect(QUERY_KEYS.rebalancingAlert("port-1")).toEqual(["rebalancing-alert", "port-1"]);
    expect(QUERY_KEYS.taxSummary(2024)).toEqual(["tax-summary", 2024, "all"]);
    expect(QUERY_KEYS.taxSummary(2024, "acc-1")).toEqual(["tax-summary", 2024, "acc-1"]);
    expect(QUERY_KEYS.allocationHistory(12)).toEqual(["allocation-history", 12, "all"]);
    expect(QUERY_KEYS.allocationHistory(12, "acc-1")).toEqual(["allocation-history", 12, "acc-1"]);
    expect(QUERY_KEYS.portfolioOverview()).toEqual(["portfolio-overview", "all"]);
    expect(QUERY_KEYS.portfolioOverview("acc-1")).toEqual(["portfolio-overview", "acc-1"]);
    expect(QUERY_KEYS.dividendSummary("acc-1")).toEqual(["dividend-summary", "acc-1"]);
    expect(QUERY_KEYS.portfolioRisk).toEqual(["portfolio-risk"]);
    expect(QUERY_KEYS.rebalancingExecutionDetail("e-1")).toEqual(["rebalancing-history", "e-1"]);
    expect(QUERY_KEYS.rebalancingStrategy("p-3")).toEqual(["rebalancing-strategy", "p-3"]);
  });
});

// ────────────────────────────────────────────
// markets
// ────────────────────────────────────────────
describe("markets constants", () => {
  it("DOMESTIC_MARKETS는 국내 거래소 3개를 포함한다", () => {
    expect(DOMESTIC_MARKETS).toContain("KOSPI");
    expect(DOMESTIC_MARKETS).toContain("KOSDAQ");
    expect(DOMESTIC_MARKETS).toContain("KRX");
    expect(DOMESTIC_MARKETS).toHaveLength(3);
  });

  it("OVERSEAS_MARKETS는 미국 거래소들을 포함한다", () => {
    expect(OVERSEAS_MARKETS).toContain("NYSE");
    expect(OVERSEAS_MARKETS).toContain("NASDAQ");
    expect(OVERSEAS_MARKETS).toContain("AMEX");
  });

  it("POSITION_MARKETS에는 주요 거래소 5개가 포함된다", () => {
    expect(POSITION_MARKETS).toContain("KOSPI");
    expect(POSITION_MARKETS).toContain("KOSDAQ");
    expect(POSITION_MARKETS).toContain("NYSE");
    expect(POSITION_MARKETS).toContain("NASDAQ");
    expect(POSITION_MARKETS).toContain("AMEX");
    expect(POSITION_MARKETS).toHaveLength(5);
  });

  it("OVERSEAS_MARKET_SET은 Set 인스턴스이다", () => {
    expect(OVERSEAS_MARKET_SET).toBeInstanceOf(Set);
    expect(OVERSEAS_MARKET_SET.has("NYSE")).toBe(true);
    expect(OVERSEAS_MARKET_SET.has("KOSPI")).toBe(false);
  });

  it("isOverseasMarket — 해외 거래소를 올바르게 판별한다", () => {
    expect(isOverseasMarket("NYSE")).toBe(true);
    expect(isOverseasMarket("NASDAQ")).toBe(true);
    expect(isOverseasMarket("AMEX")).toBe(true);
    expect(isOverseasMarket("NYSE_US")).toBe(true);
    expect(isOverseasMarket("nasdaq_us")).toBe(true);
  });

  it("isOverseasMarket — 백엔드 해외 시장 집합(TSE·HKEX 등)과 맞춘다", () => {
    for (const market of ["TSE", "HKEX", "SSE", "SGX", "LSE"]) {
      expect(isOverseasMarket(market)).toBe(true);
    }
  });

  it("isOverseasMarket — 국내 거래소는 false를 반환한다", () => {
    expect(isOverseasMarket("KOSPI")).toBe(false);
    expect(isOverseasMarket("KOSDAQ")).toBe(false);
    expect(isOverseasMarket("KRX")).toBe(false);
  });

  it("isUsMarket — 미국 거래소만 참이고 다른 해외·국내는 거짓", () => {
    for (const m of ["NYSE", "NASDAQ", "AMEX", "nyse_us"]) expect(isUsMarket(m)).toBe(true);
    for (const m of ["TSE", "MEX", "TOKYO", "KOSPI"]) expect(isUsMarket(m)).toBe(false);
  });

  it("isDomesticMarket — 국내 거래소만 참", () => {
    for (const m of ["KOSPI", "kosdaq", "KRX"]) expect(isDomesticMarket(m)).toBe(true);
    for (const m of ["NYSE", "MEX", "TOKYO"]) expect(isDomesticMarket(m)).toBe(false);
  });
});

// ────────────────────────────────────────────
// defaults
// ────────────────────────────────────────────
describe("backtest defaults", () => {
  it("backtestDefaultEndDate는 YYYY-MM-DD 형식이다", () => {
    expect(backtestDefaultEndDate()).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("backtestDefaultStartDate는 현재 연도 기준 5년 전 1월 1일이다", () => {
    const expectedYear = new Date().getFullYear() - 5;
    expect(backtestDefaultStartDate()).toBe(`${expectedYear}-01-01`);
  });

  it("호출 시점 날짜를 쓴다 — 앱을 켜 둔 채 새해를 넘겨도 옛 날짜가 남지 않는다", () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date(2027, 0, 1, 9));
      expect(backtestDefaultEndDate()).toBe("2027-01-01");
      expect(backtestDefaultStartDate()).toBe("2022-01-01");
    } finally {
      vi.useRealTimers();
    }
  });
});

// ────────────────────────────────────────────
// queryConfig
// ────────────────────────────────────────────
describe("queryConfig constants", () => {
  it("PERSIST_CACHE_KEY가 정의되어 있다", () => {
    expect(PERSIST_CACHE_KEY).toBe("rq-persist-cache");
  });

  it("STALE_TIME 값들이 양수 밀리초이다", () => {
    expect(STALE_TIME.SHORT).toBeGreaterThan(0);
    expect(STALE_TIME.MEDIUM).toBeGreaterThan(STALE_TIME.SHORT);
    expect(STALE_TIME.LONG).toBeGreaterThan(STALE_TIME.MEDIUM);
    expect(STALE_TIME.EXCHANGE_RATE).toBeGreaterThan(0);
  });

  it("STALE_TIME 구체적 값이 의도한 단위와 일치한다", () => {
    expect(STALE_TIME.SHORT).toBe(30_000);
    expect(STALE_TIME.MEDIUM).toBe(60_000);
    expect(STALE_TIME.LONG).toBe(1000 * 60 * 60);
    expect(STALE_TIME.EXCHANGE_RATE).toBe(5 * 60 * 1000);
  });

  it("REFETCH_INTERVAL 값들이 양수 밀리초이다", () => {
    expect(REFETCH_INTERVAL.DASHBOARD).toBeGreaterThan(0);
    expect(REFETCH_INTERVAL.PORTFOLIO).toBeGreaterThan(0);
  });
});

// ────────────────────────────────────────────
// tabs
// ────────────────────────────────────────────
describe("tabs constants", () => {
  it("ASSET_MANAGEMENT_TABS는 4개 탭을 포함한다 (입출금·배당/기간별 매수는 내역으로 통합)", () => {
    expect(ASSET_MANAGEMENT_TABS).toHaveLength(4);
    expect(ASSET_MANAGEMENT_TABS).toContain("은행계좌");
    expect(ASSET_MANAGEMENT_TABS).toContain("증권계좌");
    expect(ASSET_MANAGEMENT_TABS).toContain("부동산");
    expect(ASSET_MANAGEMENT_TABS).toContain("내역");
    // 첫 항목이 계좌관리 기본 탭(계획 106 B1)
    expect(ASSET_MANAGEMENT_TABS[0]).toBe("증권계좌");
  });

  it("PORTFOLIO_TABS는 2개 탭을 포함한다 (세금은 계획 › 절세로 이동)", () => {
    expect(PORTFOLIO_TABS).toHaveLength(2);
    expect(PORTFOLIO_TABS).toContain("종목 현황");
    expect(PORTFOLIO_TABS).toContain("배당");
  });
});

// ────────────────────────────────────────────
// nav
// ────────────────────────────────────────────
describe("nav constants", () => {
  it("NAV_ITEMS는 5개 탭(홈/자산/리밸런싱/계획/설정)이다", () => {
    expect(NAV_ITEMS.map((i) => i.label)).toEqual(["홈", "자산", "리밸런싱", "계획", "설정"]);
  });

  it("NAV_ORDER는 NAV_ITEMS의 경로 순서에서 파생된다", () => {
    expect(NAV_ORDER).toEqual(NAV_ITEMS.map((i) => i.to));
    expect(NAV_ORDER).toEqual([
      "/dashboard",
      "/assets",
      "/rebalancing",
      "/invest-plan",
      "/settings",
    ]);
  });
});

describe("relativeThresholdOptions", () => {
  it("기본 선택지만 — 끔·목록 안의 값", () => {
    expect(relativeThresholdOptions(null).map((o) => o.value)).toEqual(["off", "20", "25", "50"]);
    expect(relativeThresholdOptions(25)).toHaveLength(4);
  });

  it("목록에 없는 저장값은 그 값을 선택지로 보탠다 — '끔'으로 보이지 않게", () => {
    expect(relativeThresholdOptions(30)[4]).toEqual({ value: "30", label: "30%" });
  });
});

describe("txTickerLabel", () => {
  it("이름이 있으면 '이름 (코드)', 없거나 같으면 저장값 그대로", async () => {
    const { txTickerLabel } = await import("@/constants/transaction");
    expect(txTickerLabel({ ticker: "005930", ticker_name: "삼성전자" })).toBe("삼성전자 (005930)");
    expect(txTickerLabel({ ticker: "삼성전자", ticker_name: null })).toBe("삼성전자");
    expect(txTickerLabel({ ticker: "SCHD", ticker_name: "SCHD" })).toBe("SCHD");
    expect(txTickerLabel({ ticker: null, ticker_name: "이름" })).toBe("");
  });
});
