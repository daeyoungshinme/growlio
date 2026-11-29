import { useEffect, useRef } from "react";
import { useLocation } from "react-router-dom";
import { flushUsage, screenKeyFromLocation, trackUsage } from "@/utils/usageTracking";

const FLUSH_INTERVAL_MS = 5 * 60_000;

/**
 * 화면 전환마다 사용 횟수를 세고 주기적으로·앱이 가려질 때 보낸다(plans/158 C). `AppLayout`에서 한 번만 마운트.
 * 같은 화면 안에서 URL만 바뀐 경우(포트폴리오 선택 등)는 다시 세지 않는다.
 */
export function useUsageTracking(): void {
  const { pathname, search } = useLocation();
  const lastKeyRef = useRef<string | null>(null);

  useEffect(() => {
    const key = screenKeyFromLocation(pathname, search);
    if (!key || key === lastKeyRef.current) return;
    lastKeyRef.current = key;
    trackUsage(key);
  }, [pathname, search]);

  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState === "hidden") void flushUsage();
    };
    const timer = window.setInterval(() => void flushUsage(), FLUSH_INTERVAL_MS);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
      void flushUsage();
    };
  }, []);
}

/** 도구가 열렸을 때(또는 `enabled`가 참이 될 때) 한 번 센다 — 보조 도구 사용 빈도 판단용 */
export function useTrackToolUsage(name: string, enabled = true): void {
  useEffect(() => {
    if (enabled) trackUsage(`tool:${name}`);
  }, [name, enabled]);
}
