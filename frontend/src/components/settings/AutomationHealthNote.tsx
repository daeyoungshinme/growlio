import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { fetchAutomationHealth, type SchedulerOutage } from "@/api/settings";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";
import { SERVER_REST_LABEL } from "@/constants/serverSchedule";
import { fmtDurationMinutes, relativeTime } from "@/utils/format";

const SHORT_DT: Intl.DateTimeFormatOptions = {
  month: "numeric",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
};

function fmtOutageRange(o: SchedulerOutage): string {
  const start = new Date(o.start).toLocaleString("ko-KR", SHORT_DT);
  return o.ongoing
    ? `${start} ~ 지금까지`
    : `${start} ~ ${new Date(o.end).toLocaleString("ko-KR", SHORT_DT)}`;
}

/**
 * 서버 자동 점검(스케줄러)이 멈춘 시간 — 무료 서버가 잠든 동안 AUTO 실행·알림이 돌지 않는다(plans/158 A).
 * 자동 실행은 정한 시각(±4분)을 놓치면 건너뛰므로(정액 적립만 같은 날 늦게 실행, plans/163) 멈춘 사실 자체를 보여 준다.
 * 로컬 서버는 기록이 따로라 PC를 꺼 둔 시간이 잡힌다 — 운영 경고로 오해하지 않게 표시한다.
 */
export default function AutomationHealthNote() {
  const { data, isError } = useQuery({
    queryKey: QUERY_KEYS.automationHealth,
    queryFn: fetchAutomationHealth,
    staleTime: STALE_TIME.MEDIUM,
  });

  if (isError) {
    return (
      <p className="text-xs text-gray-400 dark:text-gray-500">
        서버 자동 점검 상태를 불러오지 못했어요.
      </p>
    );
  }
  if (!data) return null;

  const isLocal = data.is_production === false;

  if (!data.outage_count) {
    return (
      <p className="text-xs text-gray-400 dark:text-gray-500">
        {isLocal && "로컬 서버 기록 · "}최근 {data.window_days}일 동안 서버 자동 점검이 멈춘 적
        없어요
        {data.last_heartbeat_at ? ` · 마지막 점검 ${relativeTime(data.last_heartbeat_at)}` : ""}
        {!isLocal && ` · ${SERVER_REST_LABEL}은 서버가 쉬는 시간이라 세지 않아요`}
      </p>
    );
  }

  const latest = data.outages[0];
  return (
    <div
      role="status"
      className="flex gap-2 rounded-lg border border-amber-200 dark:border-amber-800/50 bg-amber-50/60 dark:bg-amber-950/20 p-2.5 text-xs text-amber-800 dark:text-amber-300"
    >
      <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
      <div className="space-y-1 leading-relaxed">
        {isLocal && (
          <p className="font-medium">
            로컬 서버 기록이에요. PC나 개발 서버를 꺼 둔 시간이 포함되며, 운영 서버 상태와는 달라요.
          </p>
        )}
        <p>
          최근 {data.window_days}일 동안 서버가 {data.outage_count}번, 모두{" "}
          {fmtDurationMinutes(data.outage_minutes)} 멈췄어요. 그사이 자동 실행·알림이 돌지 않았고,
          정한 시각을 놓친 자동 실행은 건너뛰어요. 정액 적립만 같은 날 서버가 다시 켜지면 늦게
          실행돼요.
        </p>
        {!isLocal && (
          <p>{SERVER_REST_LABEL}은 서버가 쉬는 시간이라 세지 않았어요. 그때는 알림도 쉬어요.</p>
        )}
        {latest && (
          <p className="text-amber-700/80 dark:text-amber-400/80">최근: {fmtOutageRange(latest)}</p>
        )}
      </div>
    </div>
  );
}
