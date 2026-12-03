import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent } from "@testing-library/react";
import StockAccountCard from "@/components/assets/StockAccountCard";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { AssetAccount } from "@/api/assets";

vi.mock("../hooks/useExchangeRate", () => ({
  useExchangeRate: () => 1350,
}));

vi.mock("@/utils/toast", () => ({
  toast: vi.fn(),
}));

const mockAccount: AssetAccount = {
  id: "acc-1",
  name: "테스트 증권계좌",
  asset_type: "STOCK_KIS",
  data_source: "KIS_API",
  institution: "한국투자증권",
  kis_account_no: "12345678-01",
  kiwoom_account_no: null,
  is_mock_mode: false,
  manual_amount: null,
  manual_currency: "KRW",
  manual_updated_at: null,
  deposit_krw: 100000,
  deposit_usd: null,
  real_estate_details: null,
  include_in_total: true,
  is_active: true,
  sort_order: 0,
  notes: null,
  created_at: "2026-01-01T00:00:00Z",
  has_own_kis_credentials: false,
  has_own_kiwoom_credentials: false,
};

const defaultProps = {
  account: mockAccount,
  stats: undefined,
  onDelete: vi.fn(),
  onManagePositions: vi.fn(),
  onTransactions: vi.fn(),
  onEdit: vi.fn(),
  onEditName: vi.fn(),
  onSync: vi.fn(),
  isSyncing: false,
  isDeleting: false,
  usdRate: 1350,
};

describe("StockAccountCard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("계좌명과 증권사 이름을 렌더링한다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} />);
    expect(screen.getByText("테스트 증권계좌")).toBeInTheDocument();
    expect(screen.getByText(/한국투자증권/)).toBeInTheDocument();
  });

  it("계좌번호를 표시한다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} />);
    expect(screen.getByText(/12345678-01/)).toBeInTheDocument();
  });

  it("KIS 동기화 버튼에 aria-label이 있다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} />);
    const syncBtn = screen.getByRole("button", { name: "KIS 데이터 동기화" });
    expect(syncBtn).toBeInTheDocument();
  });

  it("계좌 관리 메뉴를 열면 종목 관리 항목이 있다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} />);
    fireEvent.click(screen.getByRole("button", { name: "계좌 관리 메뉴" }));
    expect(screen.getByRole("menuitem", { name: "종목 관리" })).toBeInTheDocument();
  });

  it("계좌 관리 메뉴를 열면 계좌 삭제 항목이 있다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} />);
    fireEvent.click(screen.getByRole("button", { name: "계좌 관리 메뉴" }));
    expect(screen.getByRole("menuitem", { name: "계좌 삭제" })).toBeInTheDocument();
  });

  it("동기화 버튼 클릭 시 onSync를 계좌 id와 함께 호출한다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} />);
    fireEvent.click(screen.getByRole("button", { name: "KIS 데이터 동기화" }));
    expect(defaultProps.onSync).toHaveBeenCalledWith("acc-1");
  });

  it("메뉴에서 계좌 삭제 클릭 시 onDelete를 계좌 id와 함께 호출한다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} />);
    fireEvent.click(screen.getByRole("button", { name: "계좌 관리 메뉴" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "계좌 삭제" }));
    expect(defaultProps.onDelete).toHaveBeenCalledWith("acc-1");
  });

  it("계좌명 수정 버튼 클릭 시 편집 모드로 전환된다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} />);
    fireEvent.click(screen.getByRole("button", { name: "계좌명 수정" }));
    expect(screen.getByRole("textbox")).toBeInTheDocument();
    expect(screen.getByText("저장")).toBeInTheDocument();
  });

  it("동기화 중에는 sync 버튼이 비활성화된다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} isSyncing={true} />);
    const syncBtn = screen.getByRole("button", { name: "KIS 데이터 동기화" });
    expect(syncBtn).toBeDisabled();
  });

  it("통계 데이터가 있으면 평가금액을 표시한다", () => {
    const stats = {
      amount_krw: 5000000,
      invested_krw: 4000000,
      unrealized_pnl: 1000000,
      deposit_total: 4000000,
      dividend_total: 100000,
    };
    renderWithProviders(<StockAccountCard {...defaultProps} stats={stats} />);
    expect(screen.getByText("평가금액")).toBeInTheDocument();
  });

  it("예수금 칸엔 별도 수정 버튼이 없고 금액을 잘림 없이 표시한다 (수정은 ⚙ 계좌 수정)", () => {
    const stats = {
      amount_krw: 5000000,
      invested_krw: 4000000,
      unrealized_pnl: 1000000,
      deposit_total: 4000000,
      dividend_total: 100000,
    };
    renderWithProviders(<StockAccountCard {...defaultProps} stats={stats} />);
    expect(screen.queryByRole("button", { name: "예수금 수정" })).toBeNull();
    expect(screen.getByText("500만원")).not.toHaveClass("truncate");
    fireEvent.click(screen.getByRole("button", { name: "계좌 수정" }));
    expect(defaultProps.onEdit).toHaveBeenCalledWith(mockAccount);
  });

  it("last_sync_error가 있으면 동기화 실패 배지와 에러 메시지 툴팁을 표시한다", () => {
    const account = {
      ...mockAccount,
      last_sync_error: "KIS 인증에 실패했습니다",
      last_synced_at: null,
    };
    renderWithProviders(<StockAccountCard {...defaultProps} account={account} />);
    const badge = screen.getByText("동기화 실패");
    expect(badge).toBeInTheDocument();
    expect(badge).toHaveAttribute("title", "KIS 인증에 실패했습니다");
  });

  it("동기화 실패 배지를 탭하면 전체 에러 메시지를 토스트로 보여준다 (모바일 접근성)", async () => {
    const { toast } = await import("@/utils/toast");
    const account = {
      ...mockAccount,
      last_sync_error: "KIS 인증에 실패했습니다",
      last_synced_at: null,
    };
    renderWithProviders(<StockAccountCard {...defaultProps} account={account} />);
    fireEvent.click(screen.getByRole("button", { name: "동기화 실패" }));
    expect(toast).toHaveBeenCalledWith("KIS 인증에 실패했습니다", "error");
  });

  it("last_sync_error 없이 last_synced_at만 있으면 상대 시간을 표시한다", () => {
    const account = {
      ...mockAccount,
      last_sync_error: null,
      last_synced_at: new Date().toISOString(),
    };
    renderWithProviders(<StockAccountCard {...defaultProps} account={account} />);
    expect(screen.getByText(/동기화$/)).toBeInTheDocument();
    expect(screen.queryByText("동기화 실패")).not.toBeInTheDocument();
  });

  it("이 서버가 동기화하지 않는 계좌는 옛 실패 대신 로컬 PC 안내를 표시한다", () => {
    const account = { ...mockAccount, sync_paused: true, last_sync_error: "8050" };
    renderWithProviders(<StockAccountCard {...defaultProps} account={account} />);
    expect(screen.getByText(/로컬 PC에서만 동기화/)).toBeInTheDocument();
    expect(screen.queryByText("동기화 실패")).not.toBeInTheDocument();
  });

  it("동기화 이력이 없으면 동기화 상태 줄을 렌더링하지 않는다", () => {
    const account = { ...mockAccount, last_sync_error: null, last_synced_at: null };
    renderWithProviders(<StockAccountCard {...defaultProps} account={account} />);
    expect(screen.queryByText("동기화 실패")).not.toBeInTheDocument();
    expect(screen.queryByText(/동기화$/)).not.toBeInTheDocument();
  });

  it("평가 통계를 불러오는 중이면 0원 대신 스켈레톤을 보인다", () => {
    renderWithProviders(<StockAccountCard {...defaultProps} statsStatus="loading" />);
    expect(screen.getByRole("status", { name: "평가 정보 불러오는 중" })).toBeInTheDocument();
    expect(screen.queryByText("평가금액")).toBeNull();
  });

  it("평가 통계 조회가 실패하면 실패 문구와 다시 시도를 보인다", () => {
    const onRetryStats = vi.fn();
    renderWithProviders(
      <StockAccountCard {...defaultProps} statsStatus="error" onRetryStats={onRetryStats} />,
    );
    expect(screen.getByText("평가액을 불러오지 못했어요")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(onRetryStats).toHaveBeenCalled();
  });

  it("펼침 버튼은 모바일 2열 그리드를 넘지 않는다", () => {
    const stats = {
      amount_krw: 5000000,
      invested_krw: 4000000,
      unrealized_pnl: 1000000,
      deposit_total: 4000000,
      dividend_total: 100000,
    };
    renderWithProviders(<StockAccountCard {...defaultProps} stats={stats} />);
    const toggle = screen.getByRole("button", { name: /누적 입금/ });
    expect(toggle).toHaveClass("col-span-2");
    expect(toggle).toHaveClass("sm:col-span-3");
  });

  it("펼치면 순입금(입금 − 출금) 대비 수익을 보인다", () => {
    const stats = {
      amount_krw: 12_000_000,
      invested_krw: 9_000_000,
      unrealized_pnl: 3_000_000,
      deposit_total: 11_000_000,
      withdrawal_total: 1_000_000,
      dividend_total: 100000,
    };
    renderWithProviders(<StockAccountCard {...defaultProps} stats={stats} />);
    fireEvent.click(screen.getByRole("button", { name: "입금 대비 수익·누적 입금 보기" }));
    // 순입금 1,000만원 대비 평가액 1,200만원 — 배당은 평가액에 이미 들어 있어 다시 더하지 않는다
    expect(screen.getByText("+200만원 (+20.00%)")).toBeInTheDocument();
  });

  it("입금 기록이 없으면 입금 대비 수익을 보이지 않는다", () => {
    const stats = {
      amount_krw: 5_000_000,
      invested_krw: 4_000_000,
      unrealized_pnl: 1_000_000,
      deposit_total: 0,
      dividend_total: 100000,
    };
    renderWithProviders(<StockAccountCard {...defaultProps} stats={stats} />);
    fireEvent.click(screen.getByRole("button", { name: "누적 입금·배당 보기" }));
    expect(screen.queryByText("입금 대비")).toBeNull();
  });
});
