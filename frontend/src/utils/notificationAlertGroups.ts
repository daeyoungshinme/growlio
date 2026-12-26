import type { SettingsData } from "@/api/settings";

/** "리포트·목표 알림" 그룹 필드 — SettingsPage/NotificationSettingsPage 요약 카운트 공용 정의.
 * 목표 달성 알림은 토글 하나짜리 카드였다가 이 그룹으로 합쳤다(plans/268 B) */
export const REPORT_ALERT_FIELDS = [
  "monthly_report_enabled",
  "year_end_tax_reminder_enabled",
  "recommendation_drift_alert_enabled",
  "challenge_reminders_enabled",
  "goal_achievement_alerts_enabled",
] as const satisfies readonly (keyof SettingsData)[];

/** "시장 모니터링" 그룹 — 등급 전환 알림(별도 API 상태)과 매일 요약(설정 필드) 2개 */
export const MARKET_ALERT_COUNT = 2;

export function countEnabled(values: readonly boolean[]): number {
  return values.filter(Boolean).length;
}
