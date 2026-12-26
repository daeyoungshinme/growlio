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
    ["/settings/inbox", "", "notifications:발송 이력"], // 수신함은 옛 탭 키를 잇는다(plans/268 A)
    ["/settings/notifications", "?atab=주가 알림", "notifications:주가 알림"],
    ["/settings/notifications", "?atab=시장 신호 알림", "notifications:시장 모니터링"],
  ])("%s%s → %s", (path, search, expected) => {
    expect(screenKeyFromLocation(path, search)).toBe(expected);
  });

  // plans/159 C3 — 페이지가 replace로 고칠 URL은 세지 않는다(고친 뒤 한 번만 센다)
  it.each([
    ["/settings/notifications", "?atab=모르는값", ""],
    ["/settings/notifications", "?atab=발송 이력", ""], // 수신함으로 보낸 뒤 센다
    ["/assets", "?portfolioTab=세금", ""],
    ["/assets", "?tab=계좌관리&atab=입출금·배당", ""],
    ["/invest-plan", "?tab=적립 계획", "#fx-plan"],
    ["/invest-plan", "?tab=없는탭", ""],
  ])("옛 링크·모르는 값 %s%s%s → null", (path, search, hash) => {
    expect(screenKeyFromLocation(path, search, hash)).toBeNull();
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

  it("백엔드가 받지 않는 접두사의 키는 모으지 않는다(묶음 전체 422 방지)", () => {
    trackUsage("random-key");
    trackUsage("tool:");
    expect(pendingUsageForTest()).toEqual({});
  });

  it("100개를 넘으면 나머지는 다음 전송으로 남긴다", async () => {
    vi.mocked(reportUsage).mockResolvedValue(undefined);
    for (let i = 0; i < 105; i++) trackUsage(`tool:t${i}`);
    await flushUsage();
    expect(vi.mocked(reportUsage).mock.calls[0]?.[0]).toHaveLength(100);
    expect(Object.keys(pendingUsageForTest())).toHaveLength(5);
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
