import { apiGet, apiPost } from "./client";

export interface AuthMe {
  needs_password_reset?: boolean;
}

export interface AccountDeleteResult {
  login_account_deleted: boolean;
}

/** 회원 탈퇴. deleteLoginAccount면 nestlio와 함께 쓰는 로그인 계정까지 지운다(plans/191) */
export const deleteAccount = (password: string, deleteLoginAccount = false) =>
  apiPost<AccountDeleteResult>("/auth/account/delete", {
    password,
    delete_login_account: deleteLoginAccount,
  });

export const fetchAuthMe = () => apiGet<AuthMe>("/auth/me");

/** 앱 DB에 사용자 행을 만든다(이미 있으면 기존 반환 — 멱등). */
export const syncProfile = () => apiPost<void>("/auth/sync-profile", {});

export const markPasswordResetComplete = () => apiPost<void>("/auth/password-reset-complete");
