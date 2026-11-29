import { apiPost } from "./client";

/** 화면 사용 횟수(plans/158 C) — 화면 키별 누적 횟수 묶음 */
export interface UsageEvent {
  screen: string;
  count: number;
}

export const reportUsage = (events: UsageEvent[]) => apiPost<void>("/usage", { events });
