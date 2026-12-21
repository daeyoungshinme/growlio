import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent, waitFor, within } from "@testing-library/react";
import TradeFormModal from "@/components/assets/TradeFormModal";
import { renderWithProviders } from "@/test/renderWithProviders";
import { fetchAccountPositions, type AssetAccount } from "@/api/assets";
import { createTrade, fetchAllTrades } from "@/api/trades";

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
  fetchAccountPositions: vi.fn(),
}));

vi.mock("../context/ExchangeRateContext", () => ({
  useExchangeRateContext: () => ({ rate: 1400, isLoading: false, error: null }),
}));

vi.mock("../utils/queryInvalidation", () => ({ invalidateTradeData: vi.fn() }));
vi.mock("../utils/toast", () => ({ toast: vi.fn() }));

vi.mock("../hooks/useStockSearch", () => ({
  useStockSearch: () => ({
    suggestions: [
      { ticker: "035720", market: "KOSPI", name: "카카오" },
      { ticker: "247540", market: "KOSDAQ", name: "에코프로비엠" },
    ],
    isSearching: false,
    search: vi.fn(),
    clearSuggestions: vi.fn(),
  }),
}));

const accounts = [
  { id: "acc-1", name: "키움 일반", asset_type: "STOCK_KIWOOM" },
  { id: "acc-2", name: "토스 일반", asset_type: "STOCK_TOSS" },
] as AssetAccount[];

const HOLDINGS: Record<string, { ticker: string; name: string; market: string; qty: number }[]> = {
  "acc-1": [
    { ticker: "005930", name: "삼성전자", market: "KOSPI", qty: 10 },
    // 코스닥 종목도 증권사 보유분은 "KOSPI"로 저장된다
    { ticker: "247540", name: "에코프로비엠", market: "KOSPI", qty: 3 },
    { ticker: "000660", name: "SK하이닉스", market: "KOSPI", qty: 0 },
  ],
  "acc-2": [{ ticker: "AAPL", name: "Apple", market: "US", qty: 5 }],
};

const mockHoldings = (positionsOf: (id: string) => unknown[]) =>
  vi
    .mocked(fetchAccountPositions)
    .mockImplementation((id) => Promise.resolve({ positions: positionsOf(id) } as never));

const renderModal = (defaultSide: "BUY" | "SELL" = "SELL") =>
  renderWithProviders(
    <TradeFormModal accounts={accounts} defaultSide={defaultSide} onClose={() => {}} />,
  );

const pick = async (value: string) =>
  fireEvent.change(await screen.findByLabelText("종목"), { target: { value } });

const chooseAccount = (id: string) =>
  fireEvent.change(screen.getByLabelText("계좌"), { target: { value: id } });

const record = (over: object) => ({
  id: "t1",
  account_id: "acc-1",
  side: "SELL",
  ticker: "247540",
  market: "KOSDAQ",
  name: "에코프로비엠",
  qty: 1,
  price_krw: 100_000,
  fee: null,
  trade_date: "2026-10-03",
  notes: null,
  created_at: "2026-10-03T00:00:00Z",
  ...over,
});

describe("TradeFormModal 매도 보유 종목 선택", () => {
  beforeEach(() => {
    vi.mocked(createTrade)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(fetchAllTrades).mockReset().mockResolvedValue([]);
    vi.mocked(fetchAccountPositions).mockReset();
    mockHoldings((id) => HOLDINGS[id] ?? []);
  });

  it("고른 계좌의 보유 종목만 보이고 고른 종목으로 매도를 저장한다", async () => {
    renderModal();
    const select = await screen.findByLabelText("종목");
    expect(
      within(select)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["보유 종목 선택", "삼성전자 (005930) · 10주", "에코프로비엠 (247540) · 3주"]);
    expect(screen.queryByText(/카카오/)).not.toBeInTheDocument();

    await pick("005930|KOSPI");
    await screen.findByRole("checkbox", { name: /증권거래세/ });
    // 이미 동기화된 뒤면 보유 수량보다 많이 판 기록이 정상이다
    fireEvent.change(screen.getByLabelText("수량"), { target: { value: "20" } });
    fireEvent.change(screen.getByLabelText("단가 (원)"), { target: { value: "80000" } });
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));
    await waitFor(() => expect(vi.mocked(createTrade)).toHaveBeenCalled());
    expect(vi.mocked(createTrade).mock.calls[0]![0]).toMatchObject({
      account_id: "acc-1",
      side: "SELL",
      ticker: "005930",
      market: "KOSPI",
      name: "삼성전자",
      qty: 20,
      price_krw: 80_000,
    });
  });

  it("계좌를 바꾸면 고른 종목·단가를 비우고 새 계좌의 보유 종목을 보인다", async () => {
    renderModal();
    await pick("005930|KOSPI");
    fireEvent.change(screen.getByLabelText("단가 (원)"), { target: { value: "80000" } });
    chooseAccount("acc-2");
    expect(await screen.findByRole("option", { name: /Apple/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /삼성전자/ })).not.toBeInTheDocument();
    expect(screen.getByLabelText("종목")).toHaveValue("");
    expect(screen.getByLabelText("단가 (원)")).toHaveValue(null);
  });

  it("토스 해외 보유 종목(시장 US)은 달러 단가를 원화로 환산해 저장한다", async () => {
    renderModal();
    chooseAccount("acc-2");
    await screen.findByRole("option", { name: /Apple/ });
    await pick("AAPL|US");
    fireEvent.change(screen.getByLabelText("수량"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("단가 (USD)"), { target: { value: "200" } });
    fireEvent.click(screen.getByRole("button", { name: "기록 추가" }));
    await waitFor(() => expect(vi.mocked(createTrade)).toHaveBeenCalled());
    expect(vi.mocked(createTrade).mock.calls[0]![0]).toMatchObject({
      market: "US",
      price_krw: 280_000,
    });
  });

  it("전부 판 종목은 전체 검색으로 고르고, 보유 종목 목록으로 돌아올 수 있다", async () => {
    renderModal();
    await screen.findByLabelText("종목");
    fireEvent.click(screen.getByRole("button", { name: "전부 판 종목 찾기" }));
    fireEvent.click(screen.getByRole("button", { name: "보유 종목에서 고르기" }));
    expect(screen.getByRole("option", { name: /삼성전자/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "전부 판 종목 찾기" }));
    fireEvent.click(screen.getByRole("button", { name: /카카오/ }));
    expect(screen.getByText("카카오")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "변경" }));
    expect(screen.getByRole("option", { name: /삼성전자/ })).toBeInTheDocument();
  });

  it("매수에서 매도로 바꾸면 보유하지 않은 종목은 비우고 보유 종목은 남긴다", async () => {
    renderModal("BUY");
    await waitFor(() => expect(vi.mocked(fetchAccountPositions)).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: /카카오/ }));
    fireEvent.click(screen.getByRole("button", { name: "매도" }));
    expect(await screen.findByLabelText("종목")).toHaveValue("");

    fireEvent.click(screen.getByRole("button", { name: "매수" }));
    fireEvent.click(screen.getByRole("button", { name: /에코프로비엠/ }));
    fireEvent.click(screen.getByRole("button", { name: "매도" }));
    expect(screen.getByLabelText("종목")).toHaveValue("247540|KOSPI");
  });

  it("기록 수정 중 구분을 매도로 바꿔도 종목을 비우지 않는다", async () => {
    vi.mocked(fetchAllTrades).mockResolvedValue([
      record({ side: "BUY", ticker: "035720", market: "KOSPI", name: "카카오" }),
    ] as never);
    renderModal("BUY");
    fireEvent.click(screen.getByRole("button", { name: /카카오/ }));
    fireEvent.click(await screen.findByRole("button", { name: "2026-10-03 기록 수정" }));
    fireEvent.click(screen.getByRole("button", { name: "매도" }));
    expect(screen.getByText("카카오")).toBeInTheDocument();
    expect(screen.getByLabelText("수량")).toHaveValue(1);
    expect(screen.getByRole("button", { name: "기록 수정" })).toBeInTheDocument();
  });

  it("시장 이름이 달라도 같은 종목의 기록을 보인다", async () => {
    vi.mocked(fetchAllTrades).mockResolvedValue([
      record({}),
      record({ id: "t2", market: "NASDAQ", trade_date: "2026-10-04" }),
    ] as never);
    renderModal();
    await pick("247540|KOSPI");
    expect(await screen.findByRole("button", { name: "2026-10-03 기록 수정" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "2026-10-04 기록 수정" })).not.toBeInTheDocument();
  });

  it("보유 종목이 없으면 안내하고 전체 검색은 열어 둔다", async () => {
    mockHoldings(() => []);
    renderModal();
    expect(screen.getByText("보유 종목을 불러오는 중...")).toBeInTheDocument();
    expect(await screen.findByText("이 계좌에 보유 종목이 없습니다.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "전부 판 종목 찾기" })).toBeInTheDocument();
  });

  it("조회에 실패하면 보유 없음으로 보이지 않고 다시 시도할 수 있다", async () => {
    vi.mocked(fetchAccountPositions).mockRejectedValueOnce(new Error("fail"));
    renderModal();
    fireEvent.click(await screen.findByRole("button", { name: "다시 시도" }));
    expect(await screen.findByRole("option", { name: /삼성전자/ })).toBeInTheDocument();
  });

  it("종목이 정해진 창은 보유 종목을 조회하지 않는다", () => {
    renderWithProviders(
      <TradeFormModal
        accounts={accounts}
        defaultSide="SELL"
        prefill={{ account_id: "acc-1", ticker: "005930", market: "KOSPI", name: "삼성전자" }}
        onClose={() => {}}
      />,
    );
    expect(screen.getByText("삼성전자")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "변경" })).not.toBeInTheDocument();
    expect(vi.mocked(fetchAccountPositions)).not.toHaveBeenCalled();
  });
});
