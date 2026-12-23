import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { AssetAccount } from "@/api/assets";

// 계좌별 직접 주문 모달(plans/208) — 확인 모달을 거쳐야 주문이 나가고, 화면 규칙(매도 상한·해외 지정가·절세 계좌)을 지킨다

vi.mock("@/api/assets", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/assets")>()),
  fetchStockPrice: vi.fn(),
  syncAccount: vi.fn(),
  searchStocks: vi.fn().mockResolvedValue([]),
}));

vi.mock("@/api/orders", () => ({
  placeDirectOrder: vi.fn(),
  fetchMarketStatus: vi.fn().mockResolvedValue({ kr_open: true, us_open: true }),
}));

vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));

vi.mock("@/api/rebalancing", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/rebalancing")>()),
  fetchBrokerBalance: vi.fn(),
}));

import DirectOrderModal from "@/components/assets/order/DirectOrderModal";
import { fetchStockPrice, syncAccount } from "@/api/assets";
import { fetchMarketStatus, placeDirectOrder } from "@/api/orders";
import { resetDirectOrderSessions } from "@/hooks/useDirectOrder";
import { fetchBrokerBalance } from "@/api/rebalancing";
import { toast } from "@/utils/toast";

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
    <MemoryRouter>
      <DirectOrderModal
        account={makeAccount()}
        holdings={[{ ...SAMSUNG, qty: 10 }]}
        initial={{ stock: SAMSUNG, side: "SELL" }}
        onClose={vi.fn()}
        {...props}
      />
    </MemoryRouter>,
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
    resetDirectOrderSessions();
    vi.mocked(fetchStockPrice).mockResolvedValue({
      price_krw: 70000,
      price_usd: null,
      usd_rate: 1400,
    });
    vi.mocked(fetchMarketStatus).mockResolvedValue({ kr_open: true, us_open: true });
    vi.mocked(placeDirectOrder).mockResolvedValue(RESULT);
    vi.mocked(fetchBrokerBalance).mockResolvedValue({
      account_id: "acc-1",
      account_name: "KIS 일반",
      is_mock: false,
      positions: [],
      deposit_krw: 2_000_000,
      orderable_krw: 1_000_000,
      deposit_usd: 500,
    });
  });

  it("매수는 주문가능 금액과 최대 수량을 보이고 '최대'로 수량을 채운다 (plans/212 D1)", async () => {
    renderModal({ initial: { stock: SAMSUNG, side: "BUY" } });

    // 시장가 70,000원 × 1.02 여유 → 1,000,000원으로 14주
    expect(await screen.findByText(/최대 약 14주/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "최대" }));
    expect(screen.getByLabelText("수량 (주)")).toHaveValue(14);
  });

  it("매도는 잔고를 조회하지 않는다", async () => {
    renderModal();
    await screen.findByText(/보유 10주/);
    expect(fetchBrokerBalance).not.toHaveBeenCalled();
  });

  it("매도는 평단가를 원화로 보이고, 매수로 바꾸면 숨긴다", () => {
    renderModal({ holdings: [{ ...SAMSUNG, qty: 10, avgPrice: 65000, avgPriceUsd: null }] });
    expect(screen.getByText(/평단가 65,000원 · 보유 10주/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "매수" }));
    expect(screen.queryByText(/평단가/)).not.toBeInTheDocument();
  });

  it("해외 매도의 평단가는 달러로, 달러 값이 없으면 원화로 보인다", () => {
    const initial = { stock: AAPL, side: "SELL" as const };
    const { unmount } = renderModal({
      holdings: [{ ...AAPL, qty: 3, avgPrice: 252280, avgPriceUsd: 180.2 }],
      initial,
    });
    expect(screen.getByText(/평단가 \$180\.20/)).toBeInTheDocument();
    unmount();

    renderModal({ holdings: [{ ...AAPL, qty: 3, avgPrice: 252280 }], initial });
    expect(screen.getByText(/평단가 252,280원/)).toBeInTheDocument();
  });

  it("평단가를 모르면 표시하지 않는다", () => {
    renderModal({ holdings: [{ ...SAMSUNG, qty: 10, avgPrice: 0 }] });
    expect(screen.getByText(/보유 10주/)).toBeInTheDocument();
    expect(screen.queryByText(/평단가/)).not.toBeInTheDocument();
  });

  it("이 서버가 부르지 않는 계좌(운영의 키움)는 잔고를 조회하지 않고 안내만 한다", async () => {
    renderModal({
      account: makeAccount({ sync_paused: true } as Partial<AssetAccount>),
      initial: { stock: SAMSUNG, side: "BUY" },
    });
    expect(
      await screen.findByText("주문가능 금액은 이 서버에서 조회하지 않아요"),
    ).toBeInTheDocument();
    expect(fetchBrokerBalance).not.toHaveBeenCalled();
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

  it("국내 지정가가 가격제한폭 밖이면 주문을 막는다 — 자릿수 실수 (plans/247)", async () => {
    renderModal();
    await screen.findByText(/현재가 70,000원/);
    fireEvent.click(screen.getByRole("button", { name: "지정가" }));
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("지정가 (원)"), { target: { value: "700000" } });
    expect(screen.getByText(/지정가가 현재가보다 10.0배 높습니다/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("가격제한폭(±30%)을 벗어나");
    expect(screen.queryByText(/매도합니다/)).not.toBeInTheDocument();
    expect(placeDirectOrder).not.toHaveBeenCalled();
  });

  it("현재가와 10% 넘게 다른 지정가는 경고를 확인 창에도 보이고 주문은 낼 수 있다", async () => {
    renderModal();
    await screen.findByText(/현재가 70,000원/);
    fireEvent.click(screen.getByRole("button", { name: "지정가" }));
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("지정가 (원)"), { target: { value: "84000" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));

    expect(
      await screen.findByText(/매도합니다\..*지정가가 현재가보다 20% 높습니다/),
    ).toBeInTheDocument();
    clickConfirm("매도 주문");
    await waitFor(() => expect(placeDirectOrder).toHaveBeenCalledTimes(1));
    expect(vi.mocked(placeDirectOrder).mock.calls[0]![0].order.limit_price).toBe(84000);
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
        data: {
          detail: "이미 접수된 주문입니다. 실행 이력에서 결과를 확인해주세요.",
          code: "ORDER_ALREADY_ACCEPTED",
        },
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
  it("코드 없는 409(운영 서버 키움 차단)는 주문이 안 나간 것이라 다시 낼 수 있다", async () => {
    vi.mocked(placeDirectOrder).mockRejectedValue({
      response: { status: 409, data: { detail: "이 서버에서는 키움 주문을 하지 않아요" } },
    });
    renderModal();
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));
    clickConfirm("매도 주문");

    expect(await screen.findByRole("alert")).toHaveTextContent("키움 주문");
    expect(screen.getByRole("button", { name: "매도 주문" })).toBeEnabled();
  });

  it("접수 불명은 창을 닫았다 열어도 같은 키로 막혀 있고, 확인하면 새 키로 풀린다", async () => {
    vi.mocked(placeDirectOrder).mockRejectedValueOnce({ response: { status: 503 } });
    const first = renderModal();
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));
    clickConfirm("매도 주문");
    expect(await screen.findByRole("alert")).toHaveTextContent("접수 여부를 확인하지 못했습니다");
    first.unmount();

    renderModal();
    expect(screen.getByRole("alert")).toHaveTextContent("접수 여부를 확인하지 못했습니다");
    expect(screen.getByRole("button", { name: "매도 주문" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /확인했어요/ }));
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));
    clickConfirm("매도 주문");
    await waitFor(() => expect(placeDirectOrder).toHaveBeenCalledTimes(2));
    const [k1, k2] = vi.mocked(placeDirectOrder).mock.calls.map((c) => c[0].idempotency_key);
    expect(k1).not.toBe(k2);
  });

  it("매도 접수 뒤 새 주문은 접수된 수량을 뺀 보유로 막는다", async () => {
    renderModal();
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));
    clickConfirm("매도 주문");
    expect(await screen.findByText("1건 성공")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "새 주문" }));
    expect(screen.getByText(/방금 매도 접수 3주 제외/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "전량" }));
    expect(screen.getByLabelText("수량 (주)")).toHaveValue(7);
  });

  it("소수 보유의 전량은 정수로 내린다", () => {
    renderModal({ holdings: [{ ...SAMSUNG, qty: 2.5 }] });
    fireEvent.click(screen.getByRole("button", { name: "전량" }));
    expect(screen.getByLabelText("수량 (주)")).toHaveValue(2);
  });

  it("결과 화면의 계좌 갱신은 동기화하고, 운영 서버의 키움 계좌는 안내만 한다", async () => {
    vi.mocked(syncAccount).mockResolvedValue(undefined);
    const { unmount } = renderModal();
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));
    clickConfirm("매도 주문");
    fireEvent.click(await screen.findByRole("button", { name: "지금 계좌 갱신" }));
    await waitFor(() => expect(syncAccount).toHaveBeenCalledWith("acc-1"));
    expect(screen.getByRole("link", { name: "리밸런싱 › 이력" })).toHaveAttribute(
      "href",
      "/rebalancing?rtab=%EC%9D%B4%EB%A0%A5",
    );
    unmount();

    vi.mocked(syncAccount).mockClear();
    renderModal({
      account: makeAccount({
        asset_type: "STOCK_KIWOOM",
        data_source: "KIWOOM_API",
        sync_paused: true,
      }),
    });
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "매도 주문" }));
    clickConfirm("매도 주문");
    fireEvent.click(await screen.findByRole("button", { name: "지금 계좌 갱신" }));
    expect(syncAccount).not.toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith(expect.stringContaining("키움"));
  });

  it("현재가를 못 받으면 실패를 알리고 다시 시도할 수 있다", async () => {
    vi.mocked(fetchStockPrice).mockRejectedValue(new Error("down"));
    renderModal();
    expect(await screen.findByText(/불러오지 못함/)).toBeInTheDocument();
    expect(screen.getByText(/지정가를 직접 입력해/)).toBeInTheDocument();
    vi.mocked(fetchStockPrice).mockResolvedValue({
      price_krw: 70000,
      price_usd: null,
      usd_rate: 1400,
    });
    fireEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText(/70,000원/)).toBeInTheDocument();
  });

  it("실계좌 해외 시장가는 지정가 변환을 알리고 확인 문구에 예상 금액을 넣는다", async () => {
    vi.mocked(fetchStockPrice).mockResolvedValue({
      price_krw: 280000,
      price_usd: 200,
      usd_rate: 1400,
    });
    renderModal({ holdings: [], initial: { stock: AAPL, side: "BUY" } });
    await screen.findByLabelText("지정가 (USD)");
    fireEvent.click(screen.getByRole("button", { name: "시장가" }));
    expect(screen.getByText(/현재가보다 2% 높은 지정가로 주문돼요/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("수량 (주)"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "매수 주문" }));
    expect(
      await screen.findByText(/시장가\(현재가 \+2% 지정가\)로 매수합니다\. 예상 금액은 약/),
    ).toBeInTheDocument();
  });
});
