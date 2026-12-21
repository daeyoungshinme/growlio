import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent, waitFor } from "@testing-library/react";
import PeriodPurchasesTab from "@/components/assets/PeriodPurchasesTab";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { AssetAccount } from "@/api/assets";
import type { PeriodPurchaseItem, PeriodPurchaseSummary, PeriodTrade } from "@/api/trades";
import { confirmEstimates, deleteTrade, fetchPeriodPurchases } from "@/api/trades";

vi.mock("../api/trades", () => ({
  confirmEstimates: vi.fn(),
  deleteTrade: vi.fn(),
  fetchPeriodPurchases: vi.fn(),
}));

vi.mock("../components/assets/TradeFormModal", () => ({
  default: ({
    prefill,
    trade: t,
    defaultSide,
  }: {
    prefill?: { ticker: string } | null;
    trade?: PeriodTrade;
    defaultSide: string;
  }) => (
    <div data-testid="trade-modal">
      {t ? `${t.side} ${t.trade_date}` : (prefill?.ticker ?? `new ${defaultSide}`)}
    </div>
  ),
}));

const account = {
  id: "acc-1",
  name: "키움 일반",
  asset_type: "STOCK_KIWOOM",
} as AssetAccount;
const bank = { id: "acc-2", name: "은행", asset_type: "BANK_ACCOUNT" } as AssetAccount;

function item(overrides: Partial<PeriodPurchaseItem> = {}): PeriodPurchaseItem {
  return {
    account_id: "acc-1",
    account_name: "키움 일반",
    ticker: "005930",
    market: "KOSPI",
    name: "삼성전자",
    source: "ESTIMATED",
    bought_qty: 10,
    bought_amount_krw: 700_000,
    avg_buy_price_krw: 70_000,
    held_qty: 10,
    held_cost_krw: 700_000,
    current_price_krw: 77_000,
    value_krw: 770_000,
    unrealized_pnl_krw: 70_000,
    realized_pnl_krw: 0,
    total_pnl_krw: 70_000,
    cost_basis_krw: 700_000,
    return_pct: 10,
    first_buy_date: "2026-10-02",
    partially_sold: false,
    price_estimated: false,
    ...overrides,
  };
}

function trade(overrides: Partial<PeriodTrade> = {}): PeriodTrade {
  return {
    trade_id: null,
    account_id: "acc-1",
    account_name: "키움 일반",
    side: "BUY",
    source: "ESTIMATED",
    trade_date: "2026-10-02",
    ticker: "005930",
    market: "KOSPI",
    name: "삼성전자",
    qty: 10,
    price_krw: 70_000,
    price_usd: null,
    amount_krw: 700_000,
    fee: null,
    notes: null,
    realized_pnl_krw: null,
    price_estimated: false,
    estimated_on: "2026-10-02",
    ...overrides,
  };
}
const sell = (overrides: Partial<PeriodTrade> = {}) =>
  trade({ side: "SELL", trade_date: "2026-10-05", estimated_on: "2026-10-05", ...overrides });

function summary(items: PeriodPurchaseItem[], trades = [trade()]): PeriodPurchaseSummary {
  return {
    start: "2026-10-01",
    end: "2026-10-08",
    items,
    summary: {
      bought_amount_krw: 700_000,
      held_cost_krw: 700_000,
      value_krw: 770_000,
      realized_pnl_krw: 0,
      total_pnl_krw: 70_000,
      return_pct: 10,
    },
    trades,
    sell_summary: { sold_amount_krw: 700_000, realized_pnl_krw: 50_000, unknown_pnl_count: 1 },
    tracking_started: [],
  };
}

describe("PeriodPurchasesTab", () => {
  beforeEach(() => {
    vi.mocked(fetchPeriodPurchases).mockReset();
    vi.mocked(confirmEstimates).mockReset().mockResolvedValue({ created: 1, skipped: 0 });
    vi.mocked(deleteTrade)
      .mockReset()
      .mockResolvedValue(undefined as never);
  });

  it("요약과 종목 행, 추정 배지·안내를 표시", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(summary([item()]));
    renderWithProviders(<PeriodPurchasesTab accounts={[account, bank]} />);
    expect(await screen.findByText("삼성전자")).toBeInTheDocument();
    // 배지 + 안내문 강조
    expect(screen.getAllByText("추정")).toHaveLength(2);
    expect(screen.getAllByText("+10.00%").length).toBeGreaterThan(0);
    expect(screen.getByText(/매일 저장되는 보유 수량/)).toBeInTheDocument();
    // 은행 계좌는 필터에 노출되지 않음
    expect(screen.queryByRole("option", { name: "은행" })).not.toBeInTheDocument();
  });

  it("수기 기록 항목은 '기록' 배지, 일부 매도 표시", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(
      summary(
        [item({ source: "MANUAL", partially_sold: true, held_qty: 4 })],
        [trade({ trade_id: "t1", source: "MANUAL" })],
      ),
    );
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} />);
    expect(await screen.findByText("기록")).toBeInTheDocument();
    expect(screen.getByText("일부 매도")).toBeInTheDocument();
    expect(screen.queryByText(/매일 저장되는 보유 수량/)).not.toBeInTheDocument();
  });

  it("빈 상태", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(summary([]));
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} />);
    expect(await screen.findByText(/매수한 종목이 없습니다/)).toBeInTheDocument();
  });

  it("조회 실패 시 다시 시도로 재조회한다", async () => {
    vi.mocked(fetchPeriodPurchases)
      .mockRejectedValueOnce(new Error("boom"))
      .mockResolvedValue(summary([]));
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} />);
    fireEvent.click(await screen.findByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText(/매수한 종목이 없습니다/)).toBeInTheDocument();
  });

  it("연간 전환 시 period=year로 조회", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(summary([]));
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} />);
    await screen.findByText(/매수한 종목이 없습니다/);
    fireEvent.click(screen.getByRole("button", { name: "연간" }));
    await waitFor(() =>
      expect(vi.mocked(fetchPeriodPurchases)).toHaveBeenLastCalledWith(
        expect.objectContaining({ period: "year", month: undefined }),
      ),
    );
  });

  it("다음 기간 버튼은 현재 기간에서 비활성, 이전 기간 이동 가능", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(summary([]));
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} />);
    await screen.findByText(/매수한 종목이 없습니다/);
    expect(screen.getByRole("button", { name: "다음 기간" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "이전 기간" }));
    expect(screen.getByRole("button", { name: "다음 기간" })).not.toBeDisabled();
  });

  it("기록 추가 → 종목이 채워진 기록 모달", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(summary([item()]));
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} />);
    fireEvent.click(await screen.findByRole("button", { name: "기록 추가" }));
    expect(await screen.findByTestId("trade-modal")).toHaveTextContent("005930");
  });

  it("종목을 펼쳐 추정 매수를 그대로 확정한다", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(summary([item()]));
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} />);
    fireEvent.click(await screen.findByRole("button", { name: "매수 1건" }));
    fireEvent.click(screen.getByRole("button", { name: "2026-10-02 삼성전자 매수 확정" }));
    await waitFor(() => expect(vi.mocked(confirmEstimates)).toHaveBeenCalled());
    // 값은 서버가 다시 계산하므로 어떤 추정인지만 보낸다
    expect(vi.mocked(confirmEstimates).mock.calls[0]![0]).toEqual([
      {
        account_id: "acc-1",
        ticker: "005930",
        market: "KOSPI",
        side: "BUY",
        estimated_on: "2026-10-02",
      },
    ]);
    await waitFor(() => expect(vi.mocked(fetchPeriodPurchases)).toHaveBeenCalledTimes(2));
  });

  it("매도 내역은 매도만, 손익 합계와 함께 보여준다", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(
      summary([item()], [sell({ realized_pnl_krw: 50_000 }), trade()]),
    );
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} side="SELL" />);
    expect(await screen.findByText(/매도 손익/)).toBeInTheDocument();
    expect(screen.getByText("1건")).toBeInTheDocument();
    expect(screen.getByText("손익을 모르는 1건 제외")).toBeInTheDocument();
    expect(screen.queryByText("2026-10-02")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "2026-10-05 삼성전자 매도 수정 후 확정" }));
    expect(await screen.findByTestId("trade-modal")).toHaveTextContent("SELL 2026-10-05");
  });

  it("매도가 없으면 빈 상태, 새 기록은 매도로 연다", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(summary([item()]));
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} side="SELL" />);
    expect(await screen.findByText(/매도한 종목이 없습니다/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "매매 기록 추가" }));
    expect(await screen.findByTestId("trade-modal")).toHaveTextContent("new SELL");
  });

  it("모두 확정은 확인을 거치고, 단가를 모르는 추정은 뺀다", async () => {
    vi.mocked(confirmEstimates).mockResolvedValue({ created: 1, skipped: 1 });
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(
      summary(
        [],
        [
          sell(),
          sell({ ticker: "000660", name: "SK하이닉스" }),
          sell({ ticker: "035420", name: "NAVER", price_estimated: true, price_krw: 0 }),
          sell({ ticker: "035720", name: "카카오", trade_id: "t9", source: "MANUAL" }),
        ],
      ),
    );
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} side="SELL" />);
    expect(await screen.findByText("단가 확인 필요")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "2026-10-05 NAVER 매도 확정" }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "추정 매도 2건 모두 확정" }));
    expect(vi.mocked(confirmEstimates)).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "모두 확정" }));
    await waitFor(() => expect(vi.mocked(confirmEstimates)).toHaveBeenCalled());
    expect(vi.mocked(confirmEstimates).mock.calls[0]![0].map((i) => i.ticker)).toEqual([
      "005930",
      "000660",
    ]);
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "모두 확정" })).not.toBeInTheDocument(),
    );
  });

  it("기록 삭제는 확인을 거친다 — 확정한 기록은 추정으로 돌아간다고 안내", async () => {
    vi.mocked(fetchPeriodPurchases).mockResolvedValue(
      summary([], [sell({ trade_id: "t1", source: "MANUAL" })]),
    );
    renderWithProviders(<PeriodPurchasesTab accounts={[account]} side="SELL" />);
    fireEvent.click(await screen.findByRole("button", { name: /기록 삭제/ }));
    expect(screen.getByText(/다시 추정으로 보여요/)).toBeInTheDocument();
    expect(vi.mocked(deleteTrade)).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "삭제" }));
    await waitFor(() => expect(vi.mocked(deleteTrade).mock.calls[0]![0]).toBe("t1"));
  });
});
