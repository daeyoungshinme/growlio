import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

vi.mock("@/hooks/useExchangeRate", () => ({ useExchangeRate: vi.fn(() => 1350) }));

import BankAccountModal from "@/components/assets/BankAccountModal";
import type { AssetAccount } from "@/api/assets";

function makeAccount(overrides: Partial<AssetAccount> = {}): AssetAccount {
  return {
    id: "bank-1",
    name: "생활비 통장",
    asset_type: "BANK_ACCOUNT",
    data_source: "MANUAL",
    institution: "은행",
    kis_account_no: null,
    kiwoom_account_no: null,
    is_mock_mode: false,
    manual_amount: 500000,
    manual_currency: "KRW",
    manual_updated_at: null,
    deposit_krw: 500000,
    deposit_usd: 0,
    real_estate_details: null,
    include_in_total: true,
    is_active: true,
    sort_order: 0,
    notes: null,
    created_at: "2026-01-01T00:00:00Z",
    has_own_kis_credentials: false,
    has_own_kiwoom_credentials: false,
    has_own_toss_credentials: false,
    ...overrides,
  } as AssetAccount;
}

function renderWithSubmit(initialAccount?: AssetAccount) {
  const onSubmit = vi.fn();
  render(
    <BankAccountModal
      initialAccount={initialAccount}
      onClose={vi.fn()}
      onSubmit={onSubmit}
      isLoading={false}
    />,
  );
  return onSubmit;
}

describe("BankAccountModal — 수정 시 예수금 전송 (plans/178 A2)", () => {
  it("잔액을 안 고친 수정은 예수금·합계를 보내지 않는다", () => {
    const onSubmit = renderWithSubmit(makeAccount());
    fireEvent.change(document.getElementById("bank-name")!, { target: { value: "새 이름" } });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));

    const payload = onSubmit.mock.calls[0]![0];
    expect(payload.name).toBe("새 이름");
    expect(payload).not.toHaveProperty("deposit_krw");
    expect(payload).not.toHaveProperty("deposit_usd");
    expect(payload).not.toHaveProperty("manual_amount");
  });

  it("잔액을 고치면 원화·달러·합계를 함께 보낸다", () => {
    const onSubmit = renderWithSubmit(makeAccount());
    fireEvent.change(screen.getByLabelText("잔액 (원)"), { target: { value: "400000" } });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));

    expect(onSubmit.mock.calls[0]![0]).toMatchObject({
      deposit_krw: 400000,
      deposit_usd: 0,
      manual_amount: 400000,
    });
  });

  it("새 계좌는 늘 예수금을 보낸다", () => {
    const onSubmit = renderWithSubmit();
    fireEvent.change(document.getElementById("bank-name")!, { target: { value: "통장" } });
    fireEvent.change(screen.getByLabelText("잔액 (원)"), { target: { value: "1000" } });
    fireEvent.click(screen.getByRole("button", { name: "추가" }));

    expect(onSubmit.mock.calls[0]![0]).toMatchObject({ deposit_krw: 1000, deposit_usd: 0 });
  });
});
