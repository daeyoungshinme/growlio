/**
 * 운영 서버가 깨어 있는 시간(plans/168) — 평일 07:20~다음 날 01:00 KST.
 * 백엔드 `scheduler_health_service.AWAKE_*`·`scripts/supabase_keepalive_cron.sql`과 함께 바꿀 것.
 */
const AWAKE_FROM_MINUTES = 7 * 60 + 20;
const AWAKE_UNTIL_MINUTES = 60;

export const SERVER_REST_LABEL = "새벽 1시~7시 20분과 주말";

/** HH:MM(KST)부터 `waitMinutes` 뒤까지가 서버의 새벽 휴식과 겹치는지. 빈 값은 false. */
export function overlapsServerRest(time: string, waitMinutes = 0): boolean {
  const [h, m] = time.split(":").map(Number);
  if (h === undefined || m === undefined || Number.isNaN(h) || Number.isNaN(m)) return false;
  const start = h * 60 + m;
  if (start >= AWAKE_FROM_MINUTES) return start + waitMinutes > 24 * 60 + AWAKE_UNTIL_MINUTES;
  return start + waitMinutes > AWAKE_UNTIL_MINUTES;
}
