import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";

// ── mocks ────────────────────────────────────────────────────────────────────

vi.mock("@/api/assets", () => ({
  getSyncAllStatus: vi.fn(),
}));

vi.mock("@/utils/queryInvalidation", () => ({
  invalidateSyncData: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("@/utils/toast", () => ({
  toast: vi.fn(),
}));

// ── imports ───────────────────────────────────────────────────────────────────

import { useSyncAllWatcher } from "@/hooks/useSyncAllWatcher";
import { getSyncAllStatus } from "@/api/assets";
import { invalidateSyncData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";
import { useSyncStore } from "@/stores/syncStore";
import { SYNC_ALL_POLL_INTERVAL } from "@/constants/timers";

// ── helpers ───────────────────────────────────────────────────────────────────

function createWrapper() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return ({ children }: { children: React.ReactNode }) =>
    React.createElement(QueryClientProvider, { client: qc }, children);
}

describe("useSyncAllWatcher", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useSyncStore.getState().reset();
  });

  it("isSyncingAll이 false면 폴링하지 않는다", () => {
    renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });
    expect(getSyncAllStatus).not.toHaveBeenCalled();
  });

  it("동기화 진행 중이면 진행 상태를 store에 반영한다", async () => {
    vi.mocked(getSyncAllStatus).mockResolvedValue({
      status: "running",
      total: 3,
      done: 1,
      failed: 0,
    });
    useSyncStore.getState().startSyncAll(3);

    renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });

    await waitFor(() => {
      expect(useSyncStore.getState().done).toBe(1);
    });
    expect(useSyncStore.getState().isSyncingAll).toBe(true);
  });

  it("완료되면 캐시를 무효화하고 성공 토스트를 표시한 뒤 store를 리셋한다", async () => {
    vi.mocked(getSyncAllStatus).mockResolvedValue({
      status: "done",
      total: 2,
      done: 2,
      failed: 0,
    });
    useSyncStore.getState().startSyncAll(2);

    renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });

    await waitFor(() => {
      expect(invalidateSyncData).toHaveBeenCalled();
    });
    expect(toast).toHaveBeenCalledWith("전체 동기화 완료", "success");
    expect(useSyncStore.getState().isSyncingAll).toBe(false);
  });

  it("건너뛴 키움 계좌가 있으면 완료 토스트에 알린다", async () => {
    vi.mocked(getSyncAllStatus).mockResolvedValue({
      status: "done",
      total: 2,
      done: 2,
      failed: 0,
      skipped: 1,
    });
    useSyncStore.getState().startSyncAll(2);
    renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });
    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith(expect.stringContaining("키움 1개"), "success");
    });
  });

  it("실패가 있어도 건너뛴 키움 수를 알린다 — plans/173 B4", async () => {
    vi.mocked(getSyncAllStatus).mockResolvedValue({
      status: "done",
      total: 2,
      done: 2,
      failed: 1,
      skipped: 1,
      failed_accounts: [{ account_id: "a", account_name: "KIS", error: "시간 초과" }],
    });
    useSyncStore.getState().startSyncAll(2);
    renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });
    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith(expect.stringContaining("키움 1개"), "error");
    });
  });

  it("일부 계좌 실패 시 실패 토스트를 표시한다", async () => {
    vi.mocked(getSyncAllStatus).mockResolvedValue({
      status: "done",
      total: 3,
      done: 3,
      failed: 1,
    });
    useSyncStore.getState().startSyncAll(3);

    renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });

    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("1개 계좌 동기화에 실패했습니다", "error");
    });
  });

  it("실패 계좌 상세가 있으면 계좌명을 포함한 토스트를 표시하고 store에 저장한다", async () => {
    const failedAccounts = [
      { account_id: "acc-1", account_name: "키움 종합계좌", error: "인증에 실패했습니다" },
    ];
    vi.mocked(getSyncAllStatus).mockResolvedValue({
      status: "done",
      total: 2,
      done: 2,
      failed: 1,
      failed_accounts: failedAccounts,
    });
    useSyncStore.getState().startSyncAll(2);

    renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });

    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("키움 종합계좌 동기화 실패", "error");
    });
    expect(useSyncStore.getState().failedAccounts).toEqual(failedAccounts);
  });

  it("실패 계좌가 3개 이상이면 앞 2개 이름 뒤 '외 N개'로 요약한다", async () => {
    const failedAccounts = [
      { account_id: "a1", account_name: "계좌A", error: "e1" },
      { account_id: "a2", account_name: "계좌B", error: "e2" },
      { account_id: "a3", account_name: "계좌C", error: "e3" },
    ];
    vi.mocked(getSyncAllStatus).mockResolvedValue({
      status: "done",
      total: 5,
      done: 5,
      failed: 3,
      failed_accounts: failedAccounts,
    });
    useSyncStore.getState().startSyncAll(5);

    renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });

    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("계좌A, 계좌B 외 1개 계좌 동기화 실패", "error");
    });
  });

  it("배치 전체 실패(error 상태)면 error 메시지를 토스트로 표시한다", async () => {
    vi.mocked(getSyncAllStatus).mockResolvedValue({
      status: "error",
      total: 2,
      done: 0,
      failed: 2,
      failed_accounts: [],
      error: "boom",
    });
    useSyncStore.getState().startSyncAll(2);

    renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });

    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("전체 동기화 실패: boom", "error");
    });
  });

  it("상태 조회가 한 번 실패해도 진행 표시를 유지하고, 연속 3회 실패해야 끝낸다", async () => {
    vi.useFakeTimers();
    try {
      vi.mocked(getSyncAllStatus).mockRejectedValue(new Error("network"));
      useSyncStore.getState().startSyncAll(3);

      renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });

      await vi.advanceTimersByTimeAsync(0); // 첫 폴링(즉시)
      expect(useSyncStore.getState().isSyncingAll).toBe(true);
      await vi.advanceTimersByTimeAsync(SYNC_ALL_POLL_INTERVAL); // 2회
      expect(useSyncStore.getState().isSyncingAll).toBe(true);
      await vi.advanceTimersByTimeAsync(SYNC_ALL_POLL_INTERVAL); // 3회
      expect(useSyncStore.getState().isSyncingAll).toBe(false);
      // plans/184 C1 — 안내 없이 끝내지 않고, 그 사이 갱신된 계좌도 반영한다
      expect(invalidateSyncData).toHaveBeenCalled();
      expect(toast).toHaveBeenCalledWith(expect.stringContaining("확인할 수 없어"), "info");
    } finally {
      vi.useRealTimers();
    }
  });

  it("이전 상태 조회가 끝나기 전에는 다음 폴링을 보내지 않는다", async () => {
    vi.useFakeTimers();
    try {
      vi.mocked(getSyncAllStatus).mockReturnValue(new Promise(() => {})); // 응답 없음
      useSyncStore.getState().startSyncAll(3);

      renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });
      await vi.advanceTimersByTimeAsync(SYNC_ALL_POLL_INTERVAL * 3);

      expect(getSyncAllStatus).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
  it("서버 진행 기록이 사라져 idle만 오면 연속 3회 뒤 폴링을 끝낸다", async () => {
    // plans/159 B2 — 재시작·재배포로 메모리 캐시의 진행 기록이 사라지면 idle만 온다
    vi.useFakeTimers();
    try {
      vi.mocked(getSyncAllStatus).mockResolvedValue({ status: "idle" });
      useSyncStore.getState().startSyncAll(3);

      renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });

      await vi.advanceTimersByTimeAsync(0);
      await vi.advanceTimersByTimeAsync(SYNC_ALL_POLL_INTERVAL);
      expect(useSyncStore.getState().isSyncingAll).toBe(true);
      await vi.advanceTimersByTimeAsync(SYNC_ALL_POLL_INTERVAL);
      expect(useSyncStore.getState().isSyncingAll).toBe(false);
      expect(invalidateSyncData).toHaveBeenCalled();
      expect(toast).toHaveBeenCalledWith(expect.stringContaining("확인할 수 없어"), "info");

      const calls = vi.mocked(getSyncAllStatus).mock.calls.length;
      await vi.advanceTimersByTimeAsync(SYNC_ALL_POLL_INTERVAL * 3);
      expect(getSyncAllStatus).toHaveBeenCalledTimes(calls);
    } finally {
      vi.useRealTimers();
    }
  });

  it("시작 직후 idle 한 번 뒤 running이면 계속 진행한다", async () => {
    vi.useFakeTimers();
    try {
      vi.mocked(getSyncAllStatus)
        .mockResolvedValueOnce({ status: "idle" })
        .mockResolvedValueOnce({ status: "idle" })
        .mockResolvedValue({ status: "running", total: 3, done: 1, failed: 0 });
      useSyncStore.getState().startSyncAll(3);

      renderHook(() => useSyncAllWatcher(), { wrapper: createWrapper() });
      await vi.advanceTimersByTimeAsync(SYNC_ALL_POLL_INTERVAL * 4);
      expect(useSyncStore.getState().isSyncingAll).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });
});
