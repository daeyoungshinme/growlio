import { describe, it, expect, vi } from "vitest";
import { screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import AccountHistoryTab from "@/components/assets/AccountHistoryTab";
import { renderWithProviders } from "@/test/renderWithProviders";

vi.mock("../components/assets/TransactionHistoryTab", () => ({ default: () => <p>현금</p> }));
vi.mock("../components/assets/PeriodPurchasesTab", () => ({
  default: ({ side }: { side: string }) => <p>매매 {side}</p>,
}));

const renderAt = (url: string) =>
  renderWithProviders(
    <MemoryRouter initialEntries={[url]}>
      <AccountHistoryTab accounts={[]} />
    </MemoryRouter>,
  );

describe("AccountHistoryTab", () => {
  it("매수·매도 칸이 각각의 내역을 연다", async () => {
    renderAt("/assets");
    expect(screen.getByText("현금")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "매수 내역" }));
    expect(await screen.findByText("매매 BUY")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "매도 내역" }));
    expect(await screen.findByText("매매 SELL")).toBeInTheDocument();
  });

  it("?history=매도 내역 링크로 바로 열린다", async () => {
    renderAt("/assets?history=매도 내역");
    expect(await screen.findByText("매매 SELL")).toBeInTheDocument();
  });
});
