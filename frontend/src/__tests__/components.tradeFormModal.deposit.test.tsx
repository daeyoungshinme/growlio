import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent, waitFor } from "@testing-library/react";
import TradeFormModal from "@/components/assets/TradeFormModal";
import { renderWithProviders } from "@/test/renderWithProviders";
import { fetchUsdKrwOn, updateAccount, type AssetAccount } from "@/api/assets";
import {
  confirmEstimates,
  createTrade,
  fetchAllTrades,
  updateTrade,
  type PeriodTrade,
} from "@/api/trades";
import { invalidateAccountData } from "@/utils/queryInvalidation";
import { localToday } from "@/utils/format";

// 매매 기록 저장 뒤 수기 계좌 예수금에 반영할지 묻는다 — 현금 흐름(입출금·배당)과 같은 "반영 / 건너뜀"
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
  fetchUsdKrwOn: vi.fn(),
  updateAccount: vi.fn(),
}));
vi.mock("../context/ExchangeRateContext", () => ({
  useExchangeRateContext: () => ({ rate: 1400, isLoading: false, error: null }),
}));
vi.mock("../utils/queryInvalidation", () => ({
  invalidateAccountData: vi.fn(),
  invalidateTradeData: vi.fn(),
  invalidateTradeFeeRateData: vi.fn(),
}));
vi.mock("../utils/toast", () => ({ toast: vi.fn() }));

const manual = {
  id: "acc-m",
  name: "수기 계좌",
  asset_type: "STOCK_OTHER",
  data_source: "MANUAL",
  deposit_krw: 1_000_000,
  deposit_usd: 500,
} as AssetAccount;
const linked = {
  id: "acc-k",
  name: "키움 일반",
  asset_type: "STOCK_KIWOOM",
  data_source: "KIWOOM_API",
  deposit_krw: 1_000_000,
} as AssetAccount;

function fillDomesticBuy(accounts: AssetAccount[]) {
  renderWithProviders(
    <TradeFormModal
      accounts={accounts}
      prefill={{ account_id: accounts[0]!.id, ticker: "005930", market: "KOSPI", name: "삼성전자" }}
      onClose={() => {}}
    />,
  );
  fireEvent.change(screen.getByLabelText("수량"), { target: { value: "3" } });
  fireEvent.change(screen.getByLabelText("단가 (원)"), { target: { value: "10000" } });
}

describe("TradeFormModal 예수금 반영", () => {
  beforeEach(() => {
    vi.mocked(createTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(fetchAllTrades).mockReset().mockResolvedValue([]);
    vi.mocked(updateAccount)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(invalidateAccountData).mockReset();
  });

  it("수기 계좌 매수를 저장하면 묻고, 반영하면 예수금에서 뺀다", async () => {
    fillDomesticBuy([manual]);
    fireEvent.change(screen.getByLabelText("수수료·세금 (원, 선택)"), { target: { value: "15" } });
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));

    expect(await screen.findByText("예수금에 반영할까요?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "반영" }));

    await waitFor(() =>
      expect(vi.mocked(updateAccount)).toHaveBeenCalledWith("acc-m", { deposit_krw: 969_985 }),
    );
    await waitFor(() => expect(vi.mocked(invalidateAccountData)).toHaveBeenCalled());
    expect(screen.queryByText("예수금에 반영할까요?")).not.toBeInTheDocument();
  });

  it("건너뛰면 예수금을 바꾸지 않는다", async () => {
    fillDomesticBuy([manual]);
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));
    fireEvent.click(await screen.findByRole("button", { name: "건너뜀" }));
    expect(screen.queryByText("예수금에 반영할까요?")).not.toBeInTheDocument();
    expect(vi.mocked(updateAccount)).not.toHaveBeenCalled();
  });

  it("증권사 연동 계좌는 묻지 않는다 — 동기화된 예수금에 이미 들어 있다", async () => {
    fillDomesticBuy([linked]);
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));
    await waitFor(() => expect(vi.mocked(createTrade)).toHaveBeenCalled());
    expect(screen.queryByText(/예수금에 반영할까요/)).not.toBeInTheDocument();
  });

  it("해외 매수는 달러 예수금에서 달러로 뺀다", async () => {
    renderWithProviders(
      <TradeFormModal
        accounts={[manual]}
        prefill={{ account_id: "acc-m", ticker: "AAPL", market: "NASDAQ", name: "Apple" }}
        onClose={() => {}}
      />,
    );
    fireEvent.change(screen.getByLabelText("수량"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("단가 (USD)"), { target: { value: "200" } });
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));

    expect(await screen.findByText("달러 예수금에 반영할까요?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "반영" }));
    await waitFor(() =>
      expect(vi.mocked(updateAccount)).toHaveBeenCalledWith("acc-m", { deposit_usd: 100 }),
    );
  });

  it("추정 매수를 확정하면 답할 때까지 창을 두고, 답하면 닫는다", async () => {
    vi.mocked(confirmEstimates).mockReset().mockResolvedValue({ created: 1, skipped: 0 });
    const onClose = vi.fn();
    const estimate: PeriodTrade = {
      trade_id: null,
      account_id: "acc-m",
      account_name: "수기 계좌",
      side: "BUY",
      source: "ESTIMATED",
      trade_date: localToday(),
      ticker: "005930",
      market: "KOSPI",
      name: "삼성전자",
      qty: 2,
      price_krw: 50_000,
      price_usd: null,
      amount_krw: 100_000,
      fee: 0,
      notes: null,
      realized_pnl_krw: null,
      price_estimated: false,
      estimated_on: "2026-10-02",
    };
    renderWithProviders(<TradeFormModal accounts={[manual]} trade={estimate} onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: "확정" }));

    expect(await screen.findByText("예수금에 반영할까요?")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "반영" }));
    expect(onClose).toHaveBeenCalled();
    await waitFor(() =>
      expect(vi.mocked(updateAccount)).toHaveBeenCalledWith("acc-m", { deposit_krw: 900_000 }),
    );
  });

  it("해외 기록의 거래일만 바꾸면 달러 예수금 반영을 묻지 않는다 — 환율 차이는 달러 변화가 아니다 (plans/269 A1)", async () => {
    // 12/1 종가 1,300원, 12/2 종가 1,400원 — 달러 단가·수량은 그대로
    vi.mocked(fetchUsdKrwOn).mockImplementation((date: string) =>
      Promise.resolve({ usd_krw: date === "2026-12-01" ? 1300 : 1400, rate_date: date }),
    );
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    const onClose = vi.fn();
    const record: PeriodTrade = {
      trade_id: "t-1",
      account_id: "acc-m",
      account_name: "수기 계좌",
      side: "BUY",
      source: "MANUAL",
      trade_date: "2026-12-01",
      ticker: "AAPL",
      market: "NASDAQ",
      name: "Apple",
      qty: 2,
      price_krw: 260_000,
      price_usd: 200,
      amount_krw: 520_000,
      fee: 0,
      notes: null,
      realized_pnl_krw: null,
      price_estimated: false,
      estimated_on: null,
    };
    renderWithProviders(<TradeFormModal accounts={[manual]} trade={record} onClose={onClose} />);
    fireEvent.change(screen.getByLabelText("거래일"), { target: { value: "2026-12-02" } });
    await screen.findByText(/2026-12-02 종가 환율/);
    fireEvent.click(screen.getByRole("button", { name: "기록 수정" }));

    await waitFor(() => expect(vi.mocked(updateTrade)).toHaveBeenCalled());
    // 원화 단가는 새 거래일 환율로 다시 계산되지만(200 × 1,400), 달러 예수금 변화는 0
    expect(vi.mocked(updateTrade).mock.calls[0]?.[1]).toMatchObject({
      price_krw: 280_000,
      price_usd: 200,
    });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(screen.queryByText(/예수금에 반영할까요/)).not.toBeInTheDocument();
    expect(vi.mocked(updateAccount)).not.toHaveBeenCalled();
  });

  it("오늘 현재 환율로 저장한 해외 기록을 나중에 그대로 저장해도 묻지 않는다 (plans/270 A1)", async () => {
    // 저장할 땐 현재 환율 1,450원(200달러 → 290,000원), 다시 열 땐 그날 종가 1,400원
    vi.mocked(fetchUsdKrwOn).mockResolvedValue({ usd_krw: 1400, rate_date: "2026-12-01" });
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    const onClose = vi.fn();
    const record: PeriodTrade = {
      trade_id: "t-2",
      account_id: "acc-m",
      account_name: "수기 계좌",
      side: "BUY",
      source: "MANUAL",
      trade_date: "2026-12-01",
      ticker: "AAPL",
      market: "NASDAQ",
      name: "Apple",
      qty: 2,
      price_krw: 290_000,
      price_usd: 200,
      amount_krw: 580_000,
      fee: 0,
      notes: null,
      realized_pnl_krw: null,
      price_estimated: false,
      estimated_on: null,
    };
    renderWithProviders(<TradeFormModal accounts={[manual]} trade={record} onClose={onClose} />);
    await screen.findByText(/2026-12-01 종가 환율/);
    fireEvent.click(screen.getByRole("button", { name: "기록 수정" }));

    await waitFor(() => expect(vi.mocked(updateTrade)).toHaveBeenCalled());
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(screen.queryByText(/예수금에 반영할까요/)).not.toBeInTheDocument();
    expect(vi.mocked(updateAccount)).not.toHaveBeenCalled();
  });

  it("수수료가 있는 해외 기록도 그대로 저장하면 묻지 않는다 — 원화 수수료를 새 환율로 나누지 않는다 (plans/271 A1)", async () => {
    // 저장할 땐 현재 환율 1,450원(200달러 → 290,000원), 다시 열 땐 그날 종가 1,400원
    vi.mocked(fetchUsdKrwOn).mockResolvedValue({ usd_krw: 1400, rate_date: "2026-12-01" });
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    const onClose = vi.fn();
    const record: PeriodTrade = {
      trade_id: "t-3",
      account_id: "acc-m",
      account_name: "수기 계좌",
      side: "BUY",
      source: "MANUAL",
      trade_date: "2026-12-01",
      ticker: "AAPL",
      market: "NASDAQ",
      name: "Apple",
      qty: 2,
      price_krw: 290_000,
      price_usd: 200,
      amount_krw: 580_000,
      fee: 1450,
      notes: null,
      realized_pnl_krw: null,
      price_estimated: false,
      estimated_on: null,
    };
    renderWithProviders(<TradeFormModal accounts={[manual]} trade={record} onClose={onClose} />);
    await screen.findByText(/2026-12-01 종가 환율/);
    fireEvent.click(screen.getByRole("button", { name: "기록 수정" }));

    await waitFor(() => expect(vi.mocked(updateTrade)).toHaveBeenCalled());
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(screen.queryByText(/예수금에 반영할까요/)).not.toBeInTheDocument();
    expect(vi.mocked(updateAccount)).not.toHaveBeenCalled();
  });
});
