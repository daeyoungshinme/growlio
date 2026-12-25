import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent, waitFor } from "@testing-library/react";
import TradeFormModal from "@/components/assets/TradeFormModal";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { AssetAccount } from "@/api/assets";
import { localToday } from "@/utils/format";
import type { PeriodTrade } from "@/api/trades";
import {
  confirmEstimates,
  createTrade,
  deleteTrade,
  fetchAllTrades,
  updateTrade,
} from "@/api/trades";

vi.mock("../api/trades", () => ({
  confirmEstimates: vi.fn(),
  createTrade: vi.fn(),
  deleteTrade: vi.fn(),
  fetchAllTrades: vi.fn(),
  fetchSellTaxRate: vi.fn().mockResolvedValue({ rate_bp: 20, taxable: false }),
  updateTrade: vi.fn(),
}));

vi.mock("../api/assets", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/assets")>()),
  fetchAccountPositions: vi.fn().mockResolvedValue({ positions: [] }),
  // 지난 날짜 해외 기록을 고칠 때 거래일 환율
  fetchUsdKrwOn: vi.fn().mockResolvedValue({ usd_krw: 1400, rate_date: "2026-10-01" }),
}));

vi.mock("../context/ExchangeRateContext", () => ({
  useExchangeRateContext: () => ({ rate: 1400, isLoading: false, error: null }),
}));

vi.mock("../utils/queryInvalidation", () => ({
  invalidateTradeData: vi.fn(),
}));

vi.mock("../utils/toast", () => ({ toast: vi.fn() }));

const accounts = [{ id: "acc-1", name: "키움 일반", asset_type: "STOCK_KIWOOM" }] as AssetAccount[];

describe("TradeFormModal", () => {
  beforeEach(() => {
    vi.mocked(createTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(fetchAllTrades).mockReset().mockResolvedValue([]);
  });

  it("해외 종목은 USD 단가를 원화로 환산해 저장", async () => {
    renderWithProviders(
      <TradeFormModal
        accounts={accounts}
        prefill={{ account_id: "acc-1", ticker: "AAPL", market: "NASDAQ", name: "Apple" }}
        onClose={() => {}}
      />,
    );
    expect(screen.getByLabelText("단가 (USD)")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("수량"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("단가 (USD)"), { target: { value: "200" } });
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));
    await waitFor(() => expect(vi.mocked(createTrade)).toHaveBeenCalled());
    expect(vi.mocked(createTrade).mock.calls[0]![0]).toMatchObject({
      account_id: "acc-1",
      side: "BUY",
      ticker: "AAPL",
      market: "NASDAQ",
      qty: 2,
      price_krw: 280_000,
    });
  });

  it("종목 미선택이면 저장하지 않고 오류 표시", async () => {
    renderWithProviders(<TradeFormModal accounts={accounts} onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("수량"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("단가 (원)"), { target: { value: "1000" } });
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("종목을 선택해주세요");
    expect(vi.mocked(createTrade)).not.toHaveBeenCalled();
  });

  it("기존 기록 목록 표시", async () => {
    vi.mocked(fetchAllTrades).mockResolvedValue([
      {
        id: "t1",
        account_id: "acc-1",
        side: "SELL",
        ticker: "005930",
        market: "KOSPI",
        name: "삼성전자",
        qty: 3,
        price_krw: 80_000,
        fee: null,
        trade_date: "2026-10-05",
        notes: null,
        created_at: "2026-10-05T00:00:00Z",
      },
    ]);
    renderWithProviders(
      <TradeFormModal
        accounts={accounts}
        prefill={{ account_id: "acc-1", ticker: "005930", market: "KOSPI", name: "삼성전자" }}
        onClose={() => {}}
      />,
    );
    expect(await screen.findByText("이 종목의 기록")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "2026-10-05 기록 삭제" })).toBeInTheDocument();
  });

  it("달러 단가가 없는 옛 해외 기록은 거래일 환율로 나눈 달러로 열고, 단가를 안 고치면 원화 단가를 그대로 저장한다", async () => {
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(fetchAllTrades).mockResolvedValue([
      {
        id: "t9",
        account_id: "acc-1",
        side: "BUY",
        ticker: "AAPL",
        market: "NASDAQ",
        name: "Apple",
        qty: 2,
        price_krw: 280_000,
        fee: 100,
        trade_date: "2026-10-01",
        notes: null,
        created_at: "2026-10-01T00:00:00Z",
      },
    ]);
    renderWithProviders(
      <TradeFormModal
        accounts={accounts}
        prefill={{ account_id: "acc-1", ticker: "AAPL", market: "NASDAQ", name: "Apple" }}
        onClose={() => {}}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "2026-10-01 기록 수정" }));
    await waitFor(() => expect(screen.getByLabelText("단가 (USD)")).toHaveValue(200));
    fireEvent.change(screen.getByLabelText("수량"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "기록 수정" }));
    await waitFor(() => expect(vi.mocked(updateTrade)).toHaveBeenCalled());
    expect(vi.mocked(updateTrade).mock.calls[0]).toEqual([
      "t9",
      expect.objectContaining({
        side: "BUY",
        qty: 3,
        price_krw: 280_000,
        price_usd: 200,
        fee: 100,
      }),
    ]);
    expect(vi.mocked(createTrade)).not.toHaveBeenCalled();
  });

  it("달러로 적은 해외 기록은 그 달러 단가로 열고, 고친 달러를 거래일 환율로 환산해 저장한다", async () => {
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(fetchAllTrades).mockResolvedValue([
      {
        id: "t8",
        account_id: "acc-1",
        side: "BUY",
        ticker: "AAPL",
        market: "NASDAQ",
        name: "Apple",
        qty: 2,
        price_krw: 280_000,
        price_usd: 200.5,
        fee: null,
        trade_date: "2026-10-01",
        notes: null,
        created_at: "2026-10-01T00:00:00Z",
      },
    ]);
    renderWithProviders(
      <TradeFormModal
        accounts={accounts}
        prefill={{ account_id: "acc-1", ticker: "AAPL", market: "NASDAQ", name: "Apple" }}
        onClose={() => {}}
      />,
    );
    // 목록도 달러 단가로 보인다
    expect(await screen.findByText(/\$200\.50/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "2026-10-01 기록 수정" }));
    expect(screen.getByLabelText("단가 (USD)")).toHaveValue(200.5);
    fireEvent.change(screen.getByLabelText("단가 (USD)"), { target: { value: "210" } });
    await screen.findByText(/2026-10-01 종가 환율/);
    fireEvent.click(screen.getByRole("button", { name: "기록 수정" }));
    await waitFor(() => expect(vi.mocked(updateTrade)).toHaveBeenCalled());
    expect(vi.mocked(updateTrade).mock.calls[0]).toEqual([
      "t8",
      expect.objectContaining({ price_krw: 294_000, price_usd: 210 }),
    ]);
  });

  it("국내 기록은 원화로 고치고 달러 단가를 비운다", async () => {
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(fetchAllTrades).mockResolvedValue([
      {
        id: "t6",
        account_id: "acc-1",
        side: "BUY",
        ticker: "005930",
        market: "KOSPI",
        name: "삼성전자",
        qty: 1,
        price_krw: 70_000,
        fee: null,
        trade_date: "2026-10-01",
        notes: null,
        created_at: "2026-10-01T00:00:00Z",
      },
    ]);
    renderWithProviders(
      <TradeFormModal
        accounts={accounts}
        prefill={{ account_id: "acc-1", ticker: "005930", market: "KOSPI", name: "삼성전자" }}
        onClose={() => {}}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "2026-10-01 기록 수정" }));
    expect(screen.getByLabelText("단가 (원)")).toHaveValue(70000);
    fireEvent.click(screen.getByRole("button", { name: "기록 수정" }));
    await waitFor(() => expect(vi.mocked(updateTrade)).toHaveBeenCalled());
    expect(vi.mocked(updateTrade).mock.calls[0]![1]).toMatchObject({
      price_krw: 70_000,
      price_usd: null,
    });
  });

  const feeRecord = {
    id: "t5",
    account_id: "acc-1",
    side: "BUY" as const,
    ticker: "005930",
    market: "KOSPI",
    name: "삼성전자",
    qty: 1,
    price_krw: 70_000,
    fee: 300,
    trade_date: "2026-10-03",
    notes: "메모",
    created_at: "2026-10-03T00:00:00Z",
  };
  const renderWithRecord = () =>
    renderWithProviders(
      <TradeFormModal
        accounts={accounts}
        prefill={{ account_id: "acc-1", ticker: "005930", market: "KOSPI", name: "삼성전자" }}
        onClose={() => {}}
      />,
    );

  it("수정에서 수수료·메모를 비우면 null로 보내 기존 값을 지운다", async () => {
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(fetchAllTrades).mockResolvedValue([feeRecord]);
    renderWithRecord();
    fireEvent.click(await screen.findByRole("button", { name: "2026-10-03 기록 수정" }));
    fireEvent.change(screen.getByLabelText("수수료·세금 (원, 선택)"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText(/메모/), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "기록 수정" }));
    await waitFor(() => expect(vi.mocked(updateTrade)).toHaveBeenCalled());
    expect(vi.mocked(updateTrade).mock.calls[0]![1]).toMatchObject({ fee: null, notes: null });
  });

  it("수정 중인 기록을 삭제하면 deleteTrade 호출 + 수정 모드 해제", async () => {
    vi.mocked(deleteTrade)
      .mockReset()
      .mockResolvedValue(undefined as never);
    vi.mocked(fetchAllTrades).mockResolvedValue([feeRecord]);
    renderWithRecord();
    fireEvent.click(await screen.findByRole("button", { name: "2026-10-03 기록 수정" }));
    expect(screen.getByRole("button", { name: "기록 수정" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "2026-10-03 기록 삭제" }));
    // 확인 단계 — 삭제 전엔 API가 호출되지 않는다
    expect(screen.getByText(/기록을 삭제할까요\?/)).toBeInTheDocument();
    expect(vi.mocked(deleteTrade)).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "삭제" }));
    await waitFor(() => expect(vi.mocked(deleteTrade)).toHaveBeenCalled());
    expect(vi.mocked(deleteTrade).mock.calls[0]![0]).toBe("t5");
    expect(screen.getByRole("button", { name: "기록 추가" })).toBeInTheDocument();
  });

  it("삭제 확인에서 취소하면 deleteTrade를 호출하지 않는다", async () => {
    vi.mocked(deleteTrade)
      .mockReset()
      .mockResolvedValue(undefined as never);
    vi.mocked(fetchAllTrades).mockResolvedValue([feeRecord]);
    renderWithRecord();
    fireEvent.click(await screen.findByRole("button", { name: "2026-10-03 기록 삭제" }));
    fireEvent.click(screen.getByRole("button", { name: "취소" }));
    expect(screen.queryByText(/기록을 삭제할까요\?/)).not.toBeInTheDocument();
    expect(vi.mocked(deleteTrade)).not.toHaveBeenCalled();
  });

  // 오늘 날짜라 거래일 환율 조회 없이 현재 환율(1,400)을 쓴다
  const estimate: PeriodTrade = {
    trade_id: null,
    account_id: "acc-1",
    account_name: "키움 일반",
    side: "SELL",
    source: "ESTIMATED",
    trade_date: localToday(),
    ticker: "AAPL",
    // 토스 해외 종목 — 시장만 보면 해외로 판정되지 않는다
    market: "US",
    name: "Apple",
    qty: 2,
    price_krw: 280_000,
    price_usd: 200,
    amount_krw: 560_000,
    fee: null,
    notes: null,
    realized_pnl_krw: null,
    price_estimated: false,
    estimated_on: "2026-10-02",
  };

  it("추정 매도는 값이 채워져 열리고, 고친 값으로 확정한 뒤 닫힌다", async () => {
    vi.mocked(confirmEstimates).mockReset().mockResolvedValue({ created: 1, skipped: 0 });
    const onClose = vi.fn();
    renderWithProviders(<TradeFormModal accounts={accounts} trade={estimate} onClose={onClose} />);
    expect(screen.getByLabelText("수량")).toHaveValue(2);
    expect(screen.getByLabelText("단가 (USD)")).toHaveValue(200);
    fireEvent.change(screen.getByLabelText("단가 (USD)"), { target: { value: "210" } });
    fireEvent.click(screen.getByRole("button", { name: "확정" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(vi.mocked(confirmEstimates).mock.calls[0]![0]).toEqual([
      expect.objectContaining({
        side: "SELL",
        market: "US",
        estimated_on: "2026-10-02",
        qty: 2,
        price_krw: 294_000,
      }),
    ]);
    expect(vi.mocked(createTrade)).not.toHaveBeenCalled();
  });

  it("단가를 모르는 추정은 단가를 비워 두고 적어야 확정된다", async () => {
    vi.mocked(confirmEstimates).mockReset();
    renderWithProviders(
      <TradeFormModal
        accounts={accounts}
        trade={{
          ...estimate,
          market: "KOSPI",
          price_usd: null,
          price_krw: 52_000,
          price_estimated: true,
        }}
        onClose={() => {}}
      />,
    );
    expect(screen.getByLabelText("단가 (원)")).toHaveValue(null);
    fireEvent.click(screen.getByRole("button", { name: "확정" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("단가를 입력해주세요");
    expect(vi.mocked(confirmEstimates)).not.toHaveBeenCalled();
  });

  it("목록에서 연 기록은 바로 수정 모드이고 저장하면 닫힌다", async () => {
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    const onClose = vi.fn();
    renderWithProviders(
      <TradeFormModal
        accounts={accounts}
        trade={{ ...estimate, trade_id: "t7", market: "NASDAQ", price_usd: null }}
        onClose={onClose}
      />,
    );
    // 오늘 거래라 현재 환율(1,400)로 나눈 달러
    expect(screen.getByLabelText("단가 (USD)")).toHaveValue(200);
    fireEvent.change(screen.getByLabelText("수량"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "기록 수정" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(vi.mocked(updateTrade).mock.calls[0]).toEqual([
      "t7",
      expect.objectContaining({ side: "SELL", qty: 3, price_krw: 280_000 }),
    ]);
  });
});
