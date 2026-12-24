import type { AlertHistoryItem } from "@/api/alerts";
import { resolvePushDeepLink } from "@/hooks/usePushNotifications";

/**
 * 알림 수신함 행을 누르면 열 화면 — 푸시를 누를 때와 같은 규칙(plans/261 D).
 * 링크 재료(`push_type`) 없는 옛 행은 알림 유형으로 대신 해석한다. 전술 알림은 푸시 종류가 소문자
 * (`tactical_regime`)라 이력 유형(`TACTICAL_REGIME`)으로는 안 맞아 소문자로 한 번 더 본다(plans/264).
 */
export function alertHistoryLink(item: AlertHistoryItem): string | null {
  const data = item.push_data ?? {};
  if (item.push_type) return resolvePushDeepLink({ ...data, type: item.push_type });
  return (
    resolvePushDeepLink({ ...data, type: item.alert_type }) ??
    resolvePushDeepLink({ ...data, type: item.alert_type.toLowerCase() })
  );
}
