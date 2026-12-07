import { useState } from "react";
import { TriangleAlert, Loader2 } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import { deleteAccount } from "@/api/auth";
import { useAuthStore } from "@/stores/authStore";
import { usePushNotificationStore } from "@/stores/pushNotificationStore";
import { useLogout } from "@/hooks/useLogout";
import { userScopedStorageKeys } from "@/constants/storageKeys";
import { INPUT_SM, LABEL_SM } from "@/constants/inputStyles";
import { extractErrorMessage } from "@/utils/error";
import { toast } from "@/utils/toast";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { storageRemove } from "@/utils/safeStorage";

interface Props {
  onClose: () => void;
}

export default function DeleteAccountModal({ onClose }: Props) {
  const logout = useLogout();
  const [password, setPassword] = useState("");
  const [deleteLogin, setDeleteLogin] = useState(false);

  const deleteMutation = useMutation({
    mutationFn: () => deleteAccount(password, deleteLogin),
    onSuccess: async (result) => {
      const userId = useAuthStore.getState().userId;
      if (userId) userScopedStorageKeys(userId).forEach(storageRemove);
      // 서버에서 토큰은 계정과 함께 지워졌다 — 로그아웃이 삭제된 계정으로 토큰 삭제를 다시 부르지 않게 한다
      usePushNotificationStore.getState().setStatus("idle");
      // 로그아웃과 같은 정리(쿼리·영속 캐시·인증 상태·동기화 상태·Supabase 세션)를 한 경로로 — 예전 사본은
      // 동기화 상태 초기화가 빠져 있었다(plans/117 C5)
      await logout();
      // 로그인 계정 삭제는 growlio 데이터 삭제 뒤에 한다 — 실패해도 탈퇴는 끝났고, 다시 로그인해 재시도하면 된다
      if (deleteLogin && !result?.login_account_deleted) {
        toast(
          "Growlio 데이터는 삭제됐지만 로그인 계정 삭제에 실패했습니다. 다시 로그인해 탈퇴를 한 번 더 진행해 주세요",
          "error",
        );
      } else {
        toast("회원 탈퇴가 완료되었습니다", "success");
      }
      onClose();
    },
    onError: (e) => toast(extractErrorMessage(e), "error"),
  });

  return (
    <Modal onClose={onClose} title="회원 탈퇴" size="sm">
      <ModalBody className="space-y-4">
        <div className="flex items-start gap-2 text-sm text-gray-700 dark:text-gray-200">
          <TriangleAlert size={18} className="text-red-500 mt-0.5 shrink-0" aria-hidden="true" />
          <p>
            탈퇴 시 계좌·거래내역·포트폴리오·리밸런싱 이력 등 저장된 모든 데이터가 영구적으로
            삭제되며 되돌릴 수 없습니다.
          </p>
        </div>

        <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-3 space-y-2">
          <label
            htmlFor="delete-account-login"
            className="flex items-start gap-2 text-sm font-medium text-gray-800 dark:text-gray-100"
          >
            <input
              id="delete-account-login"
              type="checkbox"
              checked={deleteLogin}
              onChange={(e) => setDeleteLogin(e.target.checked)}
              className="mt-0.5 h-4 w-4 shrink-0"
            />
            로그인 계정까지 삭제(완전 탈퇴)
          </label>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            {deleteLogin
              ? "같은 이메일·비밀번호로 Growlio와 nestlio 모두 로그인할 수 없게 됩니다. nestlio에 저장된 데이터는 nestlio에서 따로 정리해야 합니다."
              : "선택하지 않으면 로그인 계정은 nestlio와 함께 쓰므로 유지되고, 다시 로그인하면 빈 상태로 새로 시작합니다."}
          </p>
        </div>

        <div>
          <label htmlFor="delete-account-password" className={`block ${LABEL_SM} mb-1`}>
            비밀번호 확인
          </label>
          <input
            id="delete-account-password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={`w-full ${INPUT_SM}`}
            placeholder="비밀번호를 입력하세요"
          />
        </div>
      </ModalBody>
      <ModalFooter>
        <button
          type="button"
          onClick={onClose}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 px-4 py-2 text-sm border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-300 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors`}
        >
          취소
        </button>
        <button
          type="button"
          disabled={password.length === 0 || deleteMutation.isPending}
          onClick={() => deleteMutation.mutate()}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 gap-1 px-4 py-2 text-sm font-medium text-white bg-red-600 hover:bg-red-700 disabled:opacity-50 rounded-lg transition-colors`}
        >
          {deleteMutation.isPending && <Loader2 size={14} className="animate-spin" />}
          탈퇴하기
        </button>
      </ModalFooter>
    </Modal>
  );
}
