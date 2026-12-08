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

type TableProps = Parameters<typeof StockHoldingsTable>[0];

function renderTable(
  orderActions?: TableProps["orderActions"],
  orderHint?: TableProps["orderHint"],
) {
  return renderWithProviders(
    <StockHoldingsTable
      positions={[POSITION]}
      dividendMap={{}}
      divLoading={false}
      divError={false}
      orderActions={orderActions}
      orderHint={orderHint}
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

  it("주문할 수 없는 시장(도쿄 등) 행엔 버튼 대신 안내를 보인다", () => {
    renderWithProviders(
      <StockHoldingsTable
        positions={[{ ...POSITION, ticker: "7203", name: "Toyota", market: "TSE" }]}
        dividendMap={{}}
        divLoading={false}
        divError={false}
        orderActions={{ onOrder: vi.fn(), onNewBuy: vi.fn() }}
      />,
    );
    expect(screen.queryByRole("button", { name: "Toyota 매수" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Toyota 매도" })).not.toBeInTheDocument();
    expect(screen.getAllByText(/주문 불가|주문할 수 없어요/).length).toBeGreaterThan(0);
  });

  it("버튼이 없을 땐 안내 문구를 보인다(전체 계좌 보기)", () => {
    renderTable(undefined, "계좌를 선택하면 매수·매도할 수 있어요");
    expect(screen.getByText("계좌를 선택하면 매수·매도할 수 있어요")).toBeInTheDocument();
  });

  it("버튼이 있으면 안내 대신 모바일 펼침 안내만 보인다", () => {
    renderTable({ onOrder: vi.fn(), onNewBuy: vi.fn() }, "계좌를 선택하면 매수·매도할 수 있어요");
    expect(screen.queryByText("계좌를 선택하면 매수·매도할 수 있어요")).not.toBeInTheDocument();
    expect(screen.getByText("종목을 누르면 매수·매도할 수 있어요")).toBeInTheDocument();
  });
});
