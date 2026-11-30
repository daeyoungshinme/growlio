/**
 * 후보 ETF 편집기는 열고 난 뒤 다시 받은 목록에서만 편집한다 (plans/159 B4).
 * 캐시의 옛 목록으로 편집해 저장하면 백엔드가 방금 자동 추가한 ETF가 전체 교체로 지워진다.
 */
import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { QUERY_KEYS } from "@/constants/queryKeys";

vi.mock("@/api/settings", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/settings")>()),
  fetchSettings: vi.fn(),
}));
vi.mock("@/hooks/useCandidateOverlap", () => ({
  useCandidateOverlap: () => ({ data: undefined, isFetching: false }),
}));
vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));

import { fetchSettings } from "@/api/settings";
import { toast } from "@/utils/toast";
import GoalCandidateManagerModal from "@/components/rebalancing/GoalCandidateManagerModal";

const OLD = { ticker: "069500", name: "KODEX 200", market: "KOSPI", asset_class: "EQUITY" };
const AUTO_ADDED = {
  ticker: "360750",
  name: "TIGER 미국S&P500",
  market: "KOSPI",
  asset_class: "EQUITY",
};

describe("GoalCandidateManagerModal", () => {
  it("강제 재조회가 끝나기 전에는 옛 목록으로 편집하지 않는다", async () => {
    let resolve!: (v: unknown) => void;
    vi.mocked(fetchSettings).mockReturnValue(new Promise((r) => (resolve = r)) as never);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(QUERY_KEYS.settings, { goal_candidate_tickers: [OLD] });

    render(
      <QueryClientProvider client={qc}>
        <GoalCandidateManagerModal onClose={vi.fn()} />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "KODEX 200 제거" }));
    expect(toast).toHaveBeenCalledWith(
      expect.stringContaining("아직 불러오지 못했습니다"),
      "error",
    );
    expect(screen.queryByRole("button", { name: "저장" })).toBeNull();

    await act(async () => resolve({ goal_candidate_tickers: [OLD, AUTO_ADDED] }));
    fireEvent.click(await screen.findByRole("button", { name: "KODEX 200 제거" }));
    // 다시 받은 목록 기준 — 자동 추가분은 남는다
    expect(screen.getByText("TIGER 미국S&P500")).toBeInTheDocument();
    expect(screen.queryByText("KODEX 200")).toBeNull();
    expect(screen.getByRole("button", { name: "저장" })).toBeEnabled();
  });

  it("자산군 변경도 재조회 전에는 막는다 (plans/160 C1)", async () => {
    vi.mocked(toast).mockClear();
    let resolve!: (v: unknown) => void;
    vi.mocked(fetchSettings).mockReturnValue(new Promise((r) => (resolve = r)) as never);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(QUERY_KEYS.settings, { goal_candidate_tickers: [OLD] });

    render(
      <QueryClientProvider client={qc}>
        <GoalCandidateManagerModal onClose={vi.fn()} />
      </QueryClientProvider>,
    );

    fireEvent.change(screen.getByRole("combobox", { name: "KODEX 200 자산군" }), {
      target: { value: "BOND" },
    });
    expect(toast).toHaveBeenCalledWith(
      expect.stringContaining("아직 불러오지 못했습니다"),
      "error",
    );

    await act(async () => resolve({ goal_candidate_tickers: [OLD, AUTO_ADDED] }));
    // 옛 목록으로 만든 편집본이 없으니 자동 추가분이 그대로 보이고 저장할 변경도 없다
    expect(await screen.findByText("TIGER 미국S&P500")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "저장" })).toBeNull();
  });
});
