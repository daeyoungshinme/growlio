import { create } from "zustand";
import type { FailedSyncAccount } from "@/api/assets";

interface SyncState {
  isSyncingAll: boolean;
  done: number;
  total: number;
  failed: number;
  failedAccounts: FailedSyncAccount[];
  /** 배너에서 닫은 실패(`syncFailureKey`) — 새로고침·전체 갱신 시작 시 비운다 */
  dismissedFailures: string[];
  startSyncAll: (total: number) => void;
  updateProgress: (done: number, total: number, failed?: number) => void;
  finishSyncAll: (failed: number, failedAccounts?: FailedSyncAccount[]) => void;
  removeFailedAccount: (accountId: string) => void;
  dismissFailedAccounts: (keys: string[]) => void;
  reset: () => void;
}

export const useSyncStore = create<SyncState>((set) => ({
  isSyncingAll: false,
  done: 0,
  total: 0,
  failed: 0,
  failedAccounts: [],
  dismissedFailures: [],
  startSyncAll: (total) =>
    set({
      isSyncingAll: true,
      done: 0,
      total,
      failed: 0,
      failedAccounts: [],
      dismissedFailures: [],
    }),
  updateProgress: (done, total, failed = 0) => set({ isSyncingAll: true, done, total, failed }),
  finishSyncAll: (failed, failedAccounts = []) =>
    set((state) => ({ isSyncingAll: false, failed, done: state.total, failedAccounts })),
  removeFailedAccount: (accountId) =>
    set((state) => ({
      failedAccounts: state.failedAccounts.filter((a) => a.account_id !== accountId),
    })),
  dismissFailedAccounts: (keys) =>
    set((state) => ({
      failedAccounts: [],
      dismissedFailures: [...state.dismissedFailures, ...keys],
    })),
  reset: () =>
    set({
      isSyncingAll: false,
      done: 0,
      total: 0,
      failed: 0,
      failedAccounts: [],
      dismissedFailures: [],
    }),
}));
