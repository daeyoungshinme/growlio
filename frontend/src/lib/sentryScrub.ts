/**
 * Sentry로 나가는 이벤트·breadcrumb에서 메일 링크 승인 토큰을 가린다(plans/160 A4).
 * 토큰은 페이지 URL(`/rebalancing/plan-confirm?token=`)과 API 경로(`/plan-actions/<token>`)에 실린다 —
 * 서버엔 해시만 있어 이 원문으로 매도 leg 승인(실주문)까지 할 수 있다. 백엔드 `redact_url_path`와 같은 규칙.
 *
 * `@sentry/react` 타입을 import하지 않는다 — 엔트리 청크에 SDK가 끌려오지 않게(sentry.ts 참고).
 */

const PATH_TOKEN = /(\/plan-actions\/)[^/?#]+/g;
const QUERY_TOKEN = /([?&]token=)[^&#\s]+/g;

export function redactUrlToken(value: string): string {
  return value.replace(PATH_TOKEN, "$1{token}").replace(QUERY_TOKEN, "$1{token}");
}

type Bag = Record<string, unknown>;

function isBag(value: unknown): value is Bag {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** 문자열 값(1단계)만 가린다 — URL·헤더·span data는 평평한 문자열 맵이다 */
function scrubStrings(bag: unknown): void {
  if (!isBag(bag)) return;
  for (const [key, value] of Object.entries(bag)) {
    if (typeof value === "string") bag[key] = redactUrlToken(value);
  }
}

function scrubBreadcrumbFields(crumb: Bag): void {
  if (typeof crumb.message === "string") crumb.message = redactUrlToken(crumb.message);
  scrubStrings(crumb.data);
}

/** `beforeSend`·`beforeSendTransaction` 공용 — 받은 이벤트를 고쳐서 그대로 돌려준다 */
export function scrubSentryEvent<T>(event: T): T {
  if (!isBag(event)) return event;
  const e: Bag = event;
  if (typeof e.transaction === "string") e.transaction = redactUrlToken(e.transaction);
  const request = e.request;
  if (isBag(request)) {
    if (typeof request.url === "string") request.url = redactUrlToken(request.url);
    scrubStrings(request.headers);
  }
  if (Array.isArray(e.spans)) {
    for (const span of e.spans) {
      if (!isBag(span)) continue;
      if (typeof span.description === "string") span.description = redactUrlToken(span.description);
      scrubStrings(span.data);
    }
  }
  if (isBag(e.contexts)) {
    const trace = e.contexts.trace;
    if (isBag(trace)) scrubStrings(trace.data);
  }
  if (Array.isArray(e.breadcrumbs)) {
    for (const crumb of e.breadcrumbs) if (isBag(crumb)) scrubBreadcrumbFields(crumb);
  }
  return event;
}

/** `beforeBreadcrumb` — fetch·navigation breadcrumb의 URL(`data.url`·`data.from`·`data.to`) */
export function scrubSentryBreadcrumb<T>(crumb: T): T {
  if (isBag(crumb)) scrubBreadcrumbFields(crumb);
  return crumb;
}
