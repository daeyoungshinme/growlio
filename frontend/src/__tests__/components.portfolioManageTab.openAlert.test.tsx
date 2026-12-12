import { describe, expect, it, vi } from "vitest";
import { act, screen } from "@testing-library/react";
import { MemoryRouter, useSearchParams } from "react-router-dom";
import React from "react";
import { renderWithProviders } from "@/test/renderWithProviders";

vi.mock("@/api/portfolios", () => ({
  fetchPortfolios: vi
    .fn()
    .mockResolvedValue([
      { id: "p1", name: "성장", items: [], account_ids: null, alert_scope: "AGGREGATE" },
    ]),
  createPortfolio: vi.fn(),
  deletePortfolio: vi.fn(),
  reorderPortfolios: vi.fn(),
  updatePortfolio: vi.fn(),
}));
vi.mock("@/api/rebalancing", () => ({ fetchDriftSummary: vi.fn().mockResolvedValue([]) }));
vi.mock("@/api/assets", () => ({
  fetchAccounts: vi.fn().mockResolvedValue([]),
  batchSetTargetPortfolio: vi.fn(),
}));
vi.mock("@/api/alerts", () => ({ fetchRebalancingAlerts: vi.fn().mockResolvedValue([]) }));
vi.mock("@/components/portfolio-analysis/PortfolioListSection", () => ({
  default: () => React.createElement("div", { "data-testid": "portfolio-list" }),
}));
vi.mock("@/components/rebalancing/RebalancingAlertModalRouter", () => ({
  default: ({
    portfolioId,
    initialPreset,
    onClose,
  }: {
    portfolioId: string;
    initialPreset?: string;
    onClose: () => void;
  }) =>
    React.createElement(
      "div",
      {
        "data-testid": "alert-modal",
        "data-portfolio-id": portfolioId,
        "data-initial-preset": initialPreset ?? "",
      },
      React.createElement("button", { onClick: onClose }, "close-modal"),
    ),
}));

import PortfolioManageTab from "@/components/portfolio-analysis/PortfolioManageTab";

function Harness() {
  const [params, setParams] = useSearchParams();
  // 분석/실행 패널(PortfolioExecutionTab)이 하는 것과 같은 요청 — portfolioId + openAlert=1
  const requestOpenAlert = () =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.set("portfolioId", "p1");
      next.set("openAlert", "1");
      return next;
    });
  return (
    <>
      <button onClick={requestOpenAlert}>request-open-alert</button>
      <PortfolioManageTab
        selectedPortfolioId={params.get("portfolioId") ?? undefined}
        onAnalyze={vi.fn()}
      />
    </>
  );
}

function requestOpenAlert() {
  act(() => screen.getByText("request-open-alert").click());
}

describe("PortfolioManageTab — 자동화 설정 모달 단일 호스트(openAlert 파라미터)", () => {
  it("마운트 시 openAlert=1이면 선택 포트폴리오의 모달을 연다", async () => {
    renderWithProviders(
      <MemoryRouter initialEntries={["/rebalancing?portfolioId=p1&openAlert=1"]}>
        <Harness />
      </MemoryRouter>,
    );
    expect(await screen.findByTestId("alert-modal")).toHaveAttribute("data-portfolio-id", "p1");
  });

  it("포트폴리오 목록이 오기 전(새로 연 앱)이라 선택값이 비어 있어도 URL의 포트폴리오로 연다", async () => {
    renderWithProviders(
      <MemoryRouter initialEntries={["/rebalancing?portfolioId=p1&openAlert=1"]}>
        <PortfolioManageTab selectedPortfolioId={undefined} onAnalyze={vi.fn()} />
      </MemoryRouter>,
    );
    expect(await screen.findByTestId("alert-modal")).toHaveAttribute("data-portfolio-id", "p1");
  });

  it("목록에 없는 포트폴리오(삭제됨)면 빈 설정 창을 띄우지 않는다", async () => {
    renderWithProviders(
      <MemoryRouter initialEntries={["/rebalancing?portfolioId=gone&openAlert=1"]}>
        <PortfolioManageTab selectedPortfolioId="p1" onAnalyze={vi.fn()} />
      </MemoryRouter>,
    );
    await screen.findByTestId("portfolio-list");
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(screen.queryByTestId("alert-modal")).not.toBeInTheDocument();
  });

  it("마운트 이후 들어온 요청(분석 패널)도 열고, 닫은 뒤 같은 포트폴리오로 재요청해도 다시 연다", async () => {
    renderWithProviders(
      <MemoryRouter initialEntries={["/rebalancing"]}>
        <Harness />
      </MemoryRouter>,
    );
    await screen.findByTestId("portfolio-list");
    expect(screen.queryByTestId("alert-modal")).not.toBeInTheDocument();

    requestOpenAlert();
    expect(await screen.findByTestId("alert-modal")).toHaveAttribute("data-portfolio-id", "p1");

    act(() => screen.getByText("close-modal").click());
    expect(screen.queryByTestId("alert-modal")).not.toBeInTheDocument();

    requestOpenAlert();
    expect(await screen.findByTestId("alert-modal")).toBeInTheDocument();
  });

  it("openAlert=dca면 정기 적립식 프리셋으로 열고, openAlert=1이면 프리셋 없이 연다 (계획탭 자동매수 설정, M6)", async () => {
    renderWithProviders(
      <MemoryRouter initialEntries={["/rebalancing?portfolioId=p1&openAlert=dca"]}>
        <Harness />
      </MemoryRouter>,
    );
    expect(await screen.findByTestId("alert-modal")).toHaveAttribute("data-initial-preset", "dca");

    act(() => screen.getByText("close-modal").click());
    requestOpenAlert();
    expect(await screen.findByTestId("alert-modal")).toHaveAttribute("data-initial-preset", "");
  });
});
