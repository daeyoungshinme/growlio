import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { renderWithProviders } from "@/test/renderWithProviders";
import RecentTransactionsCard from "@/components/dashboard/RecentTransactionsCard";
import { fetchTransactions, type Transaction } from "@/api/transactions";

vi.mock("@/api/transactions", () => ({ fetchTransactions: vi.fn() }));

const tx = (over: Partial<Transaction>): Transaction => ({
  id: "t1",
  account_id: null,
  transaction_type: "DEPOSIT",
  amount: 500_000,
  fee: null,
  transaction_date: "2026-11-25",
  ticker: null,
  notes: null,
  created_at: "2026-11-25T00:00:00Z",
  ...over,
});

function renderCard() {
  return renderWithProviders(
    <MemoryRouter>
      <RecentTransactionsCard />
    </MemoryRouter>,
  );
}

describe("RecentTransactionsCard", () => {
  beforeEach(() => vi.clearAllMocks());

  it("최근 3건만 요청하고 내역 탭 링크를 둔다", async () => {
    vi.mocked(fetchTransactions).mockResolvedValue([
      tx({ id: "a" }),
      tx({ id: "b", transaction_type: "DIVIDEND", ticker: "SCHD", amount: 12_000 }),
    ]);
    renderCard();
    expect(await screen.findByText("SCHD")).toBeInTheDocument();
    expect(fetchTransactions).toHaveBeenCalledWith({ limit: 3 });
    expect(screen.getByText("입금")).toBeInTheDocument();
    expect(screen.getByText("배당")).toBeInTheDocument();
    const href = screen.getByRole("link", { name: /내역 전체/ }).getAttribute("href") ?? "";
    expect(decodeURIComponent(href)).toBe("/assets?tab=계좌관리&atab=내역&history=현금 흐름");
  });

  it("배당은 종목코드 대신 종목명을 보인다", async () => {
    vi.mocked(fetchTransactions).mockResolvedValue([
      tx({
        id: "c",
        transaction_type: "DIVIDEND",
        ticker: "402970",
        ticker_name: "ACE 미국배당다우존스",
        amount: 7_344,
      }),
    ]);
    renderCard();
    expect(await screen.findByText("ACE 미국배당다우존스")).toBeInTheDocument();
    expect(screen.queryByText("402970")).not.toBeInTheDocument();
  });

  it("달러로 들어온 거래는 달러로, 원화 거래는 원화로 보인다", async () => {
    vi.mocked(fetchTransactions).mockResolvedValue([
      tx({
        id: "usd",
        transaction_type: "DIVIDEND",
        ticker: "SCHD",
        amount: 17_276,
        amount_usd: 12.34,
      }),
      tx({ id: "krw", transaction_type: "DIVIDEND", ticker: "005930", amount: 7_344 }),
    ]);
    renderCard();
    expect(await screen.findByText("$12.34")).toBeInTheDocument();
    expect(screen.queryByText(/만원/)).not.toBeInTheDocument();
    expect(screen.getByText("7,344원")).toBeInTheDocument();
  });

  it("기록이 없으면 기록을 권하는 문구", async () => {
    vi.mocked(fetchTransactions).mockResolvedValue([]);
    renderCard();
    expect(await screen.findByText(/아직 기록한 입금·배당이 없어요/)).toBeInTheDocument();
  });

  it("조회 실패는 빈 상태가 아니라 실패 문구", async () => {
    vi.mocked(fetchTransactions).mockRejectedValue(new Error("x"));
    renderCard();
    expect(await screen.findByText("입출금 내역을 불러오지 못했어요.")).toBeInTheDocument();
  });
});
