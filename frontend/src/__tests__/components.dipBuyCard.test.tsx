import { describe, it, expect, vi, beforeAll, beforeEach } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { DipBuyRule, DipBuyStatus } from "@/api/dipBuy";

vi.mock("@/api/dipBuy", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/dipBuy")>()),
  fetchDipBuyStatus: vi.fn(),
  completeDipBuy: vi.fn().mockResolvedValue(undefined),
  upsertDipBuySettings: vi.fn().mockResolvedValue(undefined),
  createDipBuyRule: vi.fn().mockResolvedValue(undefined),
  updateDipBuyRule: vi.fn().mockResolvedValue(undefined),
  deleteDipBuyRule: vi.fn().mockResolvedValue(undefined),
}));
vi.mock("@/utils/toast", () => ({ toast: vi.fn() }));
vi.mock("@/api/assets", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/assets")>()),
  fetchAccounts: vi.fn().mockResolvedValue([]),
}));
vi.mock("@/hooks/useExchangeRate", () => ({ useExchangeRate: () => 1400 }));

import {
  completeDipBuy,
  createDipBuyRule,
  fetchDipBuyStatus,
  upsertDipBuySettings,
} from "@/api/dipBuy";
import { fetchAccounts, type AssetAccount } from "@/api/assets";
import DipBuyCard from "@/components/invest/DipBuyCard";

const rule = (over: Partial<DipBuyRule> = {}): DipBuyRule => ({
  id: "rule-qqq",
  index_ticker: "QQQ",
  allocation_pct: 60,
  is_active: true,
  base_krw: 6_000_000,
  spent_krw: 0,
  remaining_krw: 6_000_000,
  tiers: [
    {
      tier: 0,
      drawdown_pct: 10,
      ratio_pct: 20,
      amount_krw: 1_200_000,
      state: "DUE",
      done_amount_krw: null,
    },
    {
      tier: 1,
      drawdown_pct: 20,
      ratio_pct: 30,
      amount_krw: 1_800_000,
      state: "WAITING",
      done_amount_krw: null,
    },
    {
      tier: 2,
      drawdown_pct: 30,
      ratio_pct: 50,
      amount_krw: 3_000_000,
      state: "WAITING",
      done_amount_krw: null,
    },
  ],
  drawdown_pct: -12.3,
  due_amount_krw: 1_200_000,
  due_tiers: [0],
  etfs: [
    {
      ticker: "QQQ",
      name: "Invesco QQQ",
      market: "NASDAQ",
      price_krw: 750_000,
      shares: 1,
      amount_krw: 750_000,
      amount_usd: 500,
      price_usd: 500,
      tier_price_krw: [770_000, 684_000, 599_000],
      tier_price_usd: [513.33, 456.0, 399.33],
    },
    {
      ticker: "133690",
      name: "TIGER 미국나스닥100",
      market: "KOSPI",
      price_krw: 130_000,
      shares: 9,
      amount_krw: 1_170_000,
      amount_usd: null,
      tier_price_krw: [133_400, 118_600, 103_800],
      tier_price_usd: null,
    },
  ],
  ...over,
});

const status = (over: Partial<DipBuyStatus> = {}): DipBuyStatus => ({
  settings: { reserve_krw: 10_000_000, notify_mode: "ON_REACH", notify_day: null, is_active: true },
  rules: [rule()],
  next_notify_date: null,
  due_amount_krw: 1_200_000,
  dca_held_portfolios: [],
  has_candidates: true,
  index_drawdowns: { QQQ: -12.3, SPY: -8.4 },
  reset_drawdown_pct: 3,
  ...over,
});

const renderCard = () =>
  renderWithProviders(
    <MemoryRouter>
      <DipBuyCard />
    </MemoryRouter>,
  );

describe("DipBuyCard", () => {
  // 설정·규칙 모달은 lazy — 첫 로드가 느린 환경(커버리지)에서도 열자마자 찾도록 미리 받아 둔다
  beforeAll(async () => {
    await Promise.all([
      import("@/components/invest/DipBuySettingsModal"),
      import("@/components/invest/DipBuyRuleModal"),
    ]);
  });

  beforeEach(() => vi.clearAllMocks());

  it("여윳돈·알림 방식과 규칙별 구간·추매 금액·ETF 대안을 보여준다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(status());
    renderCard();
    expect(await screen.findByText("추매 120만원")).toBeInTheDocument();
    expect(screen.getByText("남은 여윳돈 1,000만원")).toBeInTheDocument();
    expect(screen.getByText(/알림: 구간 도달 다음 날 아침/)).toBeInTheDocument();
    expect(screen.getByText("-12.3%")).toBeInTheDocument();
    expect(screen.getByText("지금 추매")).toBeInTheDocument();
    expect(screen.getAllByText("대기")).toHaveLength(2);
    expect(screen.getByText("계좌에 맞는 ETF 하나로 사세요")).toBeInTheDocument();
    // 이름만 줄임표 대상 — 주수가 이름과 함께 잘리면 몇 주를 살지 알 수 없다(plans/221)
    expect(screen.getByText("Invesco QQQ")).toHaveClass("truncate");
    expect(screen.getByText("1주")).not.toHaveClass("truncate");
    expect(screen.getByText("9주")).toBeInTheDocument();
    expect(screen.getByText(/약 \$500/)).toBeInTheDocument();
  });

  it("ETF마다 1주당 가격을 보여준다 — 해외는 달러와 원화, 국내는 원화(만원 축약 없이)", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(status());
    renderCard();
    expect(await screen.findByText("1주 $500.00 · 750,000원")).toBeInTheDocument();
    expect(screen.getByText("1주 130,000원")).toBeInTheDocument();
  });

  it("해외 ETF 달러 1주가가 없으면(실환율 없음·옛 응답) 원화 1주가만 보여준다", async () => {
    const base = rule();
    const etfs = base.etfs.map((e) => ({
      ...e,
      amount_usd: null,
      price_usd: undefined,
      tier_price_usd: undefined,
    }));
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(status({ rules: [{ ...base, etfs }] }));
    renderCard();
    expect(await screen.findByText("1주 750,000원")).toBeInTheDocument();
    expect(screen.queryByText(/\$/)).not.toBeInTheDocument();
    expect(
      screen.getByText("1주 Invesco QQQ 약 770,000원 · TIGER 미국나스닥100 약 133,400원"),
    ).toBeInTheDocument();
  });

  it("구간 행마다 도달 시 예상 1주가를 보여준다 — 해외는 달러, 국내는 원화", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(status());
    renderCard();
    expect(
      await screen.findByText("1주 Invesco QQQ 약 $513.33 · TIGER 미국나스닥100 약 133,400원"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("1주 Invesco QQQ 약 $456.00 · TIGER 미국나스닥100 약 118,600원"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("1주 Invesco QQQ 약 $399.33 · TIGER 미국나스닥100 약 103,800원"),
    ).toBeInTheDocument();
    expect(screen.getByText(/계산한 추정이에요/)).toBeInTheDocument();
  });

  it("옛 응답처럼 구간별 1주가가 없으면 구간 행에 가격 줄을 그리지 않는다", async () => {
    const base = rule();
    const etfs = base.etfs.map(({ tier_price_krw: _k, tier_price_usd: _u, ...e }) => e);
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(status({ rules: [{ ...base, etfs }] }));
    renderCard();
    expect(await screen.findByText("추매 120만원")).toBeInTheDocument();
    expect(screen.queryByText(/계산한 추정이에요/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^1주 Invesco/)).not.toBeInTheDocument();
  });

  it("매달 정한 날 방식이면 다음 알림일을 보여준다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({
        settings: { reserve_krw: 1e7, notify_mode: "MONTHLY_DAY", notify_day: 25, is_active: true },
        next_notify_date: "2026-11-25",
      }),
    );
    renderCard();
    expect(await screen.findByText(/알림: 매달 25일 · 다음 11월 25일\(수\)/)).toBeInTheDocument();
  });

  it("'추매했어요'는 산 금액을 확인받고 그 규칙에 기록한다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(status());
    renderCard();
    fireEvent.click(await screen.findByRole("button", { name: "추매했어요" }));
    const input = screen.getByLabelText("산 금액 (원)");
    expect(input).toHaveValue("1200000");
    fireEvent.change(input, { target: { value: "1,170,000" } });
    fireEvent.click(screen.getByRole("button", { name: "기록하기" }));
    await waitFor(() => expect(completeDipBuy).toHaveBeenCalledWith("rule-qqq", 1_170_000, null));
  });

  it("기록 요청 중엔 '기록하기'를 다시 눌러도 한 번만 보낸다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(status());
    vi.mocked(completeDipBuy).mockReturnValue(new Promise(() => {}) as never);
    renderCard();
    fireEvent.click(await screen.findByRole("button", { name: "추매했어요" }));
    fireEvent.click(screen.getByRole("button", { name: "기록하기" }));
    const pending = await screen.findByRole("button", { name: "기록 중..." });
    expect(pending).toBeDisabled();
    fireEvent.click(pending);
    expect(completeDipBuy).toHaveBeenCalledTimes(1);
  });

  it("추매 구간이 없으면 회복 기준을 안내한다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({
        rules: [rule({ due_amount_krw: 0, due_tiers: [], etfs: [], drawdown_pct: -4 })],
        due_amount_krw: 0,
      }),
    );
    renderCard();
    expect(await screen.findByText(/지금은 추매할 구간이 없어요/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "추매했어요" })).not.toBeInTheDocument();
  });

  it("규칙별 회복 기준이 있으면 그 값으로 안내한다(얕은 첫 구간)", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({
        rules: [
          rule({
            due_amount_krw: 0,
            due_tiers: [],
            etfs: [],
            drawdown_pct: -0.5,
            reset_drawdown_pct: 1,
          }),
        ],
        due_amount_krw: 0,
      }),
    );
    renderCard();
    expect(await screen.findByText(/고점 대비 −1% 이내로 회복하면/)).toBeInTheDocument();
  });

  it("추천 후보에 그 지수 ETF가 없으면 후보 관리 링크를 보여준다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({ rules: [rule({ etfs: [] })], has_candidates: false }),
    );
    renderCard();
    expect(await screen.findByRole("link", { name: "후보 ETF 관리" })).toHaveAttribute(
      "href",
      expect.stringContaining("gmode=%EC%B6%94%EC%B2%9C"),
    );
  });

  it("전술 방어 국면으로 적립 자동매수가 보류 중이면 함께 안내한다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({ dca_held_portfolios: ["나스닥 적립"] }),
    );
    renderCard();
    expect(
      await screen.findByText(/나스닥 적립 적립 자동매수는 전술 방어 국면이라 보류 중/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "전술 국면 보기" })).toBeInTheDocument();
  });

  it("여윳돈이 없으면 여윳돈 정하기로 알림 방식과 함께 저장한다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({ settings: null, rules: [], due_amount_krw: 0 }),
    );
    renderCard();
    fireEvent.click(await screen.findByRole("button", { name: "여윳돈 정하기" }));
    fireEvent.change(await screen.findByLabelText("추매용 여윳돈 (원)"), {
      target: { value: "10000000" },
    });
    fireEvent.click(screen.getByRole("button", { name: "매달 정한 날" }));
    fireEvent.change(screen.getByLabelText("매달 알림일"), { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(upsertDipBuySettings).toHaveBeenCalledWith({
        reserve_krw: 10_000_000,
        notify_mode: "MONTHLY_DAY",
        notify_day: 10,
        is_active: true,
        reserve_source: "MANUAL",
        reserve_account_ids: [],
        reserve_keep_krw: 0,
      }),
    );
  });

  const TIERS = [
    { drawdown_pct: 10, ratio_pct: 20 },
    { drawdown_pct: 20, ratio_pct: 30 },
    { drawdown_pct: 30, ratio_pct: 50 },
  ];

  it("규칙이 없는 지수도 낙폭과 함께 칸을 보여주고 남은 배분으로 추가한다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(status());
    renderCard();
    fireEvent.click(await screen.findByRole("button", { name: "S&P500 (SPY) 규칙 추가" }));
    expect(await screen.findByText("-8.4%")).toBeInTheDocument();
    expect(await screen.findByLabelText("여윳돈 배분 (%)")).toHaveValue("40");
    expect(screen.queryByText(/다른 규칙 배분이 줄어요/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(createDipBuyRule).toHaveBeenCalledWith({
        index_ticker: "SPY",
        allocation_pct: 40,
        tiers: TIERS,
        is_active: true,
        shrink_others: false,
      }),
    );
  });

  it("SPY가 100%여도 QQQ 칸이 보이고, 추가하면 SPY 배분을 비율대로 줄인다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({
        rules: [rule({ id: "rule-spy", index_ticker: "SPY", allocation_pct: 100 })],
      }),
    );
    renderCard();
    expect(await screen.findByText("나스닥100 (QQQ)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "나스닥100 (QQQ) 규칙 추가" }));
    expect(await screen.findByLabelText("여윳돈 배분 (%)")).toHaveValue("50");
    expect(
      screen.getByText("다른 규칙 배분이 줄어요: S&P500 (SPY) 100% → 50%"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(createDipBuyRule).toHaveBeenCalledWith({
        index_ticker: "QQQ",
        allocation_pct: 50,
        tiers: TIERS,
        is_active: true,
        shrink_others: true,
      }),
    );
  });

  it("다른 규칙을 1% 이상 남길 수 없거나 구간 비율 합계가 100%를 넘으면 저장하지 않는다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({
        rules: [rule({ id: "rule-spy", index_ticker: "SPY", allocation_pct: 100 })],
      }),
    );
    renderCard();
    fireEvent.click(await screen.findByRole("button", { name: "나스닥100 (QQQ) 규칙 추가" }));
    fireEvent.change(await screen.findByLabelText("여윳돈 배분 (%)"), { target: { value: "100" } });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("1% 이상 남겨야 해요");
    fireEvent.change(screen.getByLabelText("여윳돈 배분 (%)"), { target: { value: "50" } });
    fireEvent.change(screen.getByLabelText("3구간 비율(%)"), { target: { value: "60" } });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("100%를 넘을 수 없어요");
    expect(createDipBuyRule).not.toHaveBeenCalled();
  });

  it("두 지수 규칙이 다 있으면 빈 칸이 없다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({
        rules: [rule(), rule({ id: "rule-spy", index_ticker: "SPY", allocation_pct: 40 })],
      }),
    );
    renderCard();
    expect(await screen.findByText("S&P500 (SPY)")).toBeInTheDocument();
    expect(screen.queryByText("규칙 없음")).not.toBeInTheDocument();
  });

  it("여윳돈이 없으면 지수 칸에 여윳돈부터 정하라고 안내한다", async () => {
    vi.mocked(fetchDipBuyStatus).mockResolvedValue(
      status({ settings: null, rules: [], due_amount_krw: 0 }),
    );
    renderCard();
    expect(
      await screen.findAllByText("여윳돈을 먼저 정하면 규칙을 추가할 수 있어요."),
    ).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /규칙 추가/ })).not.toBeInTheDocument();
  });

  describe("계좌에서 가져온 여윳돈(plans/176)", () => {
    const HOUR = 3_600_000;
    const account = (over: Partial<AssetAccount>): AssetAccount =>
      ({
        id: "acc",
        name: "계좌",
        asset_type: "STOCK_KIS",
        data_source: "KIS_API",
        manual_amount: null,
        manual_currency: "KRW",
        deposit_krw: null,
        deposit_usd: null,
        is_active: true,
        ...over,
      }) as AssetAccount;

    const accountStatus = (asOf: (string | null)[] = [new Date(Date.now() - HOUR).toISOString()]) =>
      status({
        settings: {
          reserve_krw: 7_000_000,
          notify_mode: "ON_REACH",
          notify_day: null,
          is_active: true,
          reserve_source: "ACCOUNTS",
          reserve_account_ids: asOf.map((_, i) => `acc-${i}`),
          reserve_keep_krw: 1_000_000,
          manual_reserve_krw: 3_000_000,
          reserve_accounts: asOf.map((at, i) => ({
            account_id: `acc-${i}`,
            name: `증권${i}`,
            asset_type: "STOCK_KIS",
            deposit_krw: 4_000_000,
            deposit_usd: 0,
            cash_krw: 4_000_000,
            as_of: at,
          })),
          pending_spent_krw: 0,
          usd_rate_is_live: true,
          missing_account_count: 0,
        },
      });

    it("여윳돈 옆에 계좌 수를 보여주고 최근 잔액이면 동기화 안내를 띄우지 않는다", async () => {
      vi.mocked(fetchDipBuyStatus).mockResolvedValue(accountStatus());
      renderCard();
      expect(await screen.findByText("계좌 1개 기준")).toBeInTheDocument();
      expect(screen.getByText(/남은 여윳돈 700만원/)).toBeInTheDocument();
      expect(screen.queryByText(/잔액이 오래됐어요/)).not.toBeInTheDocument();
    });

    it("잔액이 오래됐거나 확인 전인 계좌는 계좌관리 동기화로 안내한다", async () => {
      const old = new Date(Date.now() - 4 * 24 * HOUR).toISOString();
      vi.mocked(fetchDipBuyStatus).mockResolvedValue(accountStatus([old, null]));
      renderCard();
      expect(await screen.findByText(/증권0, 증권1 잔액이 오래됐어요/)).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "계좌관리에서 동기화" })).toHaveAttribute(
        "href",
        "/assets?tab=계좌관리",
      );
    });

    it("수기 계좌는 오래돼도 동기화 안내 대신, 반영 전 추매가 있으면 잔액 반영을 안내한다", async () => {
      const old = new Date(Date.now() - 10 * 24 * HOUR).toISOString();
      const base = accountStatus([old]);
      const settings = base.settings!;
      vi.mocked(fetchDipBuyStatus).mockResolvedValue({
        ...base,
        settings: {
          ...settings,
          pending_spent_krw: 1_000_000,
          reserve_accounts: (settings.reserve_accounts ?? []).map((a) => ({
            ...a,
            asset_type: "BANK_ACCOUNT",
            is_manual: true,
          })),
        },
      });
      renderCard();
      expect(await screen.findByText(/에서 수기 계좌 잔액에 반영하면/)).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "계좌관리" })).toHaveAttribute(
        "href",
        "/assets?tab=계좌관리",
      );
      expect(screen.queryByText(/잔액이 오래됐어요/)).not.toBeInTheDocument();
    });

    it("반영 전 추매가 없으면 수기 계좌 반영 안내를 띄우지 않는다", async () => {
      const base = accountStatus();
      const settings = base.settings!;
      vi.mocked(fetchDipBuyStatus).mockResolvedValue({
        ...base,
        settings: {
          ...settings,
          reserve_accounts: (settings.reserve_accounts ?? []).map((a) => ({
            ...a,
            is_manual: true,
          })),
        },
      });
      renderCard();
      expect(await screen.findByText("계좌 1개 기준")).toBeInTheDocument();
      expect(screen.queryByText(/수기 계좌 잔액에 반영하면/)).not.toBeInTheDocument();
    });

    it("계좌가 둘 이상이면 '추매했어요'에서 산 계좌를 골라 기록한다", async () => {
      const now = new Date().toISOString();
      vi.mocked(fetchDipBuyStatus).mockResolvedValue(accountStatus([now, now]));
      renderCard();
      fireEvent.click(await screen.findByRole("button", { name: "추매했어요" }));
      fireEvent.change(screen.getByLabelText("산 계좌"), { target: { value: "acc-1" } });
      fireEvent.click(screen.getByRole("button", { name: "기록하기" }));
      await waitFor(() =>
        expect(completeDipBuy).toHaveBeenCalledWith("rule-qqq", 1_200_000, "acc-1"),
      );
    });

    it("계좌가 하나면 산 계좌를 묻지 않는다", async () => {
      vi.mocked(fetchDipBuyStatus).mockResolvedValue(accountStatus());
      renderCard();
      fireEvent.click(await screen.findByRole("button", { name: "추매했어요" }));
      expect(screen.queryByLabelText("산 계좌")).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "기록하기" }));
      await waitFor(() => expect(completeDipBuy).toHaveBeenCalledWith("rule-qqq", 1_200_000, null));
    });

    it("설정에서 계좌를 고르고 남겨둘 금액을 빼 예상 여윳돈을 보여준 뒤 저장한다", async () => {
      vi.mocked(fetchAccounts).mockResolvedValue([
        account({ id: "s1", name: "키움", deposit_krw: 2_000_000, deposit_usd: 1000 }),
        account({
          id: "b1",
          name: "파킹통장",
          asset_type: "BANK_ACCOUNT",
          manual_amount: 5_000_000,
        }),
        account({ id: "r1", name: "아파트", asset_type: "REAL_ESTATE", manual_amount: 9e8 }),
      ]);
      vi.mocked(fetchDipBuyStatus).mockResolvedValue(status());
      renderCard();
      fireEvent.click((await screen.findAllByRole("button", { name: "설정" }))[0]!);
      fireEvent.click(screen.getByRole("button", { name: "계좌에서 가져오기" }));
      fireEvent.click(await screen.findByRole("checkbox", { name: /키움/ }));
      fireEvent.click(screen.getByRole("checkbox", { name: /파킹통장/ }));
      expect(screen.queryByRole("checkbox", { name: /아파트/ })).not.toBeInTheDocument();
      fireEvent.change(screen.getByLabelText("남겨둘 금액 (원)"), {
        target: { value: "1000000" },
      });
      // 200만 + $1,000×1,400 + 500만 − 100만
      expect(screen.getByText(/여윳돈 약 740만원/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "저장" }));
      await waitFor(() =>
        expect(upsertDipBuySettings).toHaveBeenCalledWith({
          reserve_krw: undefined,
          notify_mode: "ON_REACH",
          notify_day: null,
          is_active: true,
          reserve_source: "ACCOUNTS",
          reserve_account_ids: ["s1", "b1"],
          reserve_keep_krw: 1_000_000,
        }),
      );
    });

    it("계좌 모드에서 직접 입력으로 돌아가면 저장해 둔 직접 입력값을 채운다", async () => {
      vi.mocked(fetchDipBuyStatus).mockResolvedValue(accountStatus());
      renderCard();
      fireEvent.click((await screen.findAllByRole("button", { name: "설정" }))[0]!);
      fireEvent.click(screen.getByRole("button", { name: "직접 입력" }));
      expect(screen.getByLabelText("추매용 여윳돈 (원)")).toHaveValue("3000000");
    });

    it("계좌를 하나도 안 고르면 저장하지 않는다", async () => {
      vi.mocked(fetchDipBuyStatus).mockResolvedValue(status());
      renderCard();
      fireEvent.click((await screen.findAllByRole("button", { name: "설정" }))[0]!);
      fireEvent.click(screen.getByRole("button", { name: "계좌에서 가져오기" }));
      fireEvent.click(screen.getByRole("button", { name: "저장" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "여윳돈으로 쓸 계좌를 하나 이상 골라주세요",
      );
      expect(upsertDipBuySettings).not.toHaveBeenCalled();
    });
  });
});
