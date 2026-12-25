import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.user import User

VALID_MARKETS: frozenset[str] = frozenset({"KOSPI", "KOSDAQ", "NYSE", "NASDAQ", "AMEX", "OTHER"})


class AssetAccount(Base):
    """자산 계좌 마스터 — 수동/KIS API/키움 API 계좌를 통합 관리"""

    __tablename__ = "asset_accounts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # app.enums.AssetType 값
    asset_type: Mapped[str] = mapped_column(String(30), nullable=False)
    # app.enums.DataSource 값
    data_source: Mapped[str] = mapped_column(String(20), nullable=False, default="MANUAL")
    institution: Mapped[str | None] = mapped_column(String(100))
    # GENERAL | ISA | PENSION_SAVINGS | IRP | OVERSEAS_DEDICATED — 세제 성격 (리밸런싱 세금 계산·매도 우선순위에 사용)
    tax_type: Mapped[str] = mapped_column(String(30), nullable=False, server_default="GENERAL")
    # SHORT_TERM | MID_TERM | LONG_TERM | None — 투자기간 태그 (계좌 그룹핑용, 리밸런싱 계산에는 영향 없음)
    investment_horizon: Mapped[str | None] = mapped_column(String(20))
    # ISA 의무가입 3년 기산일 — 계좌 앱 등록일(created_at)과 별개. tax_type=ISA일 때만 의미
    isa_open_date: Mapped[date | None] = mapped_column(Date)
    # GENERAL | PREFERENTIAL — ISA 비과세 한도 구분(일반형 200만원 / 서민형·농어민형 400만원)
    isa_type: Mapped[str | None] = mapped_column(String(20))
    # 사용자가 입력한 ISA 계좌 누적 손익 기준선(원) — 값이 있으면 isa_baseline_auto_pnl_krw와의
    # 델타를 자동 추정치에 더해 사용(isa_baseline_auto_pnl_krw가 없는 레거시 계좌는 완전 대체로 폴백)
    isa_manual_cumulative_pnl_krw: Mapped[float | None] = mapped_column(Numeric(18, 2))
    # isa_manual_cumulative_pnl_krw 저장 시점의 시스템 auto_pnl 스냅샷 — 델타 계산 기준점
    isa_baseline_auto_pnl_krw: Mapped[float | None] = mapped_column(Numeric(18, 2))
    # isa_manual_cumulative_pnl_krw 저장 날짜 (UI 표시용)
    isa_baseline_captured_at: Mapped[date | None] = mapped_column(Date)

    # KIS 계좌 (STOCK_KIS)
    kis_account_no: Mapped[str | None] = mapped_column(String(20))
    # 계좌별 KIS 자격증명 (AES-256 암호화) — 없으면 이 계좌는 동기화·주문 불가
    kis_app_key: Mapped[str | None] = mapped_column(String(512))
    kis_app_secret: Mapped[str | None] = mapped_column(String(512))
    is_mock_mode: Mapped[bool] = mapped_column(Boolean, default=True)

    # 키움 계좌 (STOCK_KIWOOM) — data_source=KIWOOM_API
    kiwoom_account_no: Mapped[str | None] = mapped_column(String(20))
    # 계좌별 키움 자격증명 (AES-256 암호화) — 전역 폴백 없음, 항상 필수
    kiwoom_app_key: Mapped[str | None] = mapped_column(String(512))
    kiwoom_app_secret: Mapped[str | None] = mapped_column(String(512))

    # 토스증권 계좌 (STOCK_TOSS) — data_source=TOSS_API
    toss_account_no: Mapped[str | None] = mapped_column(String(20))
    # 계좌별 토스 Open API 자격증명 (AES-256 암호화) — 전역 폴백 없음, 항상 필수. 토스에는 모의투자 없음
    toss_client_id: Mapped[str | None] = mapped_column(String(512))
    toss_client_secret: Mapped[str | None] = mapped_column(String(512))

    # 메리츠증권 계좌 (STOCK_MERITZ) — data_source=MERITZ_API. 앱키 하나가 계좌 하나에 묶여 API에 계좌번호를
    # 보내지 않는다 — 계좌번호는 등록 시 필수지만 표시·구분용. 자격증명은 AES-256, 모의투자 없음
    meritz_account_no: Mapped[str | None] = mapped_column(String(20))
    meritz_app_key: Mapped[str | None] = mapped_column(String(512))
    meritz_app_secret: Mapped[str | None] = mapped_column(String(512))

    # 수동 입력 금액 / 종목 목록
    manual_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    manual_currency: Mapped[str] = mapped_column(String(3), default="KRW")
    # 사용자가 금액·예수금·부동산 정보를 고친 시각(계좌 수정 PUT만). 시세 재평가·보유종목 저장·nestlio 차액 반영은
    # 찍지 않는다 — 낙폭 추매 여윳돈이 이 시각 뒤의 추매만 "잔액에 아직 안 빠진 돈"으로 본다(plans/176·177)
    manual_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 예수금 (현금 잔고) — KIS sync 시 자동 갱신, 수동 계좌는 사용자 직접 입력
    deposit_krw: Mapped[float | None] = mapped_column(Numeric(18, 2))
    # 외화 예수금 (USD) — KIS 해외 계좌 sync 시 자동 갱신, 수동 계좌는 사용자 직접 입력
    deposit_usd: Mapped[float | None] = mapped_column(Numeric(18, 4))
    # 부동산 상세 (REAL_ESTATE 전용) — {address, property_type, purchase_price_krw, purchase_date, mortgage_balance_krw}
    real_estate_details: Mapped[dict | None] = mapped_column(JSONB)

    # 마지막 동기화 성공 시각 (KIS/키움/토스 sync 전용, MANUAL은 무의미). 실패 시엔 갱신 안 됨
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 마지막 동기화 실패 사유 — 다음 성공 시 None으로 초기화됨. None이면 정상(또는 미동기화)
    last_sync_error: Mapped[str | None] = mapped_column(String(200))

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    include_in_total: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    # 키움 "원화주문" 서비스 신청 계좌 — 증권사가 해외 매수를 원화 예수금으로 결제(자동 환전)한다.
    # 앱은 주문에 통화를 지정하지 않는다(키움 API에 필드 없음). 적립 해외 매수 전 달러 부족 판정·환전 계획에만 쓴다
    # `deposit_usd`가 증권사 조회로 확정된 시각 — 해외 조회가 실패하면 달러는 옛 값을 유지하는데 `last_synced_at`은
    # 새로 찍혀, 환전 계획의 "보유 달러 기준 시각"이 stale 값을 방금 받은 것처럼 보였다(plans/129 B2)
    deposit_usd_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    krw_overseas_order: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # 증권사 입출금·배당 내역 자동 가져오기(plans/203). 연동 시작일(tx_import_since) 이후 내역만 가져온다 — 그 전 기록은
    # 사용자가 직접 넣은 값을 그대로 둔다. tx_imported_at은 마지막으로 가져오기에 성공한 시각(화면 표시용)
    tx_import_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    tx_import_since: Mapped[date | None] = mapped_column(Date)
    tx_imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 달러 평균 환전 환율(plans/228) — 환차손익 기준. source: BROKER(환전 내역으로 계산, 동기화마다 갱신) |
    # MANUAL(직접 입력, 동기화가 덮지 않음). NULL이면 환차손익을 계산하지 않는다
    fx_avg_rate: Mapped[float | None] = mapped_column(Numeric(10, 4))
    fx_avg_rate_source: Mapped[str | None] = mapped_column(String(10))
    fx_avg_rate_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 매매 수수료율(%, plans/236) — 매매 기록 수수료 자동 계산. NULL이면 계산하지 않는다
    trade_fee_pct_domestic: Mapped[float | None] = mapped_column(Numeric(8, 6))
    trade_fee_pct_overseas: Mapped[float | None] = mapped_column(Numeric(8, 6))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    target_portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("portfolios.id", ondelete="SET NULL"), nullable=True
    )

    user: Mapped["User"] = relationship(back_populates="asset_accounts")
    snapshots: Mapped[list["AssetSnapshot"]] = relationship(back_populates="account")
    transactions: Mapped[list["Transaction"]] = relationship(back_populates="account")
    current_positions: Mapped[list["Position"]] = relationship(
        back_populates="account",
        primaryjoin="and_(Position.account_id==AssetAccount.id, Position.snapshot_id==None)",
        cascade="all, delete-orphan",
        viewonly=False,
    )

    __table_args__ = (
        Index("idx_asset_accounts_user_active", "user_id", "is_active"),
        Index("idx_asset_accounts_user_active_include", "user_id", "is_active", "include_in_total"),
        Index("idx_asset_accounts_user_active_type", "user_id", "is_active", "asset_type"),
        Index("idx_asset_accounts_data_source", "user_id", "data_source"),
        # FK(ON DELETE SET NULL) — 포트폴리오 삭제 시 계좌 전체 스캔 방지. 모델에 없어서 a64e36a53a40
        # autogenerate가 지웠던 것을 복구(plans/55 C6).
        Index("ix_asset_accounts_target_portfolio_id", "target_portfolio_id"),
    )


class AssetSnapshot(Base):
    """일별 자산 스냅샷 — 추이 차트 및 수익률 계산용"""

    __tablename__ = "asset_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset_accounts.id", ondelete="SET NULL")
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount_krw: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="KRW", nullable=False)
    usd_krw_rate: Mapped[float | None] = mapped_column(Numeric(10, 4))

    # 주식 계좌 상세
    invested_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    unrealized_pnl: Mapped[float | None] = mapped_column(Numeric(18, 2))

    # app.enums.DataSource 값
    source: Mapped[str] = mapped_column(String(20), default="MANUAL", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    account: Mapped["AssetAccount"] = relationship(back_populates="snapshots")
    position_items: Mapped[list["Position"]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("account_id", "snapshot_date", name="uq_snapshot_account_date"),
        Index("idx_snapshots_user_date", "user_id", "snapshot_date"),
        Index("idx_snapshots_user_id", "user_id"),
        Index("idx_asset_snapshots_account_date", "account_id", "snapshot_date"),
        Index(
            "idx_snapshots_account_date_desc",
            "account_id",
            "snapshot_date",
            postgresql_ops={"snapshot_date": "DESC"},
        ),
        # aa2_add_snapshots_user_date_index가 raw SQL로 만든 인덱스(idx_snapshots_user_date와 중복 — 52 G에서 정리)
        Index("idx_snapshots_user_date_desc", "user_id", "snapshot_date", postgresql_ops={"snapshot_date": "DESC"}),
        Index(
            "idx_asset_snapshots_user_account_date",
            "user_id",
            "account_id",
            "snapshot_date",
            postgresql_ops={"snapshot_date": "DESC"},
        ),
    )


class Transaction(Base):
    """입출금·배당금·이자 내역."""

    __tablename__ = "transactions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset_accounts.id", ondelete="SET NULL"), nullable=True
    )
    # DEPOSIT | WITHDRAWAL | DIVIDEND | INTEREST (INTEREST는 금융소득 집계 전용 — 수익률 입출금 흐름 제외)
    transaction_type: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    # 달러로 들어온 거래의 원래 금액(표시용, plans/265). 집계·수익률은 언제나 원화 `amount`만 쓴다
    amount_usd: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False)
    ticker: Mapped[str | None] = mapped_column(String(50))
    # 배당 종목명(표시용) — ticker는 종목코드. 판 종목도 이름이 남게 입력 당시 이름을 저장한다(plans/186)
    ticker_name: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    fee: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    # 외부 앱(nestlio)이 POST /external/transactions로 넣은 내역의 멱등 키(예: "nestlio:123:d1"). 같은 사용자가 같은
    # 키로 다시 보내면 새로 만들지 않는다(재전송 안전). nestlio 경유가 아닌 내역은 NULL — 그래서 GET
    # /external/net-deposits가 "nestlio가 이미 아는 입금"을 접두사로 걸러 증권사 직접 입금만 돌려줄 수 있다.
    external_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # MANUAL(직접 입력·nestlio·예수금 수정 자동 기록) | BROKER(증권사 거래내역에서 가져옴, plans/203)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="MANUAL", server_default="MANUAL")

    account: Mapped["AssetAccount | None"] = relationship(back_populates="transactions")

    __table_args__ = (
        Index("idx_transactions_user_date", "user_id", "transaction_date"),
        Index("idx_transactions_account", "account_id"),
        Index("idx_transactions_user_type", "user_id", "transaction_type"),
        Index("idx_transactions_user_type_date", "user_id", "transaction_type", "transaction_date"),
        Index("idx_transactions_account_type_date", "account_id", "transaction_type", "transaction_date"),
        Index(
            "uq_div_account_ticker_date",
            "account_id",
            "ticker",
            "transaction_date",
            unique=True,
            postgresql_where=text("transaction_type = 'DIVIDEND' AND account_id IS NOT NULL AND ticker IS NOT NULL"),
        ),
        Index(
            "uq_transactions_user_external_ref",
            "user_id",
            "external_ref",
            unique=True,
            postgresql_where=text("external_ref IS NOT NULL"),
        ),
    )


class BrokerTransactionImport(Base):
    """증권사 거래내역 가져오기 장부 — 한 번 본 증권사 거래를 기억한다(plans/203).

    - IMPORTED: 이 거래로 transactions 행을 새로 만들었다
    - MATCHED: 이미 있던 행(직접 입력·nestlio)과 같은 거래로 보고 연결만 했다
    - DELETED: 사용자가 자동 행을 지웠거나 증권사가 취소했다 — 다시 가져오지 않는다

    transactions에 소프트 삭제를 두지 않는 이유: 입출금·배당 집계 쿼리 전부에 필터를 더해야 한다.
    """

    __tablename__ = "broker_transaction_imports"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset_accounts.id", ondelete="CASCADE"), nullable=False
    )
    # 증권사 행의 안정 필드 sha256(hex 64자) — 증권사가 거래 id를 주지 않아 내용으로 식별한다
    broker_key: Mapped[str] = mapped_column(String(64), nullable=False)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("account_id", "broker_key", name="uq_broker_tx_import_account_key"),
        Index("idx_broker_tx_import_transaction", "transaction_id"),
    )


class RebalancingExecution(Base):
    """리밸런싱 실행 이력 — 수동/자동/원클릭 실행 결과를 저장한다."""

    __tablename__ = "rebalancing_executions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("portfolios.id", ondelete="SET NULL"), nullable=True
    )
    # MANUAL | AUTO
    triggered_by: Mapped[str] = mapped_column(String(20), nullable=False, default="MANUAL")
    # FULL | BUY_ONLY | TWO_PHASE
    strategy: Mapped[str] = mapped_column(String(20), nullable=False, default="FULL")
    total_success: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_fail: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    result_items: Mapped[list["RebalancingExecutionResult"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("idx_rebalancing_executions_user", "user_id", "executed_at"),
        Index("idx_rebalancing_executions_portfolio", "portfolio_id"),
    )


class RebalancingExecutionResult(Base):
    """리밸런싱 실행 결과 — 계좌/주문 단위 결과 저장 (rebalancing_executions.results JSONB 대체)."""

    __tablename__ = "rebalancing_execution_results"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rebalancing_executions.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[str | None] = mapped_column(String(50))
    account_name: Mapped[str | None] = mapped_column(String(200))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)  # BUY | SELL | SKIPPED
    ticker: Mapped[str | None] = mapped_column(String(20))
    name: Mapped[str | None] = mapped_column(String(200))
    market: Mapped[str | None] = mapped_column(String(20))
    quantity: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # SUCCESS | FAILED | SKIPPED
    order_no: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None] = mapped_column(Text)
    order_type: Mapped[str] = mapped_column(String(20), nullable=False, default="MARKET")
    # 지정가 또는 시장가 주문의 참고 시세 — 국내=KRW, 해외=USD 원 통화(KRW 환산 금액 아님)
    price: Mapped[float | None] = mapped_column(Numeric(18, 4, asdecimal=False))
    # KIS 국내 취소에 필요한 주문 조직번호(KRX_FWDG_ORD_ORGNO) — 없으면 그 주문은 앱에서 취소할 수 없다
    order_org_no: Mapped[str | None] = mapped_column(String(20))
    cancel_status: Mapped[str | None] = mapped_column(String(20))  # CANCELED | CANCEL_FAILED
    cancel_message: Mapped[str | None] = mapped_column(Text)
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    execution: Mapped["RebalancingExecution"] = relationship(back_populates="result_items")

    __table_args__ = (Index("idx_rebalancing_results_execution", "execution_id"),)


class Position(Base):
    """계좌 보유 포지션 — AssetAccount.manual_positions + AssetSnapshot.positions JSONB 대체.

    snapshot_id IS NULL  → 계좌 현재 포지션 (manual_positions 대체)
    snapshot_id NOT NULL → 스냅샷 시점 포지션 (snapshot.positions 대체)
    """

    __tablename__ = "positions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset_accounts.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset_snapshots.id", ondelete="CASCADE"), nullable=True
    )
    ticker: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    market: Mapped[str] = mapped_column(String(20), nullable=False)
    qty: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    avg_price: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)  # 항상 KRW
    avg_price_usd: Mapped[float | None] = mapped_column(Numeric(18, 4))  # 원본 USD 평단가 (해외)
    current_price: Mapped[float | None] = mapped_column(Numeric(18, 2))  # 항상 KRW
    value_krw: Mapped[float | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3), default="KRW", nullable=False)
    usd_rate: Mapped[float | None] = mapped_column(Numeric(10, 4))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    account: Mapped["AssetAccount"] = relationship(
        back_populates="current_positions",
        foreign_keys="[Position.account_id]",
    )
    snapshot: Mapped["AssetSnapshot | None"] = relationship(back_populates="position_items")

    def to_dict(self) -> dict:
        """Position → 하위 호환 dict 형식 변환 (manual_positions JSONB 형식)."""
        return {
            "ticker": self.ticker,
            "name": self.name,
            "market": self.market,
            "qty": float(self.qty),
            "avg_price": float(self.avg_price),
            "avg_price_usd": float(self.avg_price_usd) if self.avg_price_usd else None,
            "current_price": float(self.current_price) if self.current_price else None,
            "value_krw": float(self.value_krw) if self.value_krw else None,
            "currency": self.currency,
            "usd_rate": float(self.usd_rate) if self.usd_rate else None,
        }

    __table_args__ = (
        Index("idx_positions_account_snapshot", "account_id", "snapshot_id"),
        Index(
            "idx_positions_snapshot_notnull",
            "snapshot_id",
            postgresql_where=text("snapshot_id IS NOT NULL"),
        ),
        Index("idx_positions_snapshot_id", "snapshot_id"),
        # ab1_merge_heads_add_missing_indexes가 만든 인덱스 — 선언하지 않으면 autogenerate가 드롭을 제안한다
        Index(
            "idx_positions_snapshot_ticker",
            "snapshot_id",
            "ticker",
            postgresql_where=text("snapshot_id IS NOT NULL"),
        ),
        Index(
            "idx_positions_account_no_snapshot",
            "account_id",
            postgresql_where=text("snapshot_id IS NULL"),
        ),
        Index("idx_positions_account_ticker", "account_id", "ticker"),
    )
