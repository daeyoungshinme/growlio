import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/api/auth", () => ({
  deleteAccount: vi.fn(),
}));

const { mockSupabaseAuth } = vi.hoisted(() => ({
  mockSupabaseAuth: {
    signOut: vi.fn().mockResolvedValue({ error: null }),
    getSession: vi.fn().mockResolvedValue({ data: { session: null } }),
    onAuthStateChange: vi.fn(() => ({ data: { subscription: { unsubscribe: vi.fn() } } })),
  },
}));

vi.mock("@/lib/supabase", () => ({
  getSupabase: async () => ({ auth: mockSupabaseAuth }),
}));

vi.mock("@/api/client", () => ({
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn(), patch: vi.fn() },
}));

vi.mock("@/utils/toast", () => ({
  toast: vi.fn(),
}));

import DeleteAccountModal from "@/components/settings/DeleteAccountModal";
import { deleteAccount } from "@/api/auth";
import { toast } from "@/utils/toast";
import { useAuthStore } from "@/stores/authStore";

function renderModal(onClose = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const clearSpy = vi.spyOn(qc, "clear");
  render(
    <QueryClientProvider client={qc}>
      <DeleteAccountModal onClose={onClose} />
    </QueryClientProvider>,
  );
  return { onClose, clearSpy };
}

describe("DeleteAccountModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAuthStore.setState({
      isAuthenticated: true,
      userId: "user-1",
      email: "user@example.com",
      needsPasswordReset: false,
    });
  });

  it("경고 문구와 비밀번호 입력 필드를 렌더링한다", () => {
    renderModal();
    expect(screen.getByText(/영구적으로/)).toBeInTheDocument();
    expect(screen.getByLabelText("비밀번호 확인")).toBeInTheDocument();
  });

  it("비밀번호를 입력하지 않으면 탈퇴하기 버튼이 비활성화된다", () => {
    renderModal();
    expect(screen.getByRole("button", { name: /탈퇴하기/ })).toBeDisabled();
  });

  it("취소 버튼을 클릭하면 onClose가 호출된다", () => {
    const { onClose } = renderModal();
    fireEvent.click(screen.getByRole("button", { name: "취소" }));
    expect(onClose).toHaveBeenCalled();
  });

  it("탈퇴 성공 시 세션을 정리하고 인증 상태를 초기화한다", async () => {
    vi.mocked(deleteAccount).mockResolvedValue({ login_account_deleted: false });
    localStorage.setItem("growlio:goal-wizard-auto-shown:user-1", "true");
    const { onClose, clearSpy } = renderModal();

    fireEvent.change(screen.getByLabelText("비밀번호 확인"), {
      target: { value: "correct-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: /탈퇴하기/ }));

    await waitFor(() => {
      expect(deleteAccount).toHaveBeenCalledWith("correct-password", false);
    });
    await waitFor(() => {
      expect(useAuthStore.getState().isAuthenticated).toBe(false);
    });
    expect(clearSpy).toHaveBeenCalled();
    expect(mockSupabaseAuth.signOut).toHaveBeenCalled();
    // plans/117 C5: 탈퇴한 사용자의 기기 키도 지운다
    expect(localStorage.getItem("growlio:goal-wizard-auto-shown:user-1")).toBeNull();
    expect(toast).toHaveBeenCalledWith("회원 탈퇴가 완료되었습니다", "success");
    expect(onClose).toHaveBeenCalled();
  });

  it("완전 탈퇴를 고르면 로그인 계정 삭제를 요청하고 경고 문구를 바꾼다 (plans/191)", async () => {
    vi.mocked(deleteAccount).mockResolvedValue({ login_account_deleted: true });
    renderModal();
    expect(screen.getByText(/로그인 계정은 nestlio와 함께 쓰므로 유지/)).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/로그인 계정까지 삭제/));
    expect(screen.getByText(/nestlio 모두 로그인할 수 없게/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("비밀번호 확인"), { target: { value: "pw" } });
    fireEvent.click(screen.getByRole("button", { name: /탈퇴하기/ }));

    await waitFor(() => expect(deleteAccount).toHaveBeenCalledWith("pw", true));
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith("회원 탈퇴가 완료되었습니다", "success"),
    );
  });

  it("로그인 계정 삭제만 실패하면 다시 로그인해 재시도하라고 안내한다", async () => {
    vi.mocked(deleteAccount).mockResolvedValue({ login_account_deleted: false });
    renderModal();
    fireEvent.click(screen.getByLabelText(/로그인 계정까지 삭제/));
    fireEvent.change(screen.getByLabelText("비밀번호 확인"), { target: { value: "pw" } });
    fireEvent.click(screen.getByRole("button", { name: /탈퇴하기/ }));

    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith(
        expect.stringContaining("로그인 계정 삭제에 실패"),
        "error",
      ),
    );
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
  });

  it("탈퇴 실패 시 에러 토스트를 표시하고 로그인 상태를 유지한다", async () => {
    vi.mocked(deleteAccount).mockRejectedValue({
      response: { data: { detail: "비밀번호가 올바르지 않습니다" } },
    });
    renderModal();

    fireEvent.change(screen.getByLabelText("비밀번호 확인"), {
      target: { value: "wrong-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: /탈퇴하기/ }));

    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith("비밀번호가 올바르지 않습니다", "error");
    });
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
  });
});
