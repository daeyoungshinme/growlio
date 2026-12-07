import { ChartLine } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { getSupabase, consumePasswordRecovery } from "@/lib/supabase";
import { useAuthStore } from "@/stores/authStore";
import { useCapsLockWarning } from "@/hooks/useCapsLockWarning";
import { FORM_LABEL, INPUT_SM } from "@/constants/inputStyles";
import { REDIRECT_DELAY_MS } from "@/constants/timers";
import { toast } from "@/utils/toast";
import { TOUCH_HEIGHT_MIN, TOUCH_TARGET_MIN } from "@/constants/uiSizes";

import AuthLayout from "@/components/layout/AuthLayout";

// PASSWORD_RECOVERY 이벤트가 오지 않으면(만료·이미 쓴 링크, 다른 기기에서 연 링크) "확인 중"에 멈추지 않게
const RECOVERY_TIMEOUT_MS = 8000;

/** Supabase가 링크 오류를 쿼리(PKCE) 또는 해시(implicit)에 붙여 돌려보낸다 — 둘 다 본다 */
function hasRecoveryLinkError(): boolean {
  const hash = window.location.hash.startsWith("#")
    ? window.location.hash.slice(1)
    : window.location.hash;
  const hashParams = new URLSearchParams(hash);
  const searchParams = new URLSearchParams(window.location.search);
  return Boolean(
    searchParams.get("error") ??
    hashParams.get("error") ??
    searchParams.get("error_code") ??
    hashParams.get("error_code"),
  );
}

export default function ResetPasswordPage() {
  const navigate = useNavigate();

  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [success, setSuccess] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [sessionReady, setSessionReady] = useState(false);
  // 링크 오류는 마운트 시점 URL에 고정 — lazy 초기값으로 한 번만 읽는다
  const [linkFailed, setLinkFailed] = useState(hasRecoveryLinkError);
  const resetPassword = useAuthStore((s) => s.resetPassword);
  const { isCapsLockOn: isPasswordCapsLockOn, handleKeyEvent: handlePasswordKeyEvent } =
    useCapsLockWarning();
  const { isCapsLockOn: isConfirmCapsLockOn, handleKeyEvent: handleConfirmKeyEvent } =
    useCapsLockWarning();

  useEffect(() => {
    if (sessionReady || linkFailed) return;
    const timer = window.setTimeout(() => setLinkFailed(true), RECOVERY_TIMEOUT_MS);
    return () => window.clearTimeout(timer);
  }, [sessionReady, linkFailed]);

  useEffect(() => {
    // Supabase가 이메일 링크의 #access_token= 프래그먼트를 감지해 세션 설정
    let unsubscribe: (() => void) | undefined;
    let cancelled = false;

    void (async () => {
      const supabase = await getSupabase();
      if (cancelled) return;
      const { data: subscription } = supabase.auth.onAuthStateChange((event) => {
        if (event === "PASSWORD_RECOVERY") {
          setSessionReady(true);
        }
      });
      unsubscribe = () => subscription.subscription.unsubscribe();
      // 이 페이지가 구독하기 전에 부팅 시 클라이언트 초기화가 이벤트를 이미 발생시켰을 수 있다
      if (consumePasswordRecovery()) setSessionReady(true);
    })();

    return () => {
      cancelled = true;
      unsubscribe?.();
    };
  }, []);

  useEffect(() => {
    if (success) {
      const timer = setTimeout(() => navigate("/login"), REDIRECT_DELAY_MS);
      return () => clearTimeout(timer);
    }
  }, [success, navigate]);

  if (!sessionReady) {
    return (
      <AuthLayout>
        <div className="w-full max-w-sm bg-white dark:bg-gray-900 rounded-2xl shadow-xs border border-gray-200 dark:border-gray-700 p-6 sm:p-8 text-center">
          {linkFailed ? (
            <p role="alert" className="text-sm text-red-600 dark:text-red-400 mb-4">
              재설정 링크가 만료됐거나 이미 사용됐어요. 비밀번호 찾기에서 링크를 다시 받아 주세요.
            </p>
          ) : (
            <>
              <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
                비밀번호 재설정 링크를 확인 중입니다...
              </p>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                이메일의 재설정 링크를 클릭해 이 페이지에 접근해야 합니다.
              </p>
            </>
          )}
          <Link
            to="/forgot-password"
            className="block mt-4 text-sm text-blue-600 dark:text-blue-400 hover:underline"
          >
            {linkFailed ? "재설정 링크 다시 받기" : "비밀번호 찾기로 돌아가기"}
          </Link>
        </div>
      </AuthLayout>
    );
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");

    if (newPassword.length < 8) {
      setError("비밀번호는 8자 이상이어야 합니다.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("비밀번호가 일치하지 않습니다.");
      return;
    }

    setLoading(true);
    try {
      await resetPassword(newPassword);
      setSuccess(true);
    } catch (err: unknown) {
      const code = (err as { code?: string })?.code;
      const msg = (err as Error)?.message ?? "";
      if (
        code === "weak_password" ||
        msg.toLowerCase().includes("should not be too common") ||
        msg.toLowerCase().includes("data breach")
      ) {
        toast(
          "유출된 비밀번호입니다. 데이터 유출 사례에서 발견된 비밀번호는 사용할 수 없습니다.",
          "error",
        );
      } else {
        setError("비밀번호 변경에 실패했습니다. 다시 시도해주세요.");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout>
      <div className="w-full max-w-sm bg-white dark:bg-gray-900 rounded-2xl shadow-xs border border-gray-200 dark:border-gray-700 p-6 sm:p-8">
        <div className="flex items-center gap-2 mb-8 justify-center">
          <ChartLine className="text-blue-600 dark:text-blue-400" size={28} />
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-50">Growlio</h1>
        </div>

        <h2 className="text-base font-semibold text-gray-800 dark:text-gray-100 mb-1">
          새 비밀번호 설정
        </h2>
        <p className="text-sm text-gray-500 dark:text-gray-400 mb-6">
          새로 사용할 비밀번호를 입력해주세요.
        </p>

        {success ? (
          <div className="p-4 rounded-lg bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-700">
            <p className="text-sm text-green-700 dark:text-green-300 text-center">
              비밀번호가 변경되었습니다.
              <br />
              <span className="text-xs text-gray-500 dark:text-gray-400">
                3초 후 로그인 페이지로 이동합니다...
              </span>
            </p>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="reset-new-password" className={FORM_LABEL}>
                새 비밀번호
              </label>
              <input
                id="reset-new-password"
                autoComplete="new-password"
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                onKeyDown={handlePasswordKeyEvent}
                onKeyUp={handlePasswordKeyEvent}
                required
                placeholder="8자 이상"
                className={`w-full ${INPUT_SM}`}
              />
              {isPasswordCapsLockOn && (
                <p className="text-xs text-amber-600 dark:text-amber-400 mt-1">
                  Caps Lock이 켜져 있습니다
                </p>
              )}
            </div>
            <div>
              <label htmlFor="reset-confirm-password" className={FORM_LABEL}>
                비밀번호 확인
              </label>
              <input
                id="reset-confirm-password"
                autoComplete="new-password"
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                onKeyDown={handleConfirmKeyEvent}
                onKeyUp={handleConfirmKeyEvent}
                required
                placeholder="비밀번호 재입력"
                className={`w-full ${INPUT_SM}`}
              />
              {isConfirmCapsLockOn && (
                <p className="text-xs text-amber-600 dark:text-amber-400 mt-1">
                  Caps Lock이 켜져 있습니다
                </p>
              )}
            </div>

            {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}

            <button
              type="submit"
              disabled={loading}
              className={`${TOUCH_TARGET_MIN} w-full bg-blue-600 text-white rounded-lg py-2 text-sm font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors`}
            >
              {loading ? "변경 중..." : "비밀번호 변경"}
            </button>
          </form>
        )}

        {!success && (
          <p className="text-center text-xs text-gray-500 dark:text-gray-400 mt-6">
            <Link
              to="/login"
              className={`inline-flex items-center ${TOUCH_HEIGHT_MIN} hover:underline`}
            >
              로그인으로 돌아가기
            </Link>
          </p>
        )}
      </div>
    </AuthLayout>
  );
}
