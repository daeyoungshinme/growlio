import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { numberFieldPayload } from "@/hooks/useEditableSettingsForm";

vi.mock("@/api/settings", () => ({
  fetchSettings: vi.fn(),
  updateGoalSettings: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("@/api/invest", () => ({ fetchDCAAnalysis: vi.fn() }));

vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));

vi.mock("@/utils/queryInvalidation", () => ({
  invalidateDcaData: vi.fn().mockResolvedValue(undefined),
  invalidateGoalRecommendationData: vi.fn().mockResolvedValue(undefined),
}));

function createWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
}

describe("numberFieldPayload", () => {
  it("값이 있으면 숫자", () => {
    expect(numberFieldPayload("1200", "")).toBe(1200);
  });

  it("원래 있던 값을 지우면 null(백엔드가 비움)", () => {
    expect(numberFieldPayload("", "1200")).toBeNull();
  });

  it("처음부터 비어 있었으면 undefined(키 생략 → 기존 값 유지)", () => {
    expect(numberFieldPayload("", "")).toBeUndefined();
    expect(numberFieldPayload("", undefined)).toBeUndefined();
  });
});

describe("useDividendPlanSettings 저장", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("배당 목표를 지우고 저장하면 null을 보내고, 목표 카드·추천까지 무효화한다", async () => {
    const { fetchSettings, updateGoalSettings } = await import("@/api/settings");
    const { invalidateDcaData, invalidateGoalRecommendationData } =
      await import("@/utils/queryInvalidation");
    vi.mocked(fetchSettings).mockResolvedValueOnce({ annual_dividend_goal: 12000000 } as never);
    const { useDividendPlanSettings } = await import("@/hooks/useDividendPlanSettings");
    const { result } = renderHook(() => useDividendPlanSettings(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.openEdit();
    });
    act(() => {
      result.current.setForm({ annual_dividend_goal: "" });
    });
    await act(async () => {
      await result.current.saveSettings();
    });

    expect(updateGoalSettings).toHaveBeenCalledWith({ annual_dividend_goal: null });
    expect(invalidateDcaData).toHaveBeenCalled();
    expect(invalidateGoalRecommendationData).toHaveBeenCalled();
  });

  it("처음부터 비어 있던 배당 목표는 키를 보내지 않는다", async () => {
    const { fetchSettings, updateGoalSettings } = await import("@/api/settings");
    vi.mocked(fetchSettings).mockResolvedValueOnce({ annual_dividend_goal: null } as never);
    const { useDividendPlanSettings } = await import("@/hooks/useDividendPlanSettings");
    const { result } = renderHook(() => useDividendPlanSettings(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.openEdit();
    });
    await act(async () => {
      await result.current.saveSettings();
    });

    expect(updateGoalSettings).toHaveBeenCalledWith({ annual_dividend_goal: undefined });
  });
});

describe("useGoalSettings 저장 — 은퇴 연도", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  async function openWithPastYear() {
    const { fetchSettings } = await import("@/api/settings");
    const { fetchDCAAnalysis } = await import("@/api/invest");
    vi.mocked(fetchSettings).mockResolvedValue({ retirement_target_year: 2020 } as never);
    vi.mocked(fetchDCAAnalysis).mockResolvedValue({
      settings: { monthly_deposit_amount: 500000 },
      is_configured: true,
    } as never);
    const { useGoalSettings } = await import("@/hooks/useGoalSettings");
    const Providers = createWrapper();
    const { result } = renderHook(() => useGoalSettings(), {
      wrapper: ({ children }: { children: React.ReactNode }) => (
        <MemoryRouter>
          <Providers>{children}</Providers>
        </MemoryRouter>
      ),
    });
    await waitFor(() => expect(result.current.data).toBeDefined());
    await act(async () => {
      await result.current.openEdit();
    });
    expect(result.current.form.retirement_target_year).toBe("2020");
    return result;
  }

  async function savedPayload() {
    const { updateGoalSettings } = await import("@/api/settings");
    return vi.mocked(updateGoalSettings).mock.calls[0]?.[0];
  }

  it("지난 은퇴 연도를 안 고쳤으면 보내지 않는다(서버 422로 다른 목표까지 저장 실패)", async () => {
    const result = await openWithPastYear();
    act(() => result.current.setForm((f) => ({ ...f, monthly_deposit_amount: "700000" })));
    await act(async () => {
      await result.current.saveSettings();
    });
    const payload = await savedPayload();
    expect(payload?.monthly_deposit_amount).toBe(700000);
    expect(payload?.retirement_target_year).toBeUndefined();
  });

  it("고치거나 지운 은퇴 연도는 보낸다", async () => {
    const changed = await openWithPastYear();
    act(() => changed.current.setForm((f) => ({ ...f, retirement_target_year: "2050" })));
    await act(async () => {
      await changed.current.saveSettings();
    });
    expect((await savedPayload())?.retirement_target_year).toBe(2050);

    vi.clearAllMocks();
    const cleared = await openWithPastYear();
    act(() => cleared.current.setForm((f) => ({ ...f, retirement_target_year: "" })));
    await act(async () => {
      await cleared.current.saveSettings();
    });
    expect((await savedPayload())?.retirement_target_year).toBeNull();
  });
});
