import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, screen } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { renderWithProviders } from "@/test/renderWithProviders";

// 리밸런싱 분석·실행 탭 셸 — 커버리지 0%였다(plans/196)

const portfoliosFn = vi.fn();
const accountsFn = vi.fn();
const alertsFn = vi.fn();

vi.mock("@/api/queryOptions", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/queryOptions")>();
  return {
    ...actual,
    portfoliosQuery: { queryKey: ["t-portfolios"], queryFn: () => portfoliosFn() },
    accountsQuery: { queryKey: ["t-accounts"], queryFn: () => accountsFn() },
    rebalancingAlertsQuery: { queryKey: ["t-alerts"], queryFn: () => alertsFn() },
  };
});

const panelProps = vi.fn();
vi.mock("@/components/portfolio-analysis/AnalysisPanel", () => ({
  AnalysisPanel: (props: Record<string, unknown>) => {
    panelProps(props);
    return (
      <button type="button" onClick={() => (props.onOpenAlertModal as (id: string) => void)("p1")}>
        분석 패널
      </button>
    );
  },
}));

import PortfolioExecutionTab from "@/components/portfolio-analysis/PortfolioExecutionTab";

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="search">{loc.search}</div>;
}

function renderTab(entry = "/rebalancing?rtab=포트폴리오", portfolioId = "p1") {
  return renderWithProviders(
    <MemoryRouter initialEntries={[entry]}>
      <PortfolioExecutionTab portfolioId={portfolioId} />
      <LocationProbe />
    </MemoryRouter>,
  );
}

describe("PortfolioExecutionTab", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    portfoliosFn.mockResolvedValue([{ id: "p1", name: "연금" }]);
    accountsFn.mockResolvedValue([
      { id: "a1", is_active: true },
      { id: "a2", is_active: false },
    ]);
    alertsFn.mockResolvedValue([]);
  });

  it("활성 계좌만 분석 패널에 넘긴다", async () => {
    renderTab();
    await screen.findByRole("button", { name: "분석 패널" });
    const last = panelProps.mock.lastCall![0];
    expect(last.portfolioId).toBe("p1");
    expect((last.activeAccounts as { id: string }[]).map((a) => a.id)).toEqual(["a1"]);
    expect(last.autoOpenExecution).toBe(false);
  });

  it("푸시 딥링크(openExecution=1)는 실행 모달 자동 열기로 받고 URL에서 지운다", async () => {
    renderTab("/rebalancing?openExecution=1&portfolioId=p1");
    await screen.findByRole("button", { name: "분석 패널" });
    expect(panelProps.mock.lastCall![0].autoOpenExecution).toBe(true);
    expect(screen.getByTestId("search").textContent).not.toContain("openExecution");
  });

  // 이미 이 탭을 보고 있을 때 푸시를 누른 경우(plans/223) — 예전엔 마운트 때 한 번만 읽어 놓쳤다
  function Shell() {
    const loc = useLocation();
    const navigate = useNavigate();
    const id = new URLSearchParams(loc.search).get("portfolioId") ?? "p1";
    return (
      <>
        <button onClick={() => void navigate("/r?portfolioId=p2&openExecution=1")}>푸시 p2</button>
        <button onClick={() => void navigate("/r?portfolioId=p1")}>p1 선택</button>
        {/* 페이지(resolveSelectedPortfolioId)처럼 목록에 없는 값은 첫 포트폴리오로 바꿔 넘긴다 */}
        <PortfolioExecutionTab portfolioId={id === "gone" ? "p1" : id} />
      </>
    );
  }
  const renderShell = (entry: string) => {
    portfoliosFn.mockResolvedValue([
      { id: "p1", name: "연금" },
      { id: "p2", name: "성장" },
    ]);
    return renderWithProviders(
      <MemoryRouter initialEntries={[entry]}>
        <Shell />
      </MemoryRouter>,
    );
  };
  const lastPanel = () => panelProps.mock.lastCall![0];

  it("보는 중에 온 푸시도 받고, 한 번 연 뒤에는 다른 포트폴리오를 골라도 다시 열지 않는다", async () => {
    renderShell("/r?portfolioId=p1");
    await screen.findByRole("button", { name: "분석 패널" });
    expect(lastPanel().autoOpenExecution).toBe(false);

    fireEvent.click(screen.getByText("푸시 p2"));
    expect(lastPanel()).toMatchObject({ portfolioId: "p2", autoOpenExecution: true });

    act(() => (lastPanel().onAutoOpened as () => void)());
    expect(lastPanel().autoOpenExecution).toBe(false);
    fireEvent.click(screen.getByText("p1 선택"));
    expect(lastPanel()).toMatchObject({ portfolioId: "p1", autoOpenExecution: false });

    // 같은 포트폴리오 푸시가 다시 와도 연다
    fireEvent.click(screen.getByText("푸시 p2"));
    expect(lastPanel().autoOpenExecution).toBe(true);
  });

  it("삭제된 포트폴리오의 푸시로 다른 포트폴리오의 실행 창을 열지 않는다", async () => {
    renderShell("/r?portfolioId=gone&openExecution=1");
    await screen.findByRole("button", { name: "분석 패널" });
    expect(lastPanel()).toMatchObject({ portfolioId: "p1", autoOpenExecution: false });
  });

  it("알림 설정은 URL 요청(portfolioId·openAlert)으로 보낸다", async () => {
    renderTab();
    fireEvent.click(await screen.findByRole("button", { name: "분석 패널" }));
    const search = screen.getByTestId("search").textContent ?? "";
    expect(search).toContain("portfolioId=p1");
    expect(search).toContain("openAlert=1");
  });

  it("목록에 없는 포트폴리오(방금 삭제 등)는 그리지 않는다", async () => {
    renderTab(undefined, "gone");
    await vi.waitFor(() => expect(portfoliosFn).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByRole("button", { name: "분석 패널" })).toBeNull();
  });

  it("포트폴리오 조회 실패면 다시 시도", async () => {
    portfoliosFn.mockRejectedValue(new Error("down"));
    renderTab();
    expect(await screen.findByText("포트폴리오를 불러오지 못했습니다.")).toBeDefined();
    portfoliosFn.mockResolvedValue([{ id: "p1", name: "연금" }]);
    fireEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByRole("button", { name: "분석 패널" })).toBeDefined();
  });
});
