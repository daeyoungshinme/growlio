import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { AssetAccount } from "@/api/assets";

vi.mock("@/api/assets", () => ({
  updateTxImport: vi.fn(),
}));
vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));

import { updateTxImport } from "@/api/assets";
import TxImportSection from "@/components/assets/TxImportSection";
import TxImportDuplicateNotice from "@/components/assets/TxImportDuplicateNotice";
import { txDeleteConfirmMessage } from "@/constants/transaction";

const account = {
  id: "acc-1",
  name: "키움",
  asset_type: "STOCK_KIWOOM",
  data_source: "KIWOOM_API",
  tx_import_enabled: false,
  tx_import_since: null,
  tx_imported_at: null,
  tx_import_supported: true,
} as unknown as AssetAccount;

describe("TxImportSection (plans/203)", () => {
  beforeEach(() => {
    vi.mocked(updateTxImport).mockReset();
  });

  it("켜면 시작일과 함께 바로 저장한다", async () => {
    vi.mocked(updateTxImport).mockResolvedValue({
      ...account,
      tx_import_enabled: true,
      tx_import_since: "2026-12-01",
    });
    renderWithProviders(<TxImportSection account={account} />);
    fireEvent.change(screen.getByLabelText("연동 시작일"), { target: { value: "2026-12-01" } });
    fireEvent.click(screen.getByLabelText("입출금·배당 자동 가져오기"));
    await waitFor(() =>
      expect(vi.mocked(updateTxImport)).toHaveBeenCalledWith("acc-1", true, "2026-12-01"),
    );
    expect(screen.getByText(/PC 서버가 켜져 있을 때/)).toBeInTheDocument();
  });

  it("저장에 실패하면 체크를 되돌린다", async () => {
    vi.mocked(updateTxImport).mockRejectedValue(new Error("400"));
    renderWithProviders(<TxImportSection account={account} />);
    const box = screen.getByLabelText("입출금·배당 자동 가져오기");
    fireEvent.click(box);
    await waitFor(() => expect(box).not.toBeChecked());
  });

  it("한국투자는 국내 배당만 가져온다고 안내한다", () => {
    renderWithProviders(
      <TxImportSection account={{ ...account, asset_type: "STOCK_KIS", data_source: "KIS_API" }} />,
    );
    expect(screen.getByText(/국내 배당·분배금만/)).toBeInTheDocument();
    expect(screen.queryByText(/PC 서버가 켜져 있을 때/)).not.toBeInTheDocument();
  });
});

describe("TxImportDuplicateNotice", () => {
  it("시작일 이후 날짜만 안내한다", () => {
    const { rerender } = render(<TxImportDuplicateNotice since="2026-12-01" date="2026-11-30" />);
    expect(screen.queryByRole("note")).toBeNull();
    rerender(<TxImportDuplicateNotice since="2026-12-01" date="2026-12-01" />);
    expect(screen.getByRole("note")).toHaveTextContent("2026-12-01부터");
    rerender(<TxImportDuplicateNotice since={null} date="2026-12-05" />);
    expect(screen.queryByRole("note")).toBeNull();
  });
});

describe("txDeleteConfirmMessage", () => {
  it("자동 기록은 다시 가져오지 않는다고 알린다", () => {
    const tx = { transaction_date: "2026-12-01", transaction_type: "DEPOSIT", amount: 1000 };
    expect(txDeleteConfirmMessage(tx)).not.toContain("다시 가져오지");
    expect(txDeleteConfirmMessage({ ...tx, source: "BROKER" })).toContain("다시 가져오지");
  });
});
