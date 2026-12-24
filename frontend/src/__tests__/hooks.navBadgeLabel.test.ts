import { describe, it, expect } from "vitest";
import { alertUnreadLabel, navBadgeLabel, type NavBadges } from "@/hooks/useNavBadges";

const NONE: NavBadges = {
  rebalancingNeedsCount: 0,
  challengeNeedsAttention: false,
  alertsUnreadCount: 0,
};

describe("navBadgeLabel — 알림 수신함 점 (plans/261 D)", () => {
  it("새 알림이 있으면 설정 탭에 점", () => {
    expect(navBadgeLabel("/settings", NONE)).toBeNull();
    expect(navBadgeLabel("/settings", { ...NONE, alertsUnreadCount: 3 })).toBe("새 알림 3개");
    // 다른 탭엔 붙지 않는다
    expect(navBadgeLabel("/dashboard", { ...NONE, alertsUnreadCount: 3 })).toBeNull();
  });

  it("서버가 100까지만 세므로 100이면 99개 이상", () => {
    expect(alertUnreadLabel(1)).toBe("1개");
    expect(alertUnreadLabel(100)).toBe("99개 이상");
  });
});
