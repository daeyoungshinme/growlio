import math
import re
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.enums import AccountTaxType, AssetType, DataSource, InvestmentHorizon, IsaType
from app.models.asset import VALID_MARKETS
from app.schemas._validators import (
    MAX_AMOUNT_KRW,
    NonNegativeAmount,
    NotFutureDate,
    PositiveAmount,
)

# 증권사 자격증명 필드(평문, 저장 시 암호화)의 길이 상한.
# AES-GCM hex 저장값((12 nonce + n + 16 tag) * 2)이 String(512)에 들어가야 한다
MAX_CREDENTIAL_LENGTH = 220


class ManualPosition(BaseModel):
    """수동 종목 입력 스키마."""

    ticker: str = Field(max_length=20)
    name: str = Field(max_length=200)
    market: str = "KOSPI"
    qty: float = Field(allow_inf_nan=False)
    avg_price: float = Field(allow_inf_nan=False, le=MAX_AMOUNT_KRW)
    avg_price_usd: float | None = Field(default=None, allow_inf_nan=False)
    usd_rate: float | None = None
    current_price: float | None = Field(default=None, ge=0, le=MAX_AMOUNT_KRW, allow_inf_nan=False)

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("종목명은 빈 값일 수 없습니다")
        if len(stripped) > 200:
            raise ValueError("종목명은 200자 이하여야 합니다")
        return stripped

    @field_validator("ticker")
    @classmethod
    def ticker_not_empty(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("티커는 빈 값일 수 없습니다")
        if len(stripped) > 20:
            raise ValueError("티커는 20자 이하여야 합니다")
        return stripped.upper()

    @field_validator("qty")
    @classmethod
    def qty_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("수량은 0보다 커야 합니다")
        if v > 1_000_000:
            raise ValueError("수량은 1,000,000 이하여야 합니다")
        return v

    @field_validator("avg_price")
    @classmethod
    def avg_price_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("평균단가는 0보다 커야 합니다")
        return v

    @field_validator("avg_price_usd")
    @classmethod
    def avg_price_usd_positive(cls, v: float | None) -> float | None:
        if v is not None and v <= 0:
            raise ValueError("달러 평균단가는 0보다 커야 합니다")
        return v

    @field_validator("usd_rate")
    @classmethod
    def usd_rate_range(cls, v: float | None) -> float | None:
        if v is not None and not (0 < v < 10000):
            raise ValueError("환율은 0 초과 10,000 미만이어야 합니다")
        return v

    @field_validator("market")
    @classmethod
    def market_valid(cls, v: str) -> str:
        if v not in VALID_MARKETS:
            raise ValueError(f"유효하지 않은 시장: {v}. 허용값: {sorted(VALID_MARKETS)}")
        return v


class PositionResponse(BaseModel):
    """Position.to_dict() + _enrich_positions 결과 스키마."""

    ticker: str
    name: str
    market: str
    qty: float
    avg_price: float
    avg_price_usd: float | None = None
    current_price: float | None = None
    value_krw: float | None = None
    currency: str = "KRW"
    usd_rate: float | None = None
    invested_amount: float | None = None
    value_amount: float | None = None
    pnl: float | None = None
    pnl_pct: float | None = None


class PositionSummary(BaseModel):
    total_invested: float
    total_value: float
    total_pnl: float
    total_pnl_pct: float


class PositionListResponse(BaseModel):
    positions: list[PositionResponse]
    summary: PositionSummary


class RealEstateDetails(BaseModel):
    address: str
    property_type: str
    purchase_price_krw: float | None = None
    purchase_date: str | None = None
    mortgage_balance_krw: float = 0.0

    @model_validator(mode="after")
    def mortgage_not_exceed_value(self) -> "RealEstateDetails":
        if self.purchase_price_krw is not None and self.mortgage_balance_krw > self.purchase_price_krw:
            raise ValueError("모기지 잔액이 부동산 가치를 초과할 수 없습니다")
        return self


class AssetAccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    asset_type: AssetType
    data_source: DataSource = DataSource.MANUAL
    institution: str | None = Field(default=None, max_length=100)
    kis_account_no: str | None = Field(default=None, max_length=20)
    kis_app_key: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 계좌별 KIS App Key (평문, 저장 시 암호화)
    kis_app_secret: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 계좌별 KIS App Secret (평문, 저장 시 암호화)
    kiwoom_account_no: str | None = Field(default=None, max_length=20)
    kiwoom_app_key: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 키움 App Key (평문, 저장 시 암호화)
    kiwoom_app_secret: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 키움 App Secret (평문, 저장 시 암호화)
    toss_account_no: str | None = Field(default=None, max_length=20)
    toss_client_id: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 토스 Client ID (평문, 저장 시 암호화)
    toss_client_secret: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 토스 Client Secret (평문, 저장 시 암호화)
    meritz_account_no: str | None = Field(
        default=None, max_length=20
    )  # 필수지만 표시·구분용(API는 계좌번호를 받지 않음)
    meritz_app_key: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 메리츠 App Key (평문, 저장 시 암호화)
    meritz_app_secret: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 메리츠 App Secret (평문, 저장 시 암호화)
    is_mock_mode: bool = True
    manual_amount: PositiveAmount | None = None
    manual_currency: str = "KRW"
    deposit_krw: NonNegativeAmount | None = None
    deposit_usd: NonNegativeAmount | None = None
    notes: str | None = Field(default=None, max_length=2000)
    sort_order: int = Field(default=0, ge=0, le=10_000)
    real_estate_details: RealEstateDetails | None = None
    include_in_total: bool = True
    krw_overseas_order: bool = False  # 키움 원화주문 서비스 신청 계좌(키움 외 계좌에선 무시)
    tax_type: AccountTaxType = AccountTaxType.GENERAL
    investment_horizon: InvestmentHorizon | None = None
    isa_open_date: date | None = None
    isa_type: IsaType | None = None

    @model_validator(mode="after")
    def kis_credentials_required(self) -> "AssetAccountCreate":
        # data_source가 KIS_API가 아니면 kis_account_no는 무관한 값(브라우저 자동완성 등으로
        # 남아있을 수 있음) — 검증하지 않고 무시한다.
        if self.data_source != "KIS_API":
            return self
        if not self.kis_account_no:
            raise ValueError("KIS 계좌번호를 입력하세요.")
        if not re.fullmatch(r"\d{8}-\d{2}|\d{10}", self.kis_account_no):
            raise ValueError("KIS 계좌번호 형식이 올바르지 않습니다. 예: 12345678-01")
        if not self.kis_app_key or not self.kis_app_secret:
            raise ValueError("KIS App Key와 App Secret을 입력하세요.")
        return self

    @model_validator(mode="after")
    def toss_credentials_required(self) -> "AssetAccountCreate":
        if self.data_source != "TOSS_API":
            return self
        if not self.toss_account_no:
            raise ValueError("토스 계좌번호를 입력하세요.")
        if not self.toss_client_id or not self.toss_client_secret:
            raise ValueError("토스 Client ID와 Client Secret을 입력하세요.")
        return self

    @model_validator(mode="after")
    def meritz_credentials_required(self) -> "AssetAccountCreate":
        if self.data_source != "MERITZ_API":
            return self
        if not (self.meritz_account_no or "").strip():
            raise ValueError("메리츠 계좌번호를 입력하세요.")
        if not self.meritz_app_key or not self.meritz_app_secret:
            raise ValueError("메리츠 App Key와 App Secret을 입력하세요.")
        return self


class AssetAccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    institution: str | None = Field(default=None, max_length=100)
    kis_app_key: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 계좌별 KIS App Key (평문, 저장 시 암호화)
    kis_app_secret: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 계좌별 KIS App Secret (평문, 저장 시 암호화)
    kiwoom_app_key: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 키움 App Key (평문, 저장 시 암호화)
    kiwoom_app_secret: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 키움 App Secret (평문, 저장 시 암호화)
    toss_client_id: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 토스 Client ID (평문, 저장 시 암호화)
    toss_client_secret: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 토스 Client Secret (평문, 저장 시 암호화)
    meritz_app_key: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 메리츠 App Key (평문, 저장 시 암호화)
    meritz_app_secret: str | None = Field(
        default=None, max_length=MAX_CREDENTIAL_LENGTH
    )  # 메리츠 App Secret (평문, 저장 시 암호화)
    manual_amount: PositiveAmount | None = None
    deposit_krw: NonNegativeAmount | None = None
    deposit_usd: NonNegativeAmount | None = None
    notes: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10_000)
    real_estate_details: RealEstateDetails | None = None
    include_in_total: bool | None = None
    krw_overseas_order: bool | None = None
    tax_type: AccountTaxType | None = None
    investment_horizon: InvestmentHorizon | None = None
    isa_open_date: date | None = None
    isa_type: IsaType | None = None


class AssetAccountResponse(BaseModel):
    id: UUID
    name: str
    asset_type: AssetType
    data_source: DataSource
    institution: str | None
    kis_account_no: str | None = Field(default=None, max_length=20)
    kiwoom_account_no: str | None = Field(default=None, max_length=20)
    toss_account_no: str | None = Field(default=None, max_length=20)
    meritz_account_no: str | None = Field(default=None, max_length=20)
    is_mock_mode: bool
    manual_amount: float | None
    manual_currency: str
    manual_updated_at: datetime | None
    deposit_krw: float | None = None
    deposit_usd: float | None = None
    real_estate_details: dict | None = None
    include_in_total: bool
    krw_overseas_order: bool = False
    is_active: bool
    sort_order: int
    notes: str | None
    created_at: datetime
    has_own_kis_credentials: bool = False  # KIS 계좌별 API 키 보유 여부
    has_own_kiwoom_credentials: bool = False  # 키움 계좌별 API 키 보유 여부
    has_own_toss_credentials: bool = False  # 토스 계좌별 API 키 보유 여부
    has_own_meritz_credentials: bool = False  # 메리츠 계좌별 API 키 보유 여부
    target_portfolio_id: UUID | None = None
    tax_type: AccountTaxType = AccountTaxType.GENERAL
    investment_horizon: InvestmentHorizon | None = None
    isa_open_date: date | None = None
    isa_type: IsaType | None = None
    isa_manual_cumulative_pnl_krw: float | None = None
    isa_baseline_captured_at: date | None = None
    last_synced_at: datetime | None = None
    last_sync_error: str | None = None
    sync_paused: bool = False  # 응답한 서버가 이 계좌의 증권사 API(동기화·주문)를 부르지 않음(서버 설정, DB 값 아님)
    # 증권사 입출금·배당 자동 가져오기(plans/203). supported는 이 증권사가 지원하는지(서버 상수)
    tx_import_enabled: bool = False
    tx_import_since: date | None = None
    tx_imported_at: datetime | None = None
    tx_import_supported: bool = False
    # 달러 평균 환전 환율(plans/228). supported면 동기화가 환전 내역으로 자동 계산한다
    fx_avg_rate: float | None = None
    fx_avg_rate_source: str | None = None
    fx_avg_rate_updated_at: datetime | None = None
    fx_history_supported: bool = False
    # 매매 수수료율(%, plans/236)
    trade_fee_pct_domestic: float | None = None
    trade_fee_pct_overseas: float | None = None

    model_config = {"from_attributes": True}

    @field_validator("tx_import_enabled", mode="before")
    @classmethod
    def _flush_default(cls, v: object) -> object:
        # 막 만든 계좌는 flush 전이라 컬럼 기본값이 아직 None이다
        return False if v is None else v


class IsaPnlOverrideUpdate(BaseModel):
    """ISA 계좌 누적 손익 수동 입력/해제. cumulative_pnl_krw=None 전송 시 자동 추정치로 되돌림."""

    cumulative_pnl_krw: float | None = None

    @field_validator("cumulative_pnl_krw")
    @classmethod
    def _validate_pnl(cls, v: float | None) -> float | None:
        # 손실이라 음수도 받는다. NaN/Infinity는 JSON float를 통과하고, 범위가 없으면 Numeric(18,2) 오버플로로 500
        if v is not None and (not math.isfinite(v) or abs(v) > MAX_AMOUNT_KRW):
            raise ValueError(f"누적 손익은 ±{MAX_AMOUNT_KRW:,}원 범위의 숫자여야 합니다")
        return v


class TxImportUpdate(BaseModel):
    """입출금·배당 자동 가져오기 켜기/끄기. 켤 때 since를 비우면 오늘(KST)부터 — 그 전 기록은 직접 입력값을 둔다."""

    enabled: bool
    since: NotFutureDate | None = None


class FxAvgRateUpdate(BaseModel):
    """평균 환전 환율 직접 입력. None이면 지운다 — 자동 계산을 지원하는 증권사는 다음 동기화부터 다시 자동."""

    rate: float | None = Field(ge=500, le=3000, allow_inf_nan=False)


class TradeFeeRateUpdate(BaseModel):
    """매매 수수료율(%) 저장. pct=None이면 지운다(수수료 자동 계산 안 함)."""

    region: Literal["DOMESTIC", "OVERSEAS"]
    pct: float | None = Field(ge=0, le=5, allow_inf_nan=False)


class KisCredentialVerifyRequest(BaseModel):
    kis_app_key: str
    kis_app_secret: str
    is_mock: bool = True


class KiwoomCredentialVerifyRequest(BaseModel):
    kiwoom_app_key: str
    kiwoom_app_secret: str
    is_mock: bool = True


class TossCredentialVerifyRequest(BaseModel):
    toss_client_id: str
    toss_client_secret: str


class MeritzCredentialVerifyRequest(BaseModel):
    meritz_app_key: str
    meritz_app_secret: str


class BatchSetTargetPortfolioRequest(BaseModel):
    portfolio_id: UUID | None
    account_ids: list[UUID] = Field(max_length=200)
