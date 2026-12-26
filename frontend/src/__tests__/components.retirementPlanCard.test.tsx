import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { DCAAnalysisData } from "@/api/invest";
import type { SettingsData } from "@/api/settings";

const fetchSettings = vi.fn();
const updateGoalSettings = vi.fn();
vi.mock("@/api/settings", () => ({
  fetchSettings: (...args: unknown[]) => fetchSettings(...args),
  updateGoalSettings: (...args: unknown[]) => updateGoalSettings(...args),
}));
const invalidateDcaData = vi.fn().mockResolvedValue(undefined);
const invalidateSettingsData = vi.fn().mockResolvedValue(undefined);
vi.mock("@/utils/queryInvalidation", () => ({
  invalidateDcaData: (...args: unknown[]) => invalidateDcaData(...args),
  invalidateSettingsData: (...args: unknown[]) => invalidateSettingsData(...args),
}));
vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));
// 은퇴까지 정확히 240개월이 되도록 오늘을 고정한다
vi.mock("@/utils/format", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/utils/format")>()),
  localToday: () => "2026-12-14",
}));

import RetirementPlanCard from "@/components/invest/RetirementPlanCard";

function makeSettings(overrides: Partial<SettingsData> = {}) {
  return {
    goal_amount: 500_000_000,
    retirement_target_year: 2046,
    birth_year: 1986,
    retirement_monthly_expense_krw: 3_000_000,
    retirement_inflation_pct: null,
    retirement_post_return_pct: null,
    retirement_end_age: null,
    retirement_pension_monthly_krw: null,
    retirement_pension_start_age: null,
    ...overrides,
  } as SettingsData;
}

const ANALYSIS = {
  settings: {
    monthly_deposit_amount: 1_000_000,
    goal_annual_return_pct: 6,
    goal_amount: 500_000_000,
    goal_start_date: "2024-01-01",
    goal_initial_amount: null,
  },
  goal_timeline: { current_assets_krw: 100_000_000 },
  is_configured: true,
} as unknown as DCAAnalysisData;

const render = () => renderWithProviders(<RetirementPlanCard analysis={ANALYSIS} />);
/** 생활비 표·물가 민감도·가정 설명은 "자세히 보기" 안(plans/267 B4) */
const openDetail = async () =>
  fireEvent.click(await screen.findByRole("button", { name: /자세히 보기/ }));

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  updateGoalSettings.mockResolvedValue({});
});

describe("RetirementPlanCard", () => {
  it("물가를 반영한 월 생활비와 필요 자금, 목표와의 차이를 보여준다", async () => {
    fetchSettings.mockResolvedValue(makeSettings());
    render();
    expect(await screen.findByText(/2046년 은퇴\(60세\) 때 월 생활비/)).toBeInTheDocument();
    expect(screen.getAllByText("492만원").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/^14\.3\d억원$/).length).toBeGreaterThan(0);
    expect(screen.getByText(/필요 자금보다 .*적어요/)).toBeInTheDocument();
    expect(screen.getByText(/억원 부족해요/)).toBeInTheDocument();
    expect(screen.getByText(/더 적립/)).toBeInTheDocument();
    // 표·민감도는 기본 접힘
    expect(screen.queryByText("물가 연 2.5% (현재 가정)")).not.toBeInTheDocument();
    await openDetail();
    expect(screen.getByText("물가 연 2.5% (현재 가정)")).toBeInTheDocument();
    expect(screen.queryByText("연금 빼고")).not.toBeInTheDocument();
  });

  it("연금을 넣으면 연금 뺀 금액 열이 보인다", async () => {
    fetchSettings.mockResolvedValue(makeSettings({ retirement_pension_monthly_krw: 1_000_000 }));
    render();
    await openDetail();
    expect(await screen.findByText("연금 빼고")).toBeInTheDocument();
    expect(screen.getByText(/연금은 65세부터 월 100만원/)).toBeInTheDocument();
  });

  it("적립 계획이 없으면 필요 자금만 보여준다", async () => {
    fetchSettings.mockResolvedValue(makeSettings({ goal_amount: null }));
    renderWithProviders(<RetirementPlanCard analysis={undefined} />);
    expect(await screen.findByText("미설정")).toBeInTheDocument();
    expect(screen.getByText(/적립 계획을 설정하면/)).toBeInTheDocument();
    expect(screen.queryByText("지금 속도로 모을 금액")).not.toBeInTheDocument();
  });

  it("생활비가 없으면 입력을 안내하고, 은퇴 연도가 지났으면 다시 입력하게 한다", async () => {
    fetchSettings.mockResolvedValue(makeSettings({ retirement_monthly_expense_krw: null }));
    const first = render();
    expect(await screen.findByText(/월 생활비를 입력하면/)).toBeInTheDocument();
    first.unmount();

    fetchSettings.mockResolvedValue(makeSettings({ retirement_target_year: 2025 }));
    render();
    expect(await screen.findByText(/은퇴 연도\(2025년\)가 지났어요/)).toBeInTheDocument();
  });

  it("설정 조회가 실패하면 입력 폼 대신 다시 시도를 보여준다", async () => {
    fetchSettings.mockRejectedValue(new Error("fail"));
    render();
    expect(await screen.findByText("은퇴 설정을 불러오지 못했습니다.")).toBeInTheDocument();
    expect(screen.queryByText("입력하기")).not.toBeInTheDocument();
  });

  it("목표 금액 적용은 확인한 뒤에만 저장한다", async () => {
    fetchSettings.mockResolvedValue(makeSettings());
    render();
    fireEvent.click(await screen.findByText("필요 자금을 목표 금액으로 적용"));
    expect(updateGoalSettings).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "적용" }));
    await waitFor(() => expect(updateGoalSettings).toHaveBeenCalledTimes(1));
    const [payload] = updateGoalSettings.mock.calls[0] as [{ goal_amount: number }];
    expect(Object.keys(payload)).toEqual(["goal_amount"]);
    expect(payload.goal_amount % 10_000).toBe(0);
    expect(payload.goal_amount / 1e8).toBeCloseTo(14.35, 1);
    await waitFor(() =>
      expect(invalidateDcaData).toHaveBeenCalledWith(expect.anything(), {
        goalRecommendation: true,
      }),
    );
  });

  it("목표가 필요 자금과 1% 안쪽이면 적용 버튼을 감춘다", async () => {
    fetchSettings.mockResolvedValue(makeSettings({ goal_amount: 1_436_000_000 }));
    render();
    expect(await screen.findByText("필요 자금과 비슷해요")).toBeInTheDocument();
    expect(screen.queryByText("필요 자금을 목표 금액으로 적용")).not.toBeInTheDocument();
  });

  it("바뀐 칸만 저장하고 설정만 다시 받는다", async () => {
    fetchSettings.mockResolvedValue(makeSettings());
    render();
    fireEvent.click(await screen.findByText("설정 편집"));
    fireEvent.change(await screen.findByLabelText(/은퇴 후 월 생활비/), {
      target: { value: "3500000" },
    });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(updateGoalSettings).toHaveBeenCalledWith({
        retirement_monthly_expense_krw: 3_500_000,
      }),
    );
    await waitFor(() => expect(invalidateSettingsData).toHaveBeenCalled());
    expect(invalidateDcaData).not.toHaveBeenCalled();
  });

  it("은퇴 연도를 바꾸면 추천까지 무효화하고, 지운 가정값은 null로 보낸다", async () => {
    fetchSettings.mockResolvedValue(makeSettings({ retirement_end_age: 95 }));
    render();
    fireEvent.click(await screen.findByText("설정 편집"));
    fireEvent.change(await screen.findByLabelText(/은퇴 연도/), { target: { value: "2050" } });
    fireEvent.change(screen.getByLabelText(/몇 세까지/), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(updateGoalSettings).toHaveBeenCalledWith({
        retirement_target_year: 2050,
        retirement_end_age: null,
      }),
    );
    await waitFor(() => expect(invalidateDcaData).toHaveBeenCalled());
  });

  it("종료 나이가 은퇴 나이보다 많지 않으면 저장하지 않는다", async () => {
    fetchSettings.mockResolvedValue(makeSettings());
    render();
    fireEvent.click(await screen.findByText("설정 편집"));
    fireEvent.change(await screen.findByLabelText(/몇 세까지/), { target: { value: "60" } });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByText("은퇴 나이(60세)보다 많아야 해요")).toBeInTheDocument();
    expect(updateGoalSettings).not.toHaveBeenCalled();
  });

  describe("입력한 뒤 물가 반영", () => {
    // 2년 전 입력: 300만 → 315만, 100만 → 105만
    const OLD = {
      retirement_expense_set_on: "2024-12-14",
      retirement_pension_monthly_krw: 1_000_000,
      retirement_pension_set_on: "2024-12-14",
    };

    async function openEdit() {
      fireEvent.click(await screen.findByText("설정 편집"));
      return screen.findByLabelText(/은퇴 후 월 생활비/);
    }
    const save = () => fireEvent.click(screen.getByRole("button", { name: "저장" }));

    it("카드와 편집 창이 같은 금액을 보여주고 무엇을 올렸는지 알린다", async () => {
      fetchSettings.mockResolvedValue(makeSettings(OLD));
      render();
      expect(await screen.findByText(/지금 물가로 315만원/)).toBeInTheDocument();
      expect(
        screen.getByText(/생활비 300만원\(2024년 12월 입력\) → 315만원, 연금 100만원/),
      ).toBeInTheDocument();
      expect(await openEdit()).toHaveValue(3_150_000);
      expect(screen.getByLabelText(/월 예상 연금/)).toHaveValue(1_050_000);
    });

    it("방금 입력했으면 안내를 띄우지 않는다", async () => {
      fetchSettings.mockResolvedValue(makeSettings({ retirement_expense_set_on: "2026-12-14" }));
      render();
      expect(await screen.findByText(/지금 물가로 300만원/)).toBeInTheDocument();
      expect(screen.queryByText(/입력한 뒤 오른 물가/)).not.toBeInTheDocument();
    });

    it("만원 미만만 올라 같은 숫자로 보이면 올랐다고 안내하지 않는다", async () => {
      // 1,236,000 → 1,240,000: 둘 다 "124만원"
      fetchSettings.mockResolvedValue(
        makeSettings({
          retirement_expense_set_on: "2026-12-14",
          retirement_pension_monthly_krw: 1_236_000,
          retirement_pension_set_on: "2026-10-14",
        }),
      );
      render();
      await openDetail();
      expect(await screen.findByText(/연금은 65세부터 월 124만원/)).toBeInTheDocument();
      expect(screen.queryByText(/입력한 뒤 오른 물가/)).not.toBeInTheDocument();
    });

    it("다른 칸만 고치면 금액을 보내지 않는다(기준일 유지)", async () => {
      fetchSettings.mockResolvedValue(makeSettings(OLD));
      render();
      await openEdit();
      fireEvent.change(screen.getByLabelText(/몇 세까지/), { target: { value: "95" } });
      save();
      await waitFor(() =>
        expect(updateGoalSettings).toHaveBeenCalledWith({ retirement_end_age: 95 }),
      );
    });

    it("처음 입력한 금액으로 되돌려도 오늘 기준으로 저장한다", async () => {
      fetchSettings.mockResolvedValue(makeSettings(OLD));
      render();
      fireEvent.change(await openEdit(), { target: { value: "3000000" } });
      save();
      await waitFor(() =>
        expect(updateGoalSettings).toHaveBeenCalledWith({
          retirement_monthly_expense_krw: 3_000_000,
        }),
      );
    });

    it("물가상승률을 바꾸면 창에 보이던 금액을 함께 보낸다", async () => {
      fetchSettings.mockResolvedValue(makeSettings(OLD));
      render();
      await openEdit();
      fireEvent.change(screen.getByLabelText(/물가상승률/), { target: { value: "5" } });
      save();
      await waitFor(() =>
        expect(updateGoalSettings).toHaveBeenCalledWith({
          retirement_inflation_pct: 5,
          retirement_monthly_expense_krw: 3_150_000,
          retirement_pension_monthly_krw: 1_050_000,
        }),
      );
    });
  });
});
