import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { type SettingsData } from "@/api/settings";
import { extractErrorMessage } from "@/utils/error";
import { toast } from "@/utils/toast";
import { invalidateSettingsData } from "@/utils/queryInvalidation";
import { settingsQuery } from "@/api/queryOptions";

type BooleanSettingsField = {
  [K in keyof SettingsData]-?: SettingsData[K] extends boolean ? K : never;
}[keyof SettingsData];

interface UseSettingsToggleOptions {
  field: BooleanSettingsField;
  defaultValue: boolean;
  mutationFn: (enabled: boolean) => Promise<unknown>;
  /** 기본은 settings만 무효화 — 다른 화면 데이터가 이 설정에 따라 바뀔 때만 넘긴다 */
  invalidate?: (qc: QueryClient) => unknown;
}

/** `["settings"]`의 boolean 필드 하나를 조회하고 PUT으로 토글하는 반복 패턴(조회+뮤테이션+무효화+에러토스트)을
 * 통합한 제네릭 팩토리. 옵트인 알림 토글 훅(`useGoalAchievementAlertsToggle` 등)이 이 위에서 필드명만 다르게 얹는다. */
export function useSettingsToggle({
  field,
  defaultValue,
  mutationFn,
  invalidate = invalidateSettingsData,
}: UseSettingsToggleOptions) {
  const qc = useQueryClient();
  const { data: settings } = useQuery(settingsQuery);

  const toggleMut = useMutation({
    mutationFn,
    onSuccess: () => {
      void invalidate(qc);
    },
    onError: (e) => toast(extractErrorMessage(e, "설정 저장에 실패했습니다"), "error"),
  });

  return {
    enabled: settings?.[field] ?? defaultValue,
    toggle: (enabled: boolean) => toggleMut.mutate(enabled),
    // 설정을 못 받았으면 기본값은 실제 상태가 아니다 — 누르지 못하게 막는다
    isPending: toggleMut.isPending || !settings,
  };
}
