import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import DayChange from "@/components/assets/stockHoldings/DayChange";
import StockHoldingMobileCard from "@/components/assets/stockHoldings/StockHoldingMobileCard";
import StockHoldingsDesktopTable from "@/components/assets/stockHoldings/StockHoldingsDesktopTable";
import { groupPositionsByTicker } from "@/utils/portfolio";
import type { PortfolioPosition } from "@/types";

// 종목 현황 전일 대비 등락률(plans/200)

const position: PortfolioPosition = {
  ticker: "005930",
  name: "삼성전자",
  market: "KOSPI",
  qty: 10,
  avg_price: 150000,
  current_price: 186100,
  value_krw: 1861000,
  invested_krw: 1500000,
  pnl: 361000,
  pnl_pct: 24.1,
  currency: "KRW",
  account_id: "acc1",
  account_name: "한국투자",
  weight_in_stock: 100,
};
const agg = groupPositionsByTicker([position])[0]!;

describe("DayChange", () => {
  it("값이 없으면 그리지 않는다", () => {
    const { container } = render(<DayChange pct={undefined} />);
    expect(container.textContent).toBe("");
  });

  it("하락은 파랑, 0%는 회색", () => {
    const { rerender } = render(<DayChange pct={-1.43} />);
    expect(screen.getByTitle(/전일 대비/)).toHaveClass("text-blue-500");
    rerender(<DayChange pct={0} />);
    expect(screen.getByTitle(/전일 대비/)).toHaveClass("text-gray-400");
  });
});

describe("종목 현황 등락률 표시", () => {
  it("모바일 카드는 평가금액 옆에 '전일 ±%'", () => {
    render(
      <StockHoldingMobileCard
        agg={agg}
        divData={undefined}
        dayChangePct={1.05}
        divLoading={false}
        divError={false}
        expanded={false}
        onToggle={() => {}}
      />,
    );
    expect(screen.getByTitle(/전일 대비 등락률/).textContent).toBe("전일 +1.05%");
  });

  it("모바일 카드는 등락률을 못 받으면 빈칸", () => {
    render(
      <StockHoldingMobileCard
        agg={agg}
        divData={undefined}
        divLoading={false}
        divError={false}
        expanded={false}
        onToggle={() => {}}
      />,
    );
    expect(screen.queryByTitle(/전일 대비 등락률/)).toBeNull();
  });

  it("데스크톱 표는 현재가 아래에 종목 키(ticker-market)로 찾아 표시", () => {
    render(
      <StockHoldingsDesktopTable
        rows={[agg]}
        sort={{ key: "total_value_krw", dir: "desc" }}
        onSort={() => {}}
        expanded={new Set()}
        onToggle={() => {}}
        dividendMap={{}}
        dayChangeMap={{ "005930-KOSPI": -1.43 }}
        divLoading={false}
        divError={false}
      />,
    );
    expect(screen.getByTitle(/전일 대비 등락률/).textContent).toBe("전일 -1.43%");
  });
});
