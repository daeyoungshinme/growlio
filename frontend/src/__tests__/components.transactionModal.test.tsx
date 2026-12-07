import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";

// 계좌관리 입출금 모달 — 배당은 종목코드+이름을 보내고, 다른 유형은 종목을 보내지 않는다(plans/186·195)

vi.mock("@/api/transactions", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/transactions")>()),
  fetchAllTransactions: vi.fn().mockResolvedValue([]),
  createTransaction: vi.fn().mockResolvedValue({}),
  updateTransaction: vi.fn().mockResolvedValue({}),
  deleteTransaction: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("@/api/assets", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/assets")>()),
  fetchAccountPositions: vi.fn().mockResolvedValue({
    positions: [{ ticker: "005930", name: "삼성전자", qty: 10 }],
  }),
  fetchExchangeRate: vi.fn().mockResolvedValue({ usd_krw: 1350 }),
  searchStocks: vi.fn().mockResolvedValue([]),
}));

vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));

import TransactionModal from "@/components/assets/TransactionModal";
import { createTransaction } from "@/api/transactions";

function renderModal() {
  return renderWithProviders(
    <TransactionModal accountId="acc-1" accountName="KIS 연금" onClose={vi.fn()} />,
  );
}

describe("TransactionModal", () => {
  beforeEach(() => vi.clearAllMocks());

  it("배당은 보유 종목의 코드와 이름을 함께 보낸다", async () => {
    renderModal();
    fireEvent.click(screen.getByRole("button", { name: "배당" }));
    fireEvent.change(screen.getByPlaceholderText("예: 500000"), { target: { value: "12000" } });
    const select = await screen.findByRole("combobox", { name: "종목 (선택)" });
    await screen.findByRole("option", { name: "삼성전자" });
    fireEvent.change(select, { target: { value: "005930" } });
    fireEvent.click(screen.getByRole("button", { name: "내역 추가" }));

    await waitFor(() => expect(createTransaction).toHaveBeenCalled());
    const payload = vi.mocked(createTransaction).mock.calls[0]![0];
    expect(payload).toMatchObject({
      account_id: "acc-1",
      transaction_type: "DIVIDEND",
      amount: 12000,
      ticker: "005930",
      ticker_name: "삼성전자",
    });
  });

  it("입금에는 종목을 보내지 않는다", async () => {
    renderModal();
    fireEvent.change(screen.getByPlaceholderText("예: 500000"), { target: { value: "500000" } });
    fireEvent.click(screen.getByRole("button", { name: "내역 추가" }));

    await waitFor(() => expect(createTransaction).toHaveBeenCalled());
    const payload = vi.mocked(createTransaction).mock.calls[0]![0];
    expect(payload.transaction_type).toBe("DEPOSIT");
    expect(payload.ticker).toBeUndefined();
    expect(payload.ticker_name).toBeUndefined();
  });

  it("금액이 없으면 저장하지 않고 안내한다", async () => {
    renderModal();
    fireEvent.click(screen.getByRole("button", { name: "내역 추가" }));
    await waitFor(() => expect(createTransaction).not.toHaveBeenCalled());
    expect(screen.getByRole("alert")).toBeDefined();
  });
});
