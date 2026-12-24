import { describe, expect, it } from "vitest";
import type { AlertHistoryItem } from "@/api/alerts";
import { alertHistoryLink } from "@/utils/alertHistoryLink";

const row = (over: Partial<AlertHistoryItem>): AlertHistoryItem => ({
  id: "1",
  alert_type: "REBALANCING",
  message: "m",
  created_at: "2026-12-25T00:00:00Z",
  ...over,
});

describe("alertHistoryLink", () => {
  it("저장된 푸시 종류를 우선한다 — 계획 이력은 리밸런싱 이력 탭", () => {
    const link = alertHistoryLink(
      row({ push_type: "REBALANCING_PLAN_EXPIRED", push_data: { portfolio_id: "p1" } }),
    );
    expect(link).toContain("tab=%EC%9D%B4%EB%A0%A5");
  });

  it("옛 행은 알림 유형으로 대신 해석", () => {
    expect(alertHistoryLink(row({ alert_type: "GOAL_DIVIDEND" }))).toContain("tab=");
  });

  it("전술 알림 옛 행(대문자 유형)도 소문자 푸시 종류로 연다", () => {
    expect(alertHistoryLink(row({ alert_type: "TACTICAL_REGIME" }))).not.toBeNull();
  });

  it("모르는 유형은 링크 없음", () => {
    expect(alertHistoryLink(row({ alert_type: "EXCHANGE_RATE" }))).toBeNull();
  });
});
