"""매매 기록 + 기간별 매수·매도 현황 스키마 (trades.py 전용)."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.enums import TradeSide
from app.schemas._validators import NonNegativeAmount, NotFutureDate, PositiveAmount


class TradeCreate(BaseModel):
    account_id: UUID
    side: TradeSide
    ticker: str = Field(min_length=1, max_length=20)
    market: str = Field(min_length=1, max_length=20)
    name: str = Field(default="", max_length=200)
    qty: float = Field(gt=0, le=1_000_000_000)
    price_krw: PositiveAmount
    # 달러로 적은 단가 원본 — 수정 창이 달러로 다시 연다. 계산은 price_krw만
    price_usd: PositiveAmount | None = None
    fee: NonNegativeAmount | None = None
    trade_date: NotFutureDate
    notes: str | None = Field(default=None, max_length=500)


# 수정 시 명시적 null로 비울 수 있는 선택 필드 — 나머지(side·qty·price_krw·trade_date)의 null은 "변경 없음"
TRADE_CLEARABLE_FIELDS = frozenset({"fee", "notes", "price_usd"})


class TradeUpdate(BaseModel):
    side: TradeSide | None = None
    qty: float | None = Field(default=None, gt=0, le=1_000_000_000)
    price_krw: PositiveAmount | None = None
    # price_krw만 보내고 이것을 빼면 옛 달러 단가가 남아 다른 값을 가리킨다 — 라우터가 비운다
    price_usd: PositiveAmount | None = None
    fee: NonNegativeAmount | None = None
    trade_date: NotFutureDate | None = None
    notes: str | None = Field(default=None, max_length=500)


class EstimateConfirmItem(BaseModel):
    """확정할 추정 한 건. 아래 선택값은 보낸 것만 추정값 대신 쓴다.

    매도의 `fee`를 보내지 않으면 계좌 수수료율과 국내 주식 거래세로 계산하고, 명시적 null이면 비워 둔다(plans/236).
    """

    account_id: UUID
    ticker: str = Field(min_length=1, max_length=20)
    market: str = Field(min_length=1, max_length=20)
    side: TradeSide
    estimated_on: NotFutureDate
    trade_date: NotFutureDate | None = None
    qty: float | None = Field(default=None, gt=0, le=1_000_000_000)
    price_krw: PositiveAmount | None = None
    price_usd: PositiveAmount | None = None
    fee: NonNegativeAmount | None = None
    notes: str | None = Field(default=None, max_length=500)


class EstimateConfirmRequest(BaseModel):
    items: list[EstimateConfirmItem] = Field(min_length=1, max_length=100)


class EstimateConfirmResponse(BaseModel):
    created: int
    skipped: int


class SellTaxRateResponse(BaseModel):
    rate_bp: int | None  # 만분율(20 = 0.20%, 농특세 포함). 세율표에 없는 과거 거래면 None
    taxable: bool  # ETF·ETN·해외면 False


class TradeResponse(BaseModel):
    id: UUID
    account_id: UUID | None
    side: TradeSide
    ticker: str
    market: str
    name: str
    qty: float
    price_krw: float
    price_usd: float | None = None
    fee: float | None
    trade_date: date
    notes: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class PeriodPurchaseItem(BaseModel):
    account_id: UUID
    account_name: str
    ticker: str
    market: str
    name: str
    source: str  # ESTIMATED | MANUAL | MIXED
    bought_qty: float
    bought_amount_krw: float
    avg_buy_price_krw: float
    held_qty: float
    held_cost_krw: float
    current_price_krw: float | None
    value_krw: float
    unrealized_pnl_krw: float
    realized_pnl_krw: float
    total_pnl_krw: float
    cost_basis_krw: float
    return_pct: float | None
    first_buy_date: date | None
    partially_sold: bool
    price_estimated: bool


class PeriodPurchaseTotals(BaseModel):
    bought_amount_krw: float
    held_cost_krw: float
    value_krw: float
    realized_pnl_krw: float
    total_pnl_krw: float
    return_pct: float | None


class PeriodTrade(BaseModel):
    """기간 안 매수·매도 한 건 — `trade_id`가 없으면 추정."""

    trade_id: UUID | None
    account_id: UUID
    account_name: str
    side: TradeSide
    source: str  # ESTIMATED | MANUAL
    trade_date: date
    ticker: str
    market: str
    name: str
    qty: float
    price_krw: float
    price_usd: float | None
    amount_krw: float
    fee: float | None
    notes: str | None
    realized_pnl_krw: float | None
    price_estimated: bool
    estimated_on: date | None


class PeriodSellTotals(BaseModel):
    sold_amount_krw: float
    realized_pnl_krw: float | None
    unknown_pnl_count: int


class TrackingStartedAccount(BaseModel):
    account_id: UUID
    account_name: str
    since: date


class PeriodPurchaseSummary(BaseModel):
    start: date
    end: date
    items: list[PeriodPurchaseItem]
    summary: PeriodPurchaseTotals
    trades: list[PeriodTrade]
    sell_summary: PeriodSellTotals
    tracking_started: list[TrackingStartedAccount]
