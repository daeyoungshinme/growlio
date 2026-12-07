import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { getSyncAllStatus, type FailedSyncAccount } from "@/api/assets";
import { useSyncStore } from "@/stores/syncStore";
import { invalidateSyncData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";
import { SYNC_ALL_POLL_INTERVAL } from "@/constants/timers";

const MAX_NAMES_IN_TOAST = 2;
// 상태 조회가 이만큼 연속 실패해야 진행 표시를 끝낸다 — 일시적 네트워크 오류 1번에 진행 중인 동기화를 놓치지 않게
const MAX_CONSECUTIVE_POLL_ERRORS = 3;
// 진행 기록은 서버 프로세스 메모리 캐시라 재시작·재배포 중이면 사라져 "idle"만 온다 — 끝내지 않으면 2초 폴링이
// 새로고침 전까지 계속된다(plans/159 B2). 시작 직후 첫 기록 전의 idle 한두 번은 기다린다
const MAX_CONSECUTIVE_IDLE = 3;

function buildFailedAccountsMessage(
  failedAccounts: FailedSyncAccount[],
  failedCount: number,
): string {
  if (failedAccounts.length === 0) {
    return `${failedCount}개 계좌 동기화에 실패했습니다`;
  }
  const names = failedAccounts.map((a) => a.account_name);
  if (names.length <= MAX_NAMES_IN_TOAST) {
    return `${names.join(", ")} 동기화 실패`;
  }
  const shown = names.slice(0, MAX_NAMES_IN_TOAST);
  return `${shown.join(", ")} 외 ${names.length - MAX_NAMES_IN_TOAST}개 계좌 동기화 실패`;
}

/**
 * "전체 갱신" 백그라운드 진행 상태를 폴링한다. App.tsx 최상단에서 한 번만
 * 마운트되어야 탭 이동과 무관하게 계속 폴링된다 (syncStore가 전역 상태를 들고 있음).
 */
/** 이 서버가 건너뛴 키움 계좌 안내 — 실패가 있어도 빠뜨리지 않는다 */
function skippedNote(skipped: number | undefined): string {
  return skipped ? ` — 키움 ${skipped}개는 로컬 PC에서만 동기화해요` : "";
}

export function useSyncAllWatcher() {
  const qc = useQueryClient();
  const isSyncingAll = useSyncStore((s) => s.isSyncingAll);
  const updateProgress = useSyncStore((s) => s.updateProgress);
  const finishSyncAll = useSyncStore((s) => s.finishSyncAll);

  useEffect(() => {
    if (!isSyncingAll) return;

    let cancelled = false;
    let inFlight = false;
    let consecutiveErrors = 0;
    let consecutiveIdle = 0;

    const poll = async () => {
      // 응답이 폴링 간격보다 늦으면 요청이 겹쳐 완료 처리(토스트·무효화)가 두 번 날 수 있다
      if (inFlight) return;
      inFlight = true;
      try {
        const status = await getSyncAllStatus();
        if (cancelled) return;
        consecutiveErrors = 0;
        consecutiveIdle = status.status === "idle" ? consecutiveIdle + 1 : 0;

        if (status.status === "idle") {
          if (consecutiveIdle >= MAX_CONSECUTIVE_IDLE) {
            finishSyncAll(0);
            // 일부 계좌는 이미 갱신됐을 수 있다
            await invalidateSyncData(qc);
            toast("전체 갱신 진행 상태를 확인할 수 없어 표시를 끝냈어요", "info");
          }
        } else if (status.status === "running") {
          updateProgress(status.done ?? 0, status.total ?? 0, status.failed ?? 0);
        } else if (status.status === "done" || status.status === "error") {
          finishSyncAll(status.failed ?? 0, status.failed_accounts ?? []);
          await invalidateSyncData(qc);
          if (status.status === "error") {
            toast(
              status.error ? `전체 동기화 실패: ${status.error}` : "전체 동기화에 실패했습니다",
              "error",
            );
          } else if ((status.failed ?? 0) > 0) {
            toast(
              buildFailedAccountsMessage(status.failed_accounts ?? [], status.failed ?? 0) +
                skippedNote(status.skipped),
              "error",
            );
          } else {
            toast(
              status.skipped ? `동기화 완료${skippedNote(status.skipped)}` : "전체 동기화 완료",
              "success",
            );
          }
        }
      } catch {
        consecutiveErrors += 1;
        if (!cancelled && consecutiveErrors >= MAX_CONSECUTIVE_POLL_ERRORS) {
          // idle로 끝날 때와 같이 — 안내 없이 끝나면 사용자는 결과를 모르고, 이미 갱신된 계좌도 화면에 안 보인다
          finishSyncAll(0);
          await invalidateSyncData(qc);
          toast("전체 갱신 진행 상태를 확인할 수 없어 표시를 끝냈어요", "info");
        }
      } finally {
        inFlight = false;
      }
    };

    void poll();
    const timer = setInterval(poll, SYNC_ALL_POLL_INTERVAL);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [isSyncingAll, qc, updateProgress, finishSyncAll]);
}
