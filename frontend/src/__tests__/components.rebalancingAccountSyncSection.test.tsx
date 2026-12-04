import { describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { AssetAccount } from "@/api/assets";

const run = vi.hoisted(() => vi.fn(async () => true));

vi.mock("@/hooks/useSyncAccounts", () => ({
  useSyncAccounts: () => ({ state: "idle", run, runWithResult: vi.fn() }),
}));

import { RebalancingAccountSyncSection } from "@/components/rebalancing/RebalancingAccountSyncSection";

const accounts = [
  { id: "kis", name: "KIS 계좌", data_source: "KIS_API", asset_type: "STOCK_KIS" },
  {
    id: "kiwoom",
    name: "해외 키움",
    data_source: "KIWOOM_API",
    asset_type: "STOCK_KIWOOM",
    sync_paused: true,
  },
] as AssetAccount[];

describe("RebalancingAccountSyncSection — plans/173 B3", () => {
  it("이 서버가 동기화하지 않는 계좌는 고를 수 없고 기본 선택에서 빠진다", async () => {
    const onReanalyze = vi.fn();
    renderWithProviders(
      <RebalancingAccountSyncSection accounts={accounts} onReanalyze={onReanalyze} />,
    );

    const kiwoom = screen.getByRole("checkbox", { name: /해외 키움/ });
    expect(kiwoom).toBeDisabled();
    expect(kiwoom).not.toBeChecked();
    expect(screen.getByText("로컬 PC에서만")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "전체 선택" })).toBeChecked();

    fireEvent.click(screen.getByRole("button", { name: /선택 계좌 동기화 후 재분석/ }));
    await vi.waitFor(() => expect(onReanalyze).toHaveBeenCalled());
    expect(run).toHaveBeenCalledWith(["kis"]);
  });
});
