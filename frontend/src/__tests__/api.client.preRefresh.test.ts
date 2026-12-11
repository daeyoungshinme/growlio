import { describe, it, expect, vi } from "vitest";
import type { AxiosResponse, InternalAxiosRequestConfig } from "axios";

// 저장 토큰은 아직 유효(시드됨)하지만 선갱신 여유(60초) 안에 만료된다 — 앱 복귀 직후 상황
localStorage.setItem(
  "sb-testref-auth-token",
  JSON.stringify({
    access_token: "old-token",
    expires_at: Math.floor(Date.now() / 1000) + 45,
    user: { id: "u1" },
  }),
);

const getSession = vi.fn(() =>
  Promise.resolve({
    data: {
      session: {
        access_token: "fresh-token",
        expires_at: Math.floor(Date.now() / 1000) + 3600,
      },
    },
  }),
);
const getSupabase = vi.fn(() =>
  Promise.resolve({ auth: { getSession, onAuthStateChange: vi.fn() } }),
);

vi.mock("@/lib/supabase", () => ({ getSupabase: () => getSupabase() }));
vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));

const { api } = await import("@/api/client");

describe("api client 만료 임박 토큰 선갱신 (plans/213 B1·B2)", () => {
  it("저장 토큰이 유효하면 SDK를 부팅 즉시 받지 않는다", () => {
    expect(getSupabase).not.toHaveBeenCalled();
  });

  it("만료 임박이면 요청 전에 한 번만 갱신하고 동시 요청이 새 토큰을 함께 쓴다", async () => {
    const seen: (string | undefined)[] = [];
    api.defaults.adapter = (config: InternalAxiosRequestConfig) => {
      seen.push(config.headers?.["Authorization"] as string | undefined);
      return Promise.resolve({
        data: {},
        status: 200,
        statusText: "OK",
        headers: {},
        config,
      } as AxiosResponse);
    };

    await Promise.all([api.get("/dashboard"), api.get("/assets"), api.get("/challenges")]);

    expect(seen).toEqual(["Bearer fresh-token", "Bearer fresh-token", "Bearer fresh-token"]);
    expect(getSession).toHaveBeenCalledTimes(1);

    // 갱신된 토큰은 만료가 멀어 다음 요청은 다시 갱신하지 않는다
    await api.get("/accounts");
    expect(getSession).toHaveBeenCalledTimes(1);
  });
});
