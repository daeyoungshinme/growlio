import { beforeEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { FxGainAccount, FxGainData } from "@/api/invest";

vi.mock("@/api/invest", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/invest")>()),
  fetchFxGain: vi.fn(),
}));
vi.mock("@/api/assets", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/assets")>()),
  updateFxAvgRate: vi.fn(),
}));

import { fetchFxGain } from "@/api/invest";
import { updateFxAvgRate, type AssetAccount } from "@/api/assets";
import { QUERY_KEYS } from "@/constants/queryKeys";
import FxGainCard from "@/components/invest/FxGainCard";
import FxAvgRateSection from "@/components/assets/FxAvgRateSection";

const meritz: FxGainAccount = {
  account_id: "m1",
  name: "메리츠",
  avg_rate: 1354.43,
  source: "BROKER",
  deposit_usd: 25_358,
  stock_usd: 88_562,
  deposit_gain_krw: -475_000,
  stock_gain_krw: -1_659_000,
  auto_supported: true,
  in_total: true,
};
const kis: FxGainAccount = {
  ...meritz,
  account_id: "k1",
  name: "한투",
  avg_rate: null,
  source: null,
  deposit_usd: 500,
  stock_usd: 0,
  deposit_gain_krw: null,
  stock_gain_krw: null,
  auto_supported: false,
};
const gain: FxGainData = {
  current_rate: 1335.7,
  avg_rate: 1354.43,
  deposit_usd: 25_358,
  stock_usd: 88_562,
  deposit_gain_krw: -475_000,
  stock_gain_krw: -1_659_000,
  total_gain_krw: -2_134_000,
  gain_pct: -1.38,
  missing_rate_count: 1,
  missing_rate_usd: 500,
  accounts: [meritz, kis],
};

describe("FxGainCard (plans/228)", () => {
  beforeEach(() => {
    vi.mocked(updateFxAvgRate).mockReset();
    localStorage.clear(); // 계좌 목록 접힘 상태가 앞 테스트에서 남지 않게
  });

  it("합계·예수금·주식 환차손익과 빠진 계좌를 보여 준다", async () => {
    vi.mocked(fetchFxGain).mockResolvedValue(gain);
    renderWithProviders(<FxGainCard />);
    expect(await screen.findAllByText(/213만/)).toHaveLength(2); // 합계 + 메리츠 행
    expect(screen.getByText(/달러 예수금/)).toBeInTheDocument();
    expect(screen.getByText(/미국 주식/)).toBeInTheDocument();
    expect(screen.getByText(/계좌 1개/)).toBeInTheDocument();
  });

  it("계좌 행은 예수금과 주식 매입금액을 나눠 보이고 0인 쪽은 뺀다 (plans/259)", async () => {
    vi.mocked(fetchFxGain).mockResolvedValue(gain);
    renderWithProviders(<FxGainCard />);
    expect(
      await screen.findByText(
        /^예수금 \$25,358 · 주식\(매입\) \$88,562 · 평균 1,354\.4원\(자동\)$/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/^예수금 \$500 · 평균 환율 없음$/)).toBeInTheDocument();
    expect(screen.queryByText(/\$113,920/)).not.toBeInTheDocument();
  });

  it("자동 계산되는 계좌는 입력 대신 동기화를 안내한다", async () => {
    vi.mocked(fetchFxGain).mockResolvedValue({
      ...gain,
      accounts: [{ ...kis, name: "키움", auto_supported: true }],
    });
    renderWithProviders(<FxGainCard />);
    expect(await screen.findByText(/동기화하면 환전 내역으로 자동 계산/)).toBeInTheDocument();
    expect(screen.queryByText(/환율을 입력하면 함께 계산/)).not.toBeInTheDocument();
  });

  it.each([
    [1335.7, { usd_krw: 1335.7, is_fallback: false }],
    [null, { usd_krw: 1300, is_fallback: true }],
  ])("받은 실환율(%s)로 앱 전역 환율을 맞춘다", async (rate, expected) => {
    vi.mocked(fetchFxGain).mockResolvedValue({ ...gain, current_rate: rate });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(
      QUERY_KEYS.exchangeRate,
      { usd_krw: 1300, is_fallback: true },
      { updatedAt: 1 },
    );
    render(
      <QueryClientProvider client={qc}>
        <FxGainCard />
      </QueryClientProvider>,
    );
    await screen.findByText(/달러 예수금/);
    await waitFor(() => expect(qc.getQueryData(QUERY_KEYS.exchangeRate)).toEqual(expected));
  });

  it("평균을 모르는 계좌에 바로 환율을 입력한다", async () => {
    vi.mocked(fetchFxGain).mockResolvedValue(gain);
    vi.mocked(updateFxAvgRate).mockResolvedValue({
      fx_avg_rate: 1380.5,
      fx_avg_rate_source: "MANUAL",
    } as AssetAccount);
    renderWithProviders(<FxGainCard />);
    fireEvent.click(await screen.findByRole("button", { name: "한투 평균 환율 입력" }));
    fireEvent.change(screen.getByLabelText("달러 평균 환전 환율"), { target: { value: "1380.5" } });
    fireEvent.click(screen.getByRole("button", { name: "환율 저장" }));
    await waitFor(() => expect(updateFxAvgRate).toHaveBeenCalledWith("k1", 1380.5));
  });

  it("직접 입력할 계좌가 없으면 계좌 목록을 접어 두고 누르면 펼친다 (plans/254)", async () => {
    vi.mocked(fetchFxGain).mockResolvedValue({
      ...gain,
      accounts: [meritz, { ...kis, name: "키움", auto_supported: true }],
    });
    renderWithProviders(<FxGainCard />);
    const toggle = await screen.findByRole("button", { name: /계좌별 보기 \(2개\)/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("메리츠")).not.toBeInTheDocument();
    fireEvent.click(toggle);
    expect(screen.getByText("메리츠")).toBeInTheDocument();
    expect(localStorage.getItem("growlio:fxGain:accountsOpen")).toBe("true");
  });

  it("직접 입력할 계좌가 있어도 사용자가 접어 둔 상태를 따른다", async () => {
    localStorage.setItem("growlio:fxGain:accountsOpen", "false");
    vi.mocked(fetchFxGain).mockResolvedValue(gain);
    renderWithProviders(<FxGainCard />);
    const toggle = await screen.findByRole("button", { name: /계좌별 보기/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "한투 평균 환율 입력" })).not.toBeInTheDocument();
  });

  it("실환율이 없으면 손익 대신 안내를 보여 준다", async () => {
    vi.mocked(fetchFxGain).mockResolvedValue({
      ...gain,
      current_rate: null,
      total_gain_krw: null,
      deposit_gain_krw: null,
      stock_gain_krw: null,
      gain_pct: null,
    });
    renderWithProviders(<FxGainCard />);
    expect(await screen.findByText(/현재 환율을 불러오지 못해/)).toBeInTheDocument();
  });
});

describe("FxAvgRateSection", () => {
  beforeEach(() => vi.mocked(updateFxAvgRate).mockReset());

  it("범위 밖 환율은 저장할 수 없다", () => {
    renderWithProviders(
      <FxAvgRateSection accountId="k1" rate={null} source={null} autoSupported={false} />,
    );
    fireEvent.change(screen.getByLabelText("달러 평균 환전 환율"), { target: { value: "13" } });
    expect(screen.getByRole("button", { name: "환율 저장" })).toBeDisabled();
    expect(screen.getByText(/사이로 입력해 주세요/)).toBeInTheDocument();
  });

  it("직접 입력한 메리츠 계좌는 자동 계산으로 되돌린다", async () => {
    vi.mocked(updateFxAvgRate).mockResolvedValue({
      fx_avg_rate: null,
      fx_avg_rate_source: null,
    } as AssetAccount);
    renderWithProviders(
      <FxAvgRateSection accountId="m1" rate={1300} source="MANUAL" autoSupported />,
    );
    fireEvent.click(screen.getByRole("button", { name: "자동 계산으로 되돌리기" }));
    await waitFor(() => expect(updateFxAvgRate).toHaveBeenCalledWith("m1", null));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "자동 계산으로 되돌리기" })).toBeNull(),
    );
  });
});
