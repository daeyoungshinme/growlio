import { describe, expect, it } from "vitest";
import {
  annualReportYears,
  defaultAnnualReportYear,
  monthLabel,
  signedKrw,
} from "@/utils/annualReport";

describe("annualReport utils", () => {
  it("올해부터 과거 연도 목록", () => {
    expect(annualReportYears(new Date(2026, 11, 24))).toEqual([2026, 2025, 2024, 2023, 2022]);
  });

  it("1~2월엔 지난해를 기본으로", () => {
    expect(defaultAnnualReportYear(new Date(2027, 0, 5))).toBe(2026);
    expect(defaultAnnualReportYear(new Date(2027, 1, 28))).toBe(2026);
    expect(defaultAnnualReportYear(new Date(2027, 2, 1))).toBe(2027);
  });

  it("월 이름과 부호 금액", () => {
    expect(monthLabel("2026-03")).toBe("2026년 3월");
    expect(signedKrw(50_000)).toBe("+5만원");
    expect(signedKrw(-50_000)).toBe("-5만원");
    expect(signedKrw(0)).toBe("0원");
  });
});
