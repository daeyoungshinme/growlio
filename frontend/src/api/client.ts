import axios from "axios";
import type { InternalAxiosRequestConfig } from "axios";
import { getSupabase } from "@/lib/supabase";
import { runWhenIdle } from "@/lib/idle";
import { hasStoredSession, readStoredSession, readValidStoredToken } from "@/lib/storedSession";
import { toast } from "@/utils/toast";
import { getApiBaseUrl } from "@/utils/platform";

interface RetryableConfig extends InternalAxiosRequestConfig {
  _retry?: boolean;
}

type QueueEntry = { resolve: (token: string) => void; reject: (err: unknown) => void };

let isRefreshing = false;
let failedQueue: QueueEntry[] = [];

// 이 시각보다 만료가 가까우면 요청 전에 갱신한다 — 백그라운드에 1시간 넘게 둔 뒤 돌아오면 화면의 쿼리가 모두 만료
// 토큰으로 나가 401 → refreshSession → 재시도로 왕복이 세 번 생겼다(plans/213 B1)
export const TOKEN_REFRESH_MARGIN_MS = 60_000;

// 세션 토큰 캐시 — 매 요청마다 getSession() 호출을 피하기 위해 모듈 레벨에서 관리.
// 저장된 세션이 아직 유효하면 SDK 로드 전에 동기로 채운다 — 비워 두면 부팅 직후 요청이 헤더 없이
// 나가 401 → refreshSession → 재시도 왕복이 생겼다.
let cachedToken: string | null = readValidStoredToken();
let cachedExpiresAt: number | null = cachedToken ? (readStoredSession()?.expiresAt ?? null) : null;

type SessionLike = { access_token: string; expires_at?: number } | null | undefined;

function setCachedSession(session: SessionLike) {
  cachedToken = session?.access_token ?? null;
  cachedExpiresAt = session?.expires_at != null ? session.expires_at * 1000 : null;
}

// SDK 초기화(세션 복원 + 로그인·로그아웃·갱신 시 캐시 자동 갱신). getSupabase()가 @supabase/supabase-js(약
// 200KB)를 동적 import하므로, 저장 토큰이 유효하면 첫 렌더·데이터 요청을 방해하지 않게 유휴 시간으로 미룬다
// (plans/213 B2). 토큰이 없거나 만료면 첫 요청이 이걸 기다려야 하므로 바로 시작한다.
let initialTokenReady: Promise<void> | null = null;
let initialTokenSettled = false;

function loadSdkSession(): Promise<void> {
  initialTokenReady ??= getSupabase()
    .then(async (supabase) => {
      supabase.auth.onAuthStateChange((_event, session) => setCachedSession(session));
      try {
        const {
          data: { session },
        } = await supabase.auth.getSession();
        setCachedSession(session);
      } catch {
        /* 세션 조회 실패 — 요청은 헤더 없이 나가고 401 경로가 처리 */
      }
    })
    .catch(() => {
      /* SDK 청크 로드 실패 — 위와 동일하게 401 경로로 폴백 */
    })
    .finally(() => {
      initialTokenSettled = true;
    });
  return initialTokenReady;
}

if (cachedToken) runWhenIdle(() => void loadSdkSession());
else void loadSdkSession();

// 만료 임박 토큰 선갱신 — 동시에 나가는 요청들이 갱신 한 번을 같이 기다린다
let preRefresh: Promise<void> | null = null;

function refreshBeforeRequest(): Promise<void> {
  preRefresh ??= (async () => {
    try {
      await loadSdkSession();
      // SDK가 그사이 스스로 갱신했으면(onAuthStateChange) 다시 받지 않는다
      if (!isExpiringSoon()) return;
      // getSession은 만료됐을 때만 갱신한다 — 복귀 시 SDK의 자체 갱신과 겹쳐 refresh token을 두 번 쓰지 않게
      const supabase = await getSupabase();
      const {
        data: { session },
      } = await supabase.auth.getSession();
      if (session) setCachedSession(session);
    } catch {
      /* 갱신 실패 — 지금 토큰으로 보내고 401 경로가 처리한다 */
    }
  })().finally(() => {
    preRefresh = null;
  });
  return preRefresh;
}

function isExpiringSoon(now: number = Date.now()): boolean {
  return cachedExpiresAt != null && cachedExpiresAt - TOKEN_REFRESH_MARGIN_MS <= now;
}

/** 같은 서버 오류 토스트를 이 간격 안에 다시 띄우지 않는다 — 서버가 내려간 채 앱을 켜면 홈의 병렬 쿼리마다
 * 한 장씩, 전역 재시도 때 또 한 장씩 같은 토스트·진동이 쏟아졌다(plans/156 B3) */
export const SERVER_ERROR_TOAST_INTERVAL_MS = 5000;
let lastServerErrorToastAt = -Infinity;

function notifyServerError() {
  const now = Date.now();
  if (now - lastServerErrorToastAt < SERVER_ERROR_TOAST_INTERVAL_MS) return;
  lastServerErrorToastAt = now;
  toast("서버 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.", "error");
}
function processQueue(error: unknown, token: string | null = null) {
  failedQueue.forEach((p) => (error ? p.reject(error) : p.resolve(token!)));
  failedQueue = [];
}

export const api = axios.create({
  // 네이티브 앱: VITE_API_DOMAIN 기반 절대 URL, 웹(PWA/dev): /api/v1 (상대 경로 — Vite 프록시 또는 Vercel rewrite 처리)
  baseURL: `${getApiBaseUrl()}/api/v1`,
  headers: { "Content-Type": "application/json" },
  timeout: 60_000,
});

// Supabase 액세스 토큰을 Authorization 헤더에 첨부 (캐시된 토큰 사용)
api.interceptors.request.use(async (config) => {
  // 저장 세션이 있는데 토큰이 만료돼 시드되지 않았다면 SDK의 세션 복원(갱신)을 한 번 기다린다.
  // 로그인 전(저장 세션 없음) 요청은 기다리지 않는다.
  if (!cachedToken && !initialTokenSettled && hasStoredSession()) {
    await loadSdkSession();
  }
  if (cachedToken && isExpiringSoon()) {
    await refreshBeforeRequest();
  }
  if (cachedToken) {
    config.headers["Authorization"] = `Bearer ${cachedToken}`;
  }
  return config;
});

api.interceptors.response.use(
  (res) => res,
  async (error) => {
    const config = error.config as RetryableConfig | undefined;
    const isAuthEndpoint = config?.url?.startsWith("/auth/");
    const status = error.response?.status as number | undefined;

    if (status === 401 && config && !config._retry && !isAuthEndpoint) {
      // 이미 refresh 중이면 큐에 등록하고 refresh 완료 후 재시도
      if (isRefreshing) {
        return new Promise<string>((resolve, reject) => {
          failedQueue.push({ resolve, reject });
        }).then((token) => {
          // 재시도도 _retry를 달아야 새 토큰으로 다시 401이면 갱신을 또 시작하지 않고 실패로 끝난다
          config._retry = true;
          config.headers["Authorization"] = `Bearer ${token}`;
          return api.request(config);
        });
      }

      config._retry = true;
      isRefreshing = true;

      try {
        const supabase = await getSupabase();
        const {
          data: { session },
        } = await supabase.auth.refreshSession();
        if (session?.access_token) {
          setCachedSession(session); // onAuthStateChange보다 먼저 캐시 갱신
          config.headers["Authorization"] = `Bearer ${session.access_token}`;
          processQueue(null, session.access_token);
          return api.request(config);
        }
        processQueue(error);
      } catch (refreshError) {
        processQueue(refreshError);
      } finally {
        isRefreshing = false;
      }

      // refresh 실패 또는 세션 없음 → 로그아웃 처리
      if (window.location.pathname !== "/login") {
        toast("세션이 만료되었습니다. 다시 로그인해 주세요.", "error");
        window.dispatchEvent(new CustomEvent("growlio:session-expired"));
      }
    } else if (status != null && status >= 500 && !isAuthEndpoint) {
      notifyServerError();
    }

    return Promise.reject(error);
  },
);

type ApiConfig = Parameters<typeof api.get>[1];

export const apiGet = <T>(url: string, config?: ApiConfig) =>
  api.get<T>(url, config).then((r) => r.data);

export const apiPost = <T>(url: string, data?: unknown, config?: ApiConfig) =>
  api.post<T>(url, data, config).then((r) => r.data);

export const apiPut = <T>(url: string, data?: unknown, config?: ApiConfig) =>
  api.put<T>(url, data, config).then((r) => r.data);

export const apiPatch = <T>(url: string, data?: unknown, config?: ApiConfig) =>
  api.patch<T>(url, data, config).then((r) => r.data);

export const apiDelete = <T = unknown>(url: string, config?: ApiConfig) =>
  api.delete<T>(url, config).then((r) => r.data);
