import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import TransactionTickerField from "@/components/assets/TransactionTickerField";
import type { StockSuggestion } from "@/api/assets";

// 배당 종목 입력 — 종목코드를 저장하고 이름은 표시용으로 따로 보낸다(plans/186). 커버리지 2%였다(plans/195)

const HOLDINGS = [
  { ticker: "005930", name: "삼성전자", qty: 10 },
  { ticker: "000660", name: "SK하이닉스", qty: 3 },
];

function renderField(overrides: Partial<Parameters<typeof TransactionTickerField>[0]> = {}) {
  const props = {
    set: vi.fn(),
    ticker: "",
    accountPositions: HOLDINGS,
    tickerDirect: false,
    setTickerDirect: vi.fn(),
    tickerQuery: "",
    tickerSuggestions: [] as StockSuggestion[],
    tickerSearchLoading: false,
    showTickerSuggestions: false,
    setShowTickerSuggestions: vi.fn(),
    clearTickerSuggestions: vi.fn(),
    onTickerQueryChange: vi.fn(),
    ...overrides,
  };
  render(<TransactionTickerField {...props} />);
  return props;
}

describe("TransactionTickerField", () => {
  it("보유 종목 선택은 코드와 이름을 함께 넣는다", () => {
    const p = renderField();
    fireEvent.change(screen.getByLabelText("종목 (선택)"), { target: { value: "000660" } });
    expect(p.set).toHaveBeenCalledWith("ticker", "000660");
    expect(p.set).toHaveBeenCalledWith("ticker_name", "SK하이닉스");
  });

  it("'직접 입력'을 고르면 검색 모드로 바꾸고 값을 비운다", () => {
    const p = renderField();
    fireEvent.change(screen.getByLabelText("종목 (선택)"), { target: { value: "__direct__" } });
    expect(p.setTickerDirect).toHaveBeenCalledWith(true);
    expect(p.set).toHaveBeenCalledWith("ticker", "");
    expect(p.set).toHaveBeenCalledWith("ticker_name", "");
  });

  it("검색 결과를 고르면 코드를 저장하고 이름은 표시용으로 둔다", () => {
    const suggestion = { ticker: "AAPL", name: "애플", market: "NASDAQ" } as StockSuggestion;
    const p = renderField({
      tickerDirect: true,
      tickerQuery: "애플",
      tickerSuggestions: [suggestion],
      showTickerSuggestions: true,
    });
    fireEvent.mouseDown(screen.getByRole("option", { name: /애플/ }));
    expect(p.onTickerQueryChange).toHaveBeenCalledWith("애플");
    expect(p.set).toHaveBeenCalledWith("ticker", "AAPL");
    expect(p.set).toHaveBeenCalledWith("ticker_name", "애플");
    expect(p.clearTickerSuggestions).toHaveBeenCalled();
    expect(p.setShowTickerSuggestions).toHaveBeenCalledWith(false);
  });

  it("검색 결과는 키보드(Enter)로도 고른다", () => {
    const suggestion = { ticker: "SCHD", name: "SCHD", market: "AMEX" } as StockSuggestion;
    const p = renderField({
      accountPositions: [],
      tickerSuggestions: [suggestion],
      showTickerSuggestions: true,
    });
    fireEvent.keyDown(screen.getByRole("option"), { key: "Enter" });
    expect(p.set).toHaveBeenCalledWith("ticker", "SCHD");
  });

  it("검색 입력·로딩 표시, 보유 종목이 있으면 '← 목록'으로 돌아간다", () => {
    const p = renderField({ tickerDirect: true, tickerSearchLoading: true });
    fireEvent.change(screen.getByPlaceholderText("종목명 또는 코드 검색"), {
      target: { value: "삼성" },
    });
    expect(p.onTickerQueryChange).toHaveBeenCalledWith("삼성");
    expect(screen.getByText("검색 중...")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "← 목록" }));
    expect(p.setTickerDirect).toHaveBeenCalledWith(false);
  });

  it("보유 종목 참고에서 고르면 코드·이름을 넣고 목록 모드로 돌아간다", () => {
    const p = renderField({ tickerDirect: true });
    fireEvent.click(screen.getAllByRole("button", { name: "SK하이닉스" })[0]!);
    expect(p.set).toHaveBeenCalledWith("ticker", "000660");
    expect(p.set).toHaveBeenCalledWith("ticker_name", "SK하이닉스");
    expect(p.setTickerDirect).toHaveBeenCalledWith(false);
  });

  it("보유 종목 참고는 5개까지 보이고 나머지는 'N개 더 보기'", () => {
    const many = Array.from({ length: 7 }, (_, i) => ({
      ticker: `T${i}`,
      name: `종목${i}`,
      qty: i,
    }));
    renderField({ accountPositions: many });
    expect(screen.queryAllByRole("button", { name: "종목6" })).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "2개 더 보기" }));
    expect(screen.getAllByRole("button", { name: "종목6" }).length).toBeGreaterThan(0);
  });
});
