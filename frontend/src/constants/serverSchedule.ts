/**
 * 운영 서버가 깨어 있는 시간(plans/168) — 평일 07:20~다음 날 01:00 KST.
 * 백엔드 `scheduler_health_service.AWAKE_*`·`scripts/supabase_keepalive_cron.sql`과 함께 바꿀 것.
 */
const AWAKE_FROM_MINUTES = 7 * 60 + 20;
const AWAKE_UNTIL_MINUTES = 60;

export const SERVER_REST_LABEL = "새벽 1시~7시 20분과 주말";

/** 리포트 알림을 받을 수 있는 가장 이른 시각 — 백엔드 `EARLIEST_NOTIFY_TIME`과 같게. */
export const EARLIEST_NOTIFY_TIME = "07:30";

/** 저장된 알림 시각 → 실제 발송 시각. 07:30 이전으로 저장된 옛 알림은 서버가 07:30에 보낸다. */
export const effectiveNotifyTime = (time: string): string =>
  time < EARLIEST_NOTIFY_TIME ? EARLIEST_NOTIFY_TIME : time;

/** HH:MM → 자정부터의 분. 빈 값·잘못된 값은 null. */
function toMinutes(time: string): number | null {
  const [h, m] = time.split(":").map(Number);
  if (h === undefined || m === undefined || Number.isNaN(h) || Number.isNaN(m)) return null;
  return h * 60 + m;
}

/** HH:MM(KST)부터 `waitMinutes` 뒤까지가 서버의 새벽 휴식과 겹치는지. 빈 값은 false. */
export function overlapsServerRest(time: string, waitMinutes = 0): boolean {
  const start = toMinutes(time);
  if (start === null) return false;
  if (start >= AWAKE_FROM_MINUTES) return start + waitMinutes > 24 * 60 + AWAKE_UNTIL_MINUTES;
  return start + waitMinutes > AWAKE_UNTIL_MINUTES;
}

const KRX_OPEN = 9 * 60;
const KRX_CLOSE = 15 * 60 + 30;
const US_OPEN_SUMMER = 22 * 60 + 30;
const US_OPEN_WINTER = 23 * 60 + 30;

/**
 * 자동 실행 시각(KST)에 주문이 나가지 않거나 늦어질 수 있으면 안내 문구, 아니면 null (plans/169 C3).
 * 정액 적립은 닫힌 시장 몫이 다음 개장까지 기다리고 같은 날 늦게도 실행되므로 장 시간 안내가 필요 없다.
 */
export function autoExecutionTimeWarning(
  time: string,
  waitMinutes: number,
  isDcaAmount: boolean,
): string | null {
  const start = toMinutes(time);
  if (start === null) return null;
  const resting = overlapsServerRest(time, waitMinutes);
  if (isDcaAmount) {
    if (!resting) return null;
    return start >= AWAKE_UNTIL_MINUTES && start < AWAKE_FROM_MINUTES
      ? "이 시각은 서버가 쉬는 시간이라, 같은 날 아침 7시 20분 이후에 매수 계획이 만들어져요."
      : "매수 대기시간이 새벽 1시를 넘기면 서버가 쉬어 해외 몫이 체결되지 않을 수 있어요. 시각을 앞당겨 주세요.";
  }
  if (resting) {
    return `${SERVER_REST_LABEL}은 서버가 쉬는 시간이에요. 매수 대기시간까지 새벽 1시를 넘기면 주문이 실행되지 않을 수 있으니, 해외 종목은 23:30~24:00 사이로 정해 주세요.`;
  }
  if (start < AWAKE_FROM_MINUTES) {
    return "월요일 0시대에는 국내·미국 시장이 모두 닫혀 있어, 실행일이 월요일이면 그 회차는 실행되지 않아요.";
  }
  if (start < KRX_OPEN || (start > KRX_CLOSE && start < US_OPEN_SUMMER)) {
    return "이 시각에는 국내·미국 시장이 모두 닫혀 있어 자동 실행되지 않아요. 국내는 09:00~15:30, 해외는 23:30 이후로 정해 주세요.";
  }
  if (start >= US_OPEN_SUMMER && start < US_OPEN_WINTER) {
    return "겨울(11월 초~3월 초)에는 미국 시장이 23:30에 열려 이 시각에 실행되지 않아요. 23:30 이후로 정해 주세요.";
  }
  return null;
}
