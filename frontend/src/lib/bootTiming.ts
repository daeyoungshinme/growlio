import type { QueryClient, QueryKey } from "@tanstack/react-query";

/**
 * 부팅 구간 계측(plans/213 배치 0). `performance.measure`로 남겨 모바일 Chrome 원격 디버깅의 성능 탭과
 * Sentry 페이지 로드 트레이스(browserTracing이 measure를 span으로 수집)에 함께 보인다 — 따로 전송하지 않는다.
 * 개발 중엔 `performance.getEntriesByType("measure")`로 본다.
 */
const marked = new Set<string>();

/** 페이지 시작(0)부터 지금까지를 `growlio:<name>`으로 한 번만 기록한다 */
export function markBootOnce(name: string): void {
  if (marked.has(name)) return;
  marked.add(name);
  const now = performance.now();
  try {
    performance.measure(`growlio:${name}`, { start: 0, end: now });
  } catch {
    /* measure 옵션 객체를 모르는 구형 브라우저 — 계측만 건너뛴다 */
  }
}

/** 이 키의 쿼리가 처음 서버 응답을 받은 시각을 기록한다(persist 복원 데이터는 응답이 아니라 세지 않는다) */
export function markFirstFetch(qc: QueryClient, key: QueryKey, name: string): void {
  const hash = JSON.stringify(key);
  const unsubscribe = qc.getQueryCache().subscribe((event) => {
    if (event.type !== "updated" || event.action.type !== "success") return;
    if (event.action.manual) return; // setQueryData·persist 복원
    if (JSON.stringify(event.query.queryKey) !== hash) return;
    markBootOnce(name);
    unsubscribe();
  });
}
