import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { AssetAccount } from "@/api/assets";

// 계좌별 직접 주문 모달(plans/208) — 확인 모달을 거쳐야 주문이 나가고, 화면 규칙(매도 상한·해외 지정가·절세 계좌)을 지킨다

vi.mock("@/api/assets", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/assets")>()),
  fetchStockPrice: vi.fn(),
  searchStocks: vi.fn().mockResolvedValue([]),
}));

vi.mock("@/api/orders", () => ({
  placeDirectOrder: vi.fn(),
  fetchMarketStatus: vi.fn().mockResolvedValue({ kr_open: true, us_open: true }),
}));

vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));

import DirectOrderModal from "@/components/assets/order/DirectOrderModal";
import { fetchStockPrice } from "@/api/assets";
import { fetchMarketStatus, placeDirectOrder } from "@/api/orders";

function makeAccount(overrides: Partial<AssetAccount> = {}): AssetAccount {
  return {
    id: "acc-1",
    name: "KIS 일반",
    asset_type: "STOCK_KIS",
    data_source: "KIS_API",
    is_mock_mode: false,
    tax_type: "GENERAL",
    ...overrides,
  } as AssetAccount;
}

const SAMSUNG = { ticker: "005930", name: "삼성전자", market: "KOSPI" };
const AAPL = { ticker: "AAPL", name: "Apple", market: "NASDAQ" };

const RESULT = [
  {
    account_id: "acc-1",
    account_name: "KIS 일반",
    is_mock: false,
    orders: [
      {
        ticker: "005930",
        name: "삼성전자",
        market: "KOSPI",
        side: "SELL" as const,
        quantity: 3,
        status: "SUCCESS" as const,
        order_no: "123",
        error_msg: null,
      },
    ],
    success_count: 1,
    fail_count: 0,
    executed_at: "2026-12-08T01:00:00Z",
  },
];

function renderModal(props: Partial<Parameters<typeof DirectOrderModal>[0]> = {}) {
  return renderWithProviders(
    <DirectOrderModal
      account={makeAccount()}
      holdings={[{ ...SAMSUNG, qty: 10 }]}
      initial={{ stock: SAMSUNG, side: "SELL" }}
      onClose={vi.fn()}
      {...props}
    />,
  );
}

/** 폼 제출 버튼과 확인 모달 버튼은 이름이 같다 — 마지막 것이 확인 모달 쪽 */
function clickConfirm(label: string) {
  const buttons = screen.getAllByRole("button", { name: label });
  fireEvent.click(buttons[buttons.length - 1]!);
}

describe("DirectOrderModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(fetchStockPrice).mockResolvedValue({
      price_krw: 70000,
      price_usd: null,
      usd_rate: 1400,
    });
    vi.mocked(fetchMarketStatus).mockResolvedValue({ kr_open: true, us_open: true });
    vi.mocked(placeDirectOrder).mockResolvedValue(RESULT);
  });

  it("확인 모달을 거친 뒤에만 주문을 보낸다", async () => {
    renderModal();
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));

    expect(await screen.findByText(/삼성전자 3주를 시장가로 매도합니다/)).toBeInTheDocument();
    expect(placeDirectOrder).not.toHaveBeenCalled();

    clickConfirm("매도 주문");
    await waitFor(() => expect(placeDirectOrder).toHaveBeenCalledTimes(1));
    const body = vi.mocked(placeDirectOrder).mock.calls[0]![0];
    expect(body.account_id).toBe("acc-1");
    expect(body.idempotency_key).toBeTruthy();
    expect(body.order).toMatchObject({
      ticker: "005930",
      market: "KOSPI",
      side: "SELL",
      quantity: 3,
      order_type: "MARKET",
      limit_price: null,
    });
    expect(await screen.findByText("1건 성공")).toBeInTheDocument();
  });

  it("보유 수량보다 많이 팔 수 없다", async () => {
    renderModal();
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "11" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("보유 수량(10주)");
    expect(screen.queryByText(/매도합니다/)).not.toBeInTheDocument();
  });

  it("전량 버튼은 보유 수량을 채운다", () => {
    renderModal();
    fireEvent.click(screen.getByRole("button", { name: "전량" }));
    expect(screen.getByLabelText("수량 (주)")).toHaveValue(10);
  });

  it("해외 종목은 지정가가 기본이고 현재가(USD)로 채운다", async () => {
    vi.mocked(fetchStockPrice).mockResolvedValue({
      price_krw: 280000,
      price_usd: 200.456,
      usd_rate: 1400,
    });
    renderModal({ holdings: [], initial: { stock: AAPL, side: "BUY" } });

    const priceInput = await screen.findByLabelText("지정가 (USD)");
    await waitFor(() => expect(priceInput).toHaveValue(200.46));
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "매수 주문" }));
    clickConfirm("매수 주문");

    await waitFor(() => expect(placeDirectOrder).toHaveBeenCalled());
    expect(vi.mocked(placeDirectOrder).mock.calls[0]![0].order).toMatchObject({
      side: "BUY",
      order_type: "LIMIT",
      limit_price: 200.46,
    });
  });

  it("ISA·연금 계좌의 해외 매수는 막는다", async () => {
    renderModal({
      account: makeAccount({ tax_type: "ISA" }),
      holdings: [],
      initial: { stock: AAPL, side: "BUY" },
    });
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "매수 주문" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("ISA·연금 계좌는 해외");
    expect(placeDirectOrder).not.toHaveBeenCalled();
  });

  it("장 밖이면 경고만 보이고 주문은 막지 않는다", async () => {
    vi.mocked(fetchMarketStatus).mockResolvedValue({ kr_open: false, us_open: true });
    renderModal();
    expect(await screen.findByText(/국내 정규장 시간이 아닙니다/)).toBeInTheDocument();
  });

  it("모의 배지는 is_mock_mode만이 아니라 모의투자 가능한 증권사인지까지 본다", () => {
    renderModal({ account: makeAccount({ asset_type: "STOCK_MERITZ", is_mock_mode: true }) });
    expect(screen.getByText("실계좌")).toBeInTheDocument();
  });

  it("이미 접수된 주문(409)이면 다시 누를 수 없다", async () => {
    vi.mocked(placeDirectOrder).mockRejectedValue({
      response: {
        status: 409,
        data: { detail: "이미 접수된 주문입니다. 실행 이력에서 결과를 확인해주세요." },
      },
    });
    renderModal();
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));
    clickConfirm("매도 주문");

    expect(await screen.findByRole("alert")).toHaveTextContent("이미 접수된 주문");
    expect(screen.getByRole("button", { name: "매도 주문" })).toBeDisabled();
  });

  it("검증 거절(4xx) 뒤 다시 낼 때는 새 멱등 키를 쓴다", async () => {
    vi.mocked(placeDirectOrder)
      .mockRejectedValueOnce({ response: { status: 400, data: { detail: "잘못된 요청" } } })
      .mockResolvedValueOnce(RESULT);
    renderModal();
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));
    clickConfirm("매도 주문");
    expect(await screen.findByRole("alert")).toHaveTextContent("잘못된 요청");

    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));
    clickConfirm("매도 주문");
    await waitFor(() => expect(placeDirectOrder).toHaveBeenCalledTimes(2));
    const [first, second] = vi.mocked(placeDirectOrder).mock.calls.map((c) => c[0].idempotency_key);
    expect(first).not.toBe(second);
  });
});
