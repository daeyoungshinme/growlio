import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent, waitFor } from "@testing-library/react";
import TradeFormModal from "@/components/assets/TradeFormModal";
import { renderWithProviders } from "@/test/renderWithProviders";
import { updateTradeFeeRate, type AssetAccount } from "@/api/assets";
import {
  createTrade,
  fetchAllTrades,
  fetchSellTaxRate,
  updateTrade,
  type PeriodTrade,
} from "@/api/trades";
import { localToday } from "@/utils/format";

vi.mock("../api/trades", () => ({
  confirmEstimates: vi.fn(),
  createTrade: vi.fn(),
  deleteTrade: vi.fn(),
  fetchAllTrades: vi.fn().mockResolvedValue([]),
  fetchSellTaxRate: vi.fn(),
  updateTrade: vi.fn(),
}));

vi.mock("../api/assets", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/assets")>()),
  updateTradeFeeRate: vi.fn(),
  fetchAccountPositions: vi.fn().mockResolvedValue({ positions: [] }),
}));

vi.mock("../context/ExchangeRateContext", () => ({
  useExchangeRateContext: () => ({ rate: 1400, isLoading: false, error: null }),
}));

vi.mock("../utils/queryInvalidation", () => ({
  invalidateTradeData: vi.fn(),
  invalidateTradeFeeRateData: vi.fn(),
}));
vi.mock("../utils/toast", () => ({ toast: vi.fn() }));

const FEE = "수수료·세금 (원, 선택)";
const accountWith = (pct: number | null) =>
  [
    { id: "acc-1", name: "키움 일반", asset_type: "STOCK_KIWOOM", trade_fee_pct_domestic: pct },
  ] as AssetAccount[];
const samsung = { account_id: "acc-1", ticker: "005935", market: "KOSPI", name: "삼성전자우" };

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const fee = () => screen.getByLabelText(FEE);
const taxBox = () => screen.findByRole("checkbox", { name: /증권거래세/ });

function open(
  pct: number | null,
  props: Partial<React.ComponentProps<typeof TradeFormModal>> = {},
) {
  renderWithProviders(
    <TradeFormModal
      accounts={accountWith(pct)}
      prefill={samsung}
      defaultSide="SELL"
      onClose={() => {}}
      {...props}
    />,
  );
}
const fill = () => {
  type("수량", "50");
  type("단가 (원)", "160000");
};

describe("TradeFormModal 증권거래세", () => {
  beforeEach(() => {
    vi.mocked(createTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(updateTradeFeeRate)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(fetchSellTaxRate).mockReset().mockResolvedValue({ rate_bp: 20, taxable: true });
  });

  it("요율과 거래세를 더해 실제로 빠진 16,340원을 채운다", async () => {
    open(0.00425);
    expect(await taxBox()).toBeChecked();
    fill();
    expect(fee()).toHaveValue(16_340);
    expect(screen.getByText(/수수료 .*340.* \+ 거래세 .*16,000/)).toBeInTheDocument();
    fireEvent.click(await taxBox());
    expect(fee()).toHaveValue(340);
  });

  it("요율을 모르면 거래세만 채우고, 실제 금액으로 요율을 맞춰 저장한다", async () => {
    open(null);
    await taxBox();
    fill();
    expect(fee()).toHaveValue(16_000);
    expect(screen.getByText(/수수료율을 적으면 수수료도 더합니다/)).toBeInTheDocument();
    type(FEE, "16340");
    fireEvent.click(screen.getByRole("button", { name: "이 금액으로 요율 맞추기" }));
    expect(screen.getByLabelText("수수료율 (%)")).toHaveValue(0.00425);
    expect(fee()).toHaveValue(16_340);
    expect(
      screen.queryByRole("button", { name: "이 금액으로 요율 맞추기" }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));
    await waitFor(() =>
      expect(vi.mocked(updateTradeFeeRate)).toHaveBeenCalledWith("acc-1", "DOMESTIC", 0.00425),
    );
    expect(vi.mocked(createTrade).mock.calls[0]![0]).toMatchObject({ side: "SELL", fee: 16_340 });
  });

  it("거래세보다 적은 금액은 요율을 맞추지 않고 알린다", async () => {
    open(null);
    await taxBox();
    fill();
    type(FEE, "340");
    expect(screen.getByText(/보다 적습니다/)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "이 금액으로 요율 맞추기" }),
    ).not.toBeInTheDocument();
  });

  it("ETF는 거래세를 빼고, 잘못 가렸으면 직접 켤 수 있다", async () => {
    vi.mocked(fetchSellTaxRate).mockResolvedValue({ rate_bp: 20, taxable: false });
    open(null);
    expect(await taxBox()).not.toBeChecked();
    fill();
    expect(fee()).toHaveValue(null);
    fireEvent.click(await taxBox());
    expect(fee()).toHaveValue(16_000);
  });

  it("거래일을 바꾸면 그날의 세율로 다시 계산한다", async () => {
    vi.mocked(fetchSellTaxRate).mockImplementation(({ trade_date }) =>
      Promise.resolve({ rate_bp: trade_date === "2025-06-02" ? 15 : 20, taxable: true }),
    );
    open(null);
    await taxBox();
    fill();
    type("거래일", "2025-06-02");
    await waitFor(() => expect(fee()).toHaveValue(12_000));
  });

  it("세율을 못 받으면 수수료만 채우지 않고 다시 시도할 수 있다", async () => {
    vi.mocked(fetchSellTaxRate).mockRejectedValueOnce(new Error("fail"));
    open(0.00425);
    fill();
    const retry = await screen.findByRole("button", { name: "다시 시도" });
    expect(fee()).toHaveValue(null);
    fireEvent.click(retry);
    await waitFor(() => expect(fee()).toHaveValue(16_340));
  });

  it("세율을 받는 중에는 저장을 막고, 금액을 직접 적었으면 저장한다", async () => {
    vi.mocked(fetchSellTaxRate).mockReturnValue(new Promise(() => {}));
    open(0.00425);
    fill();
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("증권거래세율을 불러오는 중");
    expect(vi.mocked(createTrade)).not.toHaveBeenCalled();
    type(FEE, "16340");
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));
    await waitFor(() => expect(vi.mocked(createTrade)).toHaveBeenCalled());
  });

  it("세율표에 없는 옛 거래는 계산하지 않고 직접 적게 한다", async () => {
    vi.mocked(fetchSellTaxRate).mockResolvedValue({ rate_bp: null, taxable: true });
    open(0.00425);
    fill();
    expect(await screen.findByText(/세율은 알 수 없어/)).toBeInTheDocument();
    expect(fee()).toHaveValue(null);
  });

  it("매수와 해외 매도는 거래세를 조회하지 않는다", () => {
    open(0.00425, { defaultSide: "BUY" });
    fill();
    expect(fee()).toHaveValue(340);
    open(null, { prefill: { ...samsung, ticker: "AAPL", market: "US", name: "Apple" } });
    expect(vi.mocked(fetchSellTaxRate)).not.toHaveBeenCalled();
  });

  it("기록 수정을 취소하면 고치던 요율과 거래세 선택이 새 기록에 남지 않는다", async () => {
    const day = localToday();
    vi.mocked(fetchAllTrades).mockResolvedValueOnce([
      {
        ...samsung,
        id: "t1",
        side: "SELL",
        qty: 1,
        price_krw: 100_000,
        fee: 200,
        trade_date: day,
        notes: null,
        created_at: "",
      },
    ]);
    open(0.00425);
    fireEvent.click(await screen.findByRole("button", { name: `${day} 기록 수정` }));
    fireEvent.click(await taxBox());
    type("수수료율 (%)", "1");
    fireEvent.click(screen.getByRole("button", { name: "수정 취소" }));
    expect(await taxBox()).toBeChecked();
    fill();
    expect(fee()).toHaveValue(16_340);
  });

  it("기존 기록의 금액은 두고, 다시 계산을 눌러야 거래세를 넣는다", async () => {
    const trade = {
      ...samsung,
      trade_id: "t1",
      account_name: "키움 일반",
      side: "SELL",
      source: "MANUAL",
      trade_date: localToday(),
      qty: 50,
      price_krw: 160_000,
      price_usd: null,
      amount_krw: 8_000_000,
      fee: 340,
      notes: null,
      realized_pnl_krw: null,
      price_estimated: false,
      estimated_on: null,
    } as PeriodTrade;
    open(0.00425, { trade });
    await taxBox();
    expect(fee()).toHaveValue(340);
    fireEvent.click(screen.getByRole("button", { name: "요율로 다시 계산" }));
    expect(fee()).toHaveValue(16_340);
  });
});
