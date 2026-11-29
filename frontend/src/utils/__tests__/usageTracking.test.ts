import { describe, it, expect, vi, beforeEach } from "vitest";
import {
  flushUsage,
  pendingUsageForTest,
  resetUsageForTest,
  screenKeyFromLocation,
  trackUsage,
} from "@/utils/usageTracking";
import { reportUsage } from "@/api/usage";

vi.mock("@/api/usage", () => ({ reportUsage: vi.fn() }));

describe("screenKeyFromLocation", () => {
  it.each([
    ["/dashboard", "", "home"],
    ["/assets", "", "assets:투자현황:종목 현황"],
    ["/assets", "?tab=투자현황&portfolioTab=배당", "assets:투자현황:배당"],
    ["/assets", "?tab=계좌관리&atab=내역&history=현금 흐름", "assets:계좌관리:내역"],
    ["/invest-plan", "", "plan:적립 계획"],
    ["/invest-plan", "?tab=절세&taxTab=세금 추정", "plan:절세:세금 추정"],
    ["/rebalancing", "", "rebalancing:진단"],
    ["/rebalancing", "?rtab=목표 조정&gmode=전술&portfolioId=abc", "rebalancing:목표 조정:전술"],
    ["/rebalancing", "?rtab=추천", "rebalancing:목표 조정:추천"], // 옛 링크
    ["/settings", "", "settings"],
    ["/settings/notifications", "?atab=발송 이력", "notifications:발송 이력"],
    ["/settings/notifications", "?atab=모르는값", "notifications:환율 알림"],
  ])("%s%s → %s", (path, search, expected) => {
    expect(screenKeyFromLocation(path, search)).toBe(expected);
  });

  it("알 수 없는 경로는 세지 않는다", () => {
    expect(screenKeyFromLocation("/login", "")).toBeNull();
  });
});

describe("trackUsage / flushUsage", () => {
  beforeEach(() => {
    resetUsageForTest();
    vi.mocked(reportUsage).mockReset();
  });

  it("같은 키는 합쳐 한 번에 보내고 비운다", async () => {
    vi.mocked(reportUsage).mockResolvedValue(undefined);
    trackUsage("home");
    trackUsage("home");
    trackUsage("tool:백테스트");
    await flushUsage();
    expect(reportUsage).toHaveBeenCalledWith([
      { screen: "home", count: 2 },
      { screen: "tool:백테스트", count: 1 },
    ]);
    expect(pendingUsageForTest()).toEqual({});
  });

  it("허용 안 된 문자는 바꾸고 60자로 자른다", () => {
    trackUsage("tool:<x>");
    trackUsage(`tool:${"가".repeat(80)}`);
    const keys = Object.keys(pendingUsageForTest());
    expect(keys).toContain("tool:_x_");
    expect(keys.every((k) => k.length <= 60)).toBe(true);
  });

  it("보낼 게 없으면 요청하지 않고, 전송 실패는 삼킨다", async () => {
    await flushUsage();
    expect(reportUsage).not.toHaveBeenCalled();
    vi.mocked(reportUsage).mockRejectedValue(new Error("offline"));
    trackUsage("home");
    await expect(flushUsage()).resolves.toBeUndefined();
    expect(pendingUsageForTest()).toEqual({});
  });
});
