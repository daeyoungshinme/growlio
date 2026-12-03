import type { AssetAccount, FailedSyncAccount } from "@/api/assets";
import { isSyncableAccount } from "@/utils/accounts";

/** 닫은 실패를 기억하는 키 — 사유가 바뀌면 다른 실패로 보고 다시 보인다 */
export function syncFailureKey(failure: FailedSyncAccount): string {
  return `${failure.account_id}:${failure.error}`;
}

/**
 * 투자현황에 보일 동기화 실패 목록. 정기 잡·개별 동기화 실패는 서버의 `last_sync_error`에만 있고, 저장 단계 실패는
 * "전체 갱신" 결과(syncStore)에만 있어 둘을 합친다. 같은 계좌는 서버 기록을 쓴다.
 */
export function mergeSyncFailures(
  accounts: Pick<AssetAccount, "id" | "name" | "data_source" | "last_sync_error" | "sync_paused">[],
  storeFailures: FailedSyncAccount[],
  dismissedKeys: string[],
): FailedSyncAccount[] {
  const recorded = accounts.flatMap((a) =>
    // 이 서버가 동기화하지 않는 계좌는 다시 시도할 수 없다 — 별도 안내로 보인다
    a.last_sync_error && !a.sync_paused && isSyncableAccount(a.data_source)
      ? [{ account_id: a.id, account_name: a.name, error: a.last_sync_error }]
      : [],
  );
  const recordedIds = new Set(recorded.map((f) => f.account_id));
  return [...recorded, ...storeFailures.filter((f) => !recordedIds.has(f.account_id))].filter(
    (f) => !dismissedKeys.includes(syncFailureKey(f)),
  );
}
