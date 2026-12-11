/**
 * 첫 렌더·첫 데이터 요청이 끝난 뒤 유휴 시간에 실행한다. `requestIdleCallback`이 없는 브라우저(iOS Safari)는
 * `fallbackMs` 뒤에. 부팅에 필요 없는 무거운 로드(SDK·다른 탭 청크)를 미루는 데 쓴다(plans/213).
 */
export function runWhenIdle(fn: () => void, timeoutMs = 3000, fallbackMs = 1500): void {
  if (typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(() => fn(), { timeout: timeoutMs });
  } else {
    setTimeout(fn, fallbackMs);
  }
}
