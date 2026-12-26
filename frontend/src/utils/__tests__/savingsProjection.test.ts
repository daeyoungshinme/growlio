import { describe, it, expect } from "vitest";
import { monthlyRate } from "@/utils/savingsProjection";

describe("monthlyRate", () => {
  it("12개월 복리가 연 수익률과 같다", () => {
    expect(Math.pow(1 + monthlyRate(7), 12) - 1).toBeCloseTo(0.07, 12);
  });

  it("0%면 0", () => {
    expect(monthlyRate(0)).toBe(0);
  });
});
