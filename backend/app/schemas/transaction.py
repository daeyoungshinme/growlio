from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.enums import TransactionType
from app.schemas._validators import NonNegativeAmount, NotFutureDate, PositiveAmount


class TransactionCreate(BaseModel):
    account_id: UUID | None = None
    transaction_type: TransactionType
    amount: PositiveAmount
    # 달러로 받은 배당 등의 원래 금액(표시용). amount는 그 원화 환산값이다
    amount_usd: PositiveAmount | None = None
    transaction_date: NotFutureDate
    ticker: str | None = Field(default=None, max_length=50)
    # 배당 종목명(표시용). ticker는 종목코드 — 종목명을 ticker로 보내도 보유 종목이면 서버가 코드로 바꾼다
    ticker_name: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)
    fee: NonNegativeAmount | None = None


class TransactionUpdate(BaseModel):
    transaction_type: TransactionType | None = None
    amount: PositiveAmount | None = None
    # null은 "달러 금액 지움"(원화 거래로). 안 보내고 원화 금액만 바꾸면 서버가 옛 달러 금액을 지운다
    amount_usd: PositiveAmount | None = None
    transaction_date: NotFutureDate | None = None
    ticker: str | None = Field(default=None, max_length=50)
    # 배당 종목명(표시용). ticker는 종목코드 — 종목명을 ticker로 보내도 보유 종목이면 서버가 코드로 바꾼다
    ticker_name: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)
    fee: NonNegativeAmount | None = None


class TransactionResponse(BaseModel):
    id: UUID
    account_id: UUID | None
    transaction_type: TransactionType
    amount: float
    # 달러로 들어온 거래의 원래 금액 — 있으면 화면이 달러로 보인다(plans/265)
    amount_usd: float | None = None
    fee: float | None
    transaction_date: date
    ticker: str | None
    ticker_name: str | None = None
    notes: str | None
    created_at: datetime
    # MANUAL | BROKER(증권사 거래내역에서 자동으로 가져옴, plans/203)
    source: str = "MANUAL"

    model_config = {"from_attributes": True}

    @field_validator("source", mode="before")
    @classmethod
    def _flush_default(cls, v: object) -> object:
        # 막 만든 행은 flush 전이라 컬럼 기본값이 아직 None이다
        return "MANUAL" if v is None else v


class TransactionTotal(BaseModel):
    """계좌·유형별 거래 합계 — 목록 한 페이지(기본 100건)를 화면에서 더하면 오래된 기록이 빠졌다(plans/90 B2)."""

    account_id: UUID | None
    transaction_type: TransactionType
    total_amount: float
    count: int
