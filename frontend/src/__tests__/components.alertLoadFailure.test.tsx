/**
 * 조회 실패가 "등록 없음·미설정·균등" 같은 빈 상태로 보이지 않는다 (plans/159 B3).
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { MemoryRouter } from "react-router-dom";
import { renderWithProviders } from "@/test/renderWithProviders";

vi.mock("@/api/alerts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/alerts")>()),
  fetchExchangeRateAlerts: vi.fn().mockRejectedValue(new Error("boom")),
  fetchAccountRebalancingAlerts: vi.fn().mockRejectedValue(new Error("boom")),
}));

vi.mock("@/api/dividends", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/dividends")>()),
  fetchMonthlyOptimization: vi.fn().mockRejectedValue(new Error("boom")),
}));

vi.mock("@/hooks/useExchangeRate", () => ({
  useExchangeRate: () => 1350,
}));

import { ExchangeRateAlertSection } from "@/components/settings/ExchangeRateAlertSection";
import PerAccountRebalancingAlertList from "@/components/portfolio-analysis/PerAccountRebalancingAlertList";
import MonthlyOptimizationCard from "@/components/invest/MonthlyOptimizationCard";
import type { AssetAccount } from "@/api/assets";

describe("조회 실패 표시", () => {
  it("환율 알림 목록 실패는 오류와 다시 시도를 보인다", async () => {
    renderWithProviders(
      <MemoryRouter>
        <ExchangeRateAlertSection />
      </MemoryRouter>,
    );
    expect(await screen.findByText("등록한 환율 알림을 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });

  it("계좌별 자동화 실패는 계좌를 '미설정'으로 보이지 않는다", async () => {
    const account = { id: "acc-1", name: "키움 계좌" } as AssetAccount;
    renderWithProviders(
      <MemoryRouter>
        <PerAccountRebalancingAlertList
          portfolioId="p1"
          portfolioName="포트폴리오"
          linkedAccounts={[account]}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    expect(
      await screen.findByText("계좌별 자동화 설정을 불러오지 못했습니다."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/미설정/)).toBeNull();
  });

  it("이미 받은 계좌별 목록은 백그라운드 재조회 실패로 지우지 않는다 (plans/160 C3)", async () => {
    const account = { id: "acc-1", name: "키움 계좌" } as AssetAccount;
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // 오래된 캐시 → 마운트 시 재조회가 나가고 실패한다
    qc.setQueryData(QUERY_KEYS.rebalancingAlertsByAccount("p1"), [], { updatedAt: 0 });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <PerAccountRebalancingAlertList
            portfolioId="p1"
            portfolioName="포트폴리오"
            linkedAccounts={[account]}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() =>
      expect(qc.getQueryState(QUERY_KEYS.rebalancingAlertsByAccount("p1"))?.status).toBe("error"),
    );
    expect(screen.getByText("키움 계좌")).toBeInTheDocument();
    expect(screen.queryByText("계좌별 자동화 설정을 불러오지 못했습니다.")).toBeNull();
  });

  it("배당 균등화 제안 실패는 '균등하게 분배'로 보이지 않는다", async () => {
    renderWithProviders(<MonthlyOptimizationCard />);
    expect(await screen.findByText("배당 균등화 제안을 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.queryByText(/균등하게 분배되어/)).toBeNull();
  });
});
