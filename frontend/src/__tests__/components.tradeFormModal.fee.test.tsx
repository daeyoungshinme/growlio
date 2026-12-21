import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent, waitFor } from "@testing-library/react";
import TradeFormModal from "@/components/assets/TradeFormModal";
import { renderWithProviders } from "@/test/renderWithProviders";
import { updateTradeFeeRate, type AssetAccount } from "@/api/assets";
import {
  confirmEstimates,
  createTrade,
  fetchAllTrades,
  updateTrade,
  type PeriodTrade,
} from "@/api/trades";
import { localToday } from "@/utils/format";
import { toast } from "@/utils/toast";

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
  updateTradeFeeRate: vi.fn(),
  fetchAccountPositions: vi.fn().mockResolvedValue({
    positions: [
      { ticker: "005930", name: "삼성전자", market: "KOSPI", qty: 10 },
      { ticker: "AAPL", name: "Apple", market: "US", qty: 5 },
    ],
  }),
}));

vi.mock("../context/ExchangeRateContext", () => ({
  useExchangeRateContext: () => ({ rate: 1400, isLoading: false, error: null }),
}));

vi.mock("../utils/queryInvalidation", () => ({
  invalidateTradeData: vi.fn(),
  invalidateTradeFeeRateData: vi.fn(),
}));
vi.mock("../utils/toast", () => ({ toast: vi.fn() }));

const accounts = [
  {
    id: "acc-1",
    name: "토스 일반",
    asset_type: "STOCK_TOSS",
    trade_fee_pct_domestic: 0.015,
    trade_fee_pct_overseas: 0.25,
  },
  { id: "acc-2", name: "키움 일반", asset_type: "STOCK_KIWOOM" },
] as AssetAccount[];

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const rate = () => screen.getByLabelText("수수료율 (%)");
const fee = () => screen.getByLabelText("수수료·세금 (원, 선택)");
const submit = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

const samsung = { account_id: "acc-1", ticker: "005930", market: "KOSPI", name: "삼성전자" };

const trade: PeriodTrade = {
  ...samsung,
  trade_id: null,
  account_name: "토스 일반",
  side: "SELL",
  source: "ESTIMATED",
  trade_date: localToday(),
  qty: 10,
  price_krw: 80_000,
  price_usd: null,
  amount_krw: 800_000,
  fee: null,
  notes: null,
  realized_pnl_krw: null,
  price_estimated: false,
  estimated_on: "2026-10-02",
};

const render = (props: Partial<React.ComponentProps<typeof TradeFormModal>> = {}) =>
  renderWithProviders(<TradeFormModal accounts={accounts} onClose={() => {}} {...props} />);

describe("TradeFormModal 수수료 자동 계산", () => {
  beforeEach(() => {
    vi.mocked(createTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(updateTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(confirmEstimates).mockReset().mockResolvedValue({ created: 1, skipped: 0 });
    vi.mocked(fetchAllTrades).mockReset().mockResolvedValue([]);
    vi.mocked(updateTradeFeeRate)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(toast).mockReset();
  });

  it.each(["BUY", "SELL"] as const)(
    "%s — 저장된 요율로 채우고, 안 바꾼 요율은 다시 저장하지 않는다",
    async (defaultSide) => {
      render({ prefill: samsung, defaultSide });
      expect(rate()).toHaveValue(0.015);
      expect(fee()).toHaveValue(null);
      type("수량", "10");
      type("단가 (원)", "80000");
      await waitFor(() => expect(fee()).toHaveValue(120));
      submit("기록 추가");
      await waitFor(() => expect(vi.mocked(createTrade)).toHaveBeenCalled());
      expect(vi.mocked(createTrade).mock.calls[0]![0]).toMatchObject({
        side: defaultSide,
        fee: 120,
      });
      // 이어서 적을 수 있게 요율은 남고 금액만 비워진다
      await waitFor(() => expect(fee()).toHaveValue(null));
      expect(rate()).toHaveValue(0.015);
      expect(vi.mocked(updateTradeFeeRate)).not.toHaveBeenCalled();
    },
  );

  it("종목의 국내·해외에 맞는 요율로 바뀌고, 해외는 원화 환산 금액으로 계산한다", async () => {
    render({ defaultSide: "SELL" });
    const select = await screen.findByLabelText("종목");
    expect(rate()).toBeDisabled();
    fireEvent.change(select, { target: { value: "005930|KOSPI" } });
    type("수수료율 (%)", "0.1");
    fireEvent.change(select, { target: { value: "AAPL|US" } });
    expect(rate()).toHaveValue(0.25);
    type("수량", "2");
    type("단가 (USD)", "200");
    expect(fee()).toHaveValue(1400); // 2 × 280,000원 × 0.25%
  });

  it("직접 고친 금액은 덮지 않고, 되돌리거나 요율을 바꾸면 다시 계산한다", () => {
    render({ prefill: samsung });
    type("수량", "10");
    type("단가 (원)", "80000");
    expect(screen.queryByRole("button", { name: "요율로 다시 계산" })).not.toBeInTheDocument();
    type("수수료·세금 (원, 선택)", "500");
    type("수량", "20");
    expect(fee()).toHaveValue(500);
    fireEvent.click(screen.getByRole("button", { name: "요율로 다시 계산" }));
    expect(fee()).toHaveValue(240);
    type("수수료·세금 (원, 선택)", "");
    expect(fee()).toHaveValue(null);
    type("수수료율 (%)", "0.1");
    expect(fee()).toHaveValue(1600);
  });

  it("계좌를 바꾸면 고치던 요율 대신 그 계좌의 요율을 쓴다", async () => {
    render({ defaultSide: "SELL" });
    fireEvent.change(await screen.findByLabelText("종목"), { target: { value: "005930|KOSPI" } });
    type("수수료율 (%)", "0.1");
    fireEvent.change(screen.getByLabelText("계좌"), { target: { value: "acc-2" } });
    fireEvent.change(await screen.findByLabelText("종목"), { target: { value: "005930|KOSPI" } });
    expect(rate()).toHaveValue(null);
  });

  it.each([
    ["0.1", 0.1],
    ["", null],
  ])("바꾼 요율(%s)은 기록을 저장한 뒤 계좌에 저장한다", async (value, pct) => {
    render({ prefill: samsung });
    type("수량", "1");
    type("단가 (원)", "1000");
    type("수수료율 (%)", value);
    expect(vi.mocked(updateTradeFeeRate)).not.toHaveBeenCalled();
    submit("기록 추가");
    await waitFor(() =>
      expect(vi.mocked(updateTradeFeeRate)).toHaveBeenCalledWith("acc-1", "DOMESTIC", pct),
    );
  });

  it("기록 저장이 실패하면 요율도 저장하지 않는다", async () => {
    vi.mocked(createTrade).mockRejectedValue(new Error("fail"));
    render({ prefill: samsung });
    type("수량", "1");
    type("단가 (원)", "1000");
    type("수수료율 (%)", "0.1");
    submit("기록 추가");
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(vi.mocked(updateTradeFeeRate)).not.toHaveBeenCalled();
  });

  it("요율 저장만 실패하면 기록은 저장된 채 오류를 알린다", async () => {
    vi.mocked(updateTradeFeeRate).mockRejectedValue(new Error("fail"));
    render({ prefill: samsung });
    type("수량", "1");
    type("단가 (원)", "1000");
    type("수수료율 (%)", "0.1");
    submit("기록 추가");
    await waitFor(() => expect(vi.mocked(toast)).toHaveBeenCalledWith(expect.anything(), "error"));
    expect(vi.mocked(toast)).toHaveBeenCalledWith("매매 기록을 저장했습니다", "success");
  });

  it("기존 기록을 고칠 때는 저장된 수수료를 그대로 둔다", async () => {
    render({ trade: { ...trade, trade_id: "t1", fee: 333 } });
    type("수량", "20");
    expect(fee()).toHaveValue(333);
    submit("기록 수정");
    await waitFor(() => expect(vi.mocked(updateTrade)).toHaveBeenCalled());
    expect(vi.mocked(updateTrade).mock.calls[0]![1]).toMatchObject({ qty: 20, fee: 333 });
  });

  it("추정 매도는 채워서 열고, 비워서 확정하면 null로 보내 서버가 다시 채우지 않게 한다", async () => {
    render({ trade });
    await waitFor(() => expect(fee()).toHaveValue(120));
    type("수수료·세금 (원, 선택)", "");
    submit("확정");
    await waitFor(() => expect(vi.mocked(confirmEstimates)).toHaveBeenCalled());
    expect(vi.mocked(confirmEstimates).mock.calls[0]![0][0]).toMatchObject({ fee: null });
  });

  it("추정 매수는 저절로 채우지 않지만 요율로 계산할 수 있다", () => {
    render({ trade: { ...trade, side: "BUY" } });
    expect(fee()).toHaveValue(null);
    fireEvent.click(screen.getByRole("button", { name: "요율로 다시 계산" }));
    expect(fee()).toHaveValue(120);
  });
});
