import { describe, it, expect, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import StockHoldingsTable from "@/components/assets/StockHoldingsTable";
import type { PortfolioPosition } from "@/types";

// 보유 종목 표의 주문 버튼(plans/208) — 주문 가능한 계좌 하나를 골랐을 때(orderActions)만 보인다

const POSITION: PortfolioPosition = {
  ticker: "005930",
  name: "삼성전자",
  market: "KOSPI",
  qty: 10,
  avg_price: 60000,
  current_price: 70000,
  value_krw: 700000,
  invested_krw: 600000,
  pnl: 100000,
  pnl_pct: 16.7,
  currency: "KRW",
  account_id: "acc-1",
  account_name: "KIS 일반",
  weight_in_stock: 100,
};

function renderTable(orderActions?: Parameters<typeof StockHoldingsTable>[0]["orderActions"]) {
  return renderWithProviders(
    <StockHoldingsTable
      positions={[POSITION]}
      dividendMap={{}}
      divLoading={false}
      divError={false}
      orderActions={orderActions}
    />,
  );
}

describe("StockHoldingsTable 주문 버튼", () => {
  it("orderActions가 없으면(전체 계좌·주문 불가 계좌) 버튼을 그리지 않는다", () => {
    renderTable();
    expect(screen.queryByRole("button", { name: "종목 매수" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "삼성전자 매도" })).not.toBeInTheDocument();
  });

  it("종목 매수·행 매도 버튼이 콜백을 부른다", () => {
    const onOrder = vi.fn();
    const onNewBuy = vi.fn();
    renderTable({ onOrder, onNewBuy });

    fireEvent.click(screen.getByRole("button", { name: "종목 매수" }));
    expect(onNewBuy).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getAllByRole("button", { name: "삼성전자 매도" })[0]!);
    expect(onOrder).toHaveBeenCalledWith(
      expect.objectContaining({ ticker: "005930", market: "KOSPI" }),
      "SELL",
    );
  });
});
