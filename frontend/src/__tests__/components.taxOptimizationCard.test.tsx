import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { TaxSummary } from "@/api/tax";

// 절세 탭 "세금 추정" 카드 — 커버리지 0%였다(plans/196)

const fetchTaxSummary = vi.fn();
const fetchOverseasPositionsTax = vi.fn();
const fetchOverseasRealized = vi.fn();

vi.mock("@/api/tax", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/tax")>()),
  fetchTaxSummary: (...a: unknown[]) => fetchTaxSummary(...a),
  fetchOverseasPositionsTax: (...a: unknown[]) => fetchOverseasPositionsTax(...a),
  fetchOverseasRealized: (...a: unknown[]) => fetchOverseasRealized(...a),
}));

vi.mock("@/components/tax/TaxPlannerSection", () => ({
  default: ({ taxRule }: { taxRule: { deduction: number; rate: number } }) => (
    <div>
      플래너 공제 {taxRule.deduction} 세율 {taxRule.rate}
    </div>
  ),
}));

import TaxOptimizationCard from "@/components/tax/TaxOptimizationCard";

const renderCard = (accountId?: string) =>
  renderWithProviders(
    <MemoryRouter>
      <TaxOptimizationCard accountId={accountId} />
    </MemoryRouter>,
  );

function summary(over: Partial<TaxSummary> = {}): TaxSummary {
  return {
    year: new Date().getFullYear(),
    dividend_income_krw: 1_000_000,
    dividend_tax_krw: 154_000,
    interest_income_krw: 0,
    interest_tax_krw: 0,
    overseas_unrealized_gain_krw: 3_000_000,
    overseas_realized_gain_krw: null,
    overseas_gain_deduction_krw: 2_500_000,
    overseas_tax_estimated_krw: 110_000,
    domestic_large_holder_warning: false,
    domestic_large_holder_name: null,
    domestic_large_holder_threshold_krw: 5_000_000_000,
    comprehensive_tax_warning: false,
    comprehensive_tax_remaining_krw: 19_000_000,
    total_estimated_tax_krw: 264_000,
    health_insurance_estimate: {
      financial_income_for_health_insurance_krw: 1_000_000,
      threshold_krw: 20_000_000,
      dependent_risk_warning: false,
      income_remaining_until_risk_krw: 19_000_000,
      estimated_monthly_premium_krw: null,
      note: "",
    },
    note: "추정치입니다",
    rates: { dividend_tax_rate_pct: 15.4, interest_tax_rate_pct: 15.4, overseas_tax_rate_pct: 22 },
    ...over,
  };
}

describe("TaxOptimizationCard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    fetchOverseasPositionsTax.mockResolvedValue([]);
    fetchOverseasRealized.mockResolvedValue({ realized_gain_krw: 0 });
  });

  it("배당세·해외 양도세·예상 납부를 보여주고 경고는 없다", async () => {
    fetchTaxSummary.mockResolvedValue(summary());
    renderCard();
    expect(await screen.findByText("예상 납부")).toBeDefined();
    expect(screen.getByText("배당소득세")).toBeDefined();
    expect(screen.getByText("추정치입니다")).toBeDefined();
    expect(screen.queryByText(/금융소득\(이자·배당\) 2,000만원/)).toBeNull();
    expect(screen.queryByText("손실수확 가능")).toBeNull();
  });

  it("이자가 있으면 '배당·이자소득세'로, 실현손익이 있으면 함께 표기", async () => {
    fetchTaxSummary.mockResolvedValue(
      summary({
        interest_income_krw: 200_000,
        interest_tax_krw: 30_800,
        overseas_realized_gain_krw: 500_000,
      }),
    );
    renderCard();
    expect(await screen.findByText("배당·이자소득세")).toBeDefined();
    expect(screen.getByText(/실현 50만원 \+/)).toBeDefined();
  });

  it("종합과세·피부양자 기준 초과는 빨간 경고 + 한도 현황 링크", async () => {
    fetchTaxSummary.mockResolvedValue(
      summary({
        comprehensive_tax_warning: true,
        health_insurance_estimate: {
          ...summary().health_insurance_estimate,
          dependent_risk_warning: true,
        },
      }),
    );
    renderCard();
    expect(await screen.findByText(/2,000만원 이상/)).toBeDefined();
    expect(screen.getByText("금융소득 종합과세 대상이 될 수 있어요.")).toBeDefined();
    expect(screen.getByText("건강보험 피부양자 자격을 잃을 수 있어요.")).toBeDefined();
    expect(screen.getByRole("link", { name: /한도 현황에서 보기/ })).toBeDefined();
  });

  it("기준에 근접하면 남은 금액으로 안내한다", async () => {
    fetchTaxSummary.mockResolvedValue(summary({ comprehensive_tax_remaining_krw: 3_000_000 }));
    renderCard();
    expect(await screen.findByText(/2,000만원 근접/)).toBeDefined();
    expect(screen.getByText("종합과세 기준까지 300만원 남았어요.")).toBeDefined();
    expect(screen.queryByRole("link", { name: /한도 현황/ })).toBeNull();
  });

  it("대주주 경고는 종목명과 기준액을 보여준다", async () => {
    fetchTaxSummary.mockResolvedValue(
      summary({ domestic_large_holder_warning: true, domestic_large_holder_name: "삼성전자" }),
    );
    renderCard();
    expect(await screen.findByText(/삼성전자 보유액이 대주주 기준/)).toBeDefined();
  });

  it("손실 종목이 있으면 배지, 플래너를 열면 세율 규칙을 넘기고 해외 종목을 그때 받는다", async () => {
    fetchTaxSummary.mockResolvedValue(summary({ overseas_unrealized_gain_krw: -1_000_000 }));
    renderCard();
    expect(await screen.findByText("손실수확 가능")).toBeDefined();
    expect(fetchOverseasPositionsTax).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /절세 플래너/ }));
    expect(await screen.findByText("플래너 공제 2500000 세율 0.22")).toBeDefined();
    expect(fetchOverseasPositionsTax).toHaveBeenCalled();
  });

  it("연도를 바꾸면 그 연도로 다시 조회한다", async () => {
    fetchTaxSummary.mockResolvedValue(summary());
    renderCard("acc-1");
    await screen.findByText("예상 납부");
    const lastYear = new Date().getFullYear() - 1;
    fireEvent.change(screen.getByLabelText("기준 연도"), { target: { value: String(lastYear) } });
    await screen.findByText(`${lastYear}년 기준`);
    expect(fetchTaxSummary).toHaveBeenLastCalledWith(lastYear, "acc-1");
  });

  it("조회 실패면 다시 시도 안내", async () => {
    fetchTaxSummary.mockRejectedValue(new Error("boom"));
    renderCard();
    expect(await screen.findByText("세금 추정을 불러오지 못했습니다.")).toBeDefined();
  });
});
