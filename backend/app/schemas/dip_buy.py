"""낙폭 추매 안내(plans/147·148) 요청·응답 스키마."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas._validators import NonNegativeAmount, PositiveAmount
from app.services.dip_buy_calculator import NOTIFY_DAY_RANGE, validate_tiers
from app.services.dip_buy_reserve import MAX_RESERVE_ACCOUNTS

DipBuyIndex = Literal["QQQ", "SPY"]
NotifyMode = Literal["ON_REACH", "MONTHLY_DAY"]
ReserveSource = Literal["MANUAL", "ACCOUNTS"]


class DipBuyTier(BaseModel):
    drawdown_pct: float = Field(..., ge=1, le=60)
    ratio_pct: float = Field(..., ge=1, le=100)


class DipBuySettingsUpsert(BaseModel):
    # MANUAL이면 필수. ACCOUNTS면 생략 가능(저장값 유지)
    reserve_krw: NonNegativeAmount | None = None
    notify_mode: NotifyMode = "ON_REACH"
    notify_day: int | None = Field(None, ge=NOTIFY_DAY_RANGE[0], le=NOTIFY_DAY_RANGE[1])
    is_active: bool = True
    # 여윳돈 출처(plans/176) — ACCOUNTS면 고른 계좌 현금 합 − 남겨둘 금액
    reserve_source: ReserveSource = "MANUAL"
    reserve_account_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_RESERVE_ACCOUNTS)
    reserve_keep_krw: NonNegativeAmount = 0

    @model_validator(mode="after")
    def _day_required(self) -> DipBuySettingsUpsert:
        if self.notify_mode == "MONTHLY_DAY" and self.notify_day is None:
            raise ValueError("매달 알림 받을 날짜를 정해주세요.")
        if self.reserve_source == "MANUAL" and self.reserve_krw is None:
            raise ValueError("여윳돈 금액을 입력해주세요.")
        if self.reserve_source == "ACCOUNTS" and not self.reserve_account_ids:
            raise ValueError("여윳돈으로 쓸 계좌를 하나 이상 골라주세요.")
        return self


class DipBuyRuleUpsert(BaseModel):
    index_ticker: DipBuyIndex
    allocation_pct: float = Field(..., ge=1, le=100)
    tiers: list[DipBuyTier]
    is_active: bool = True
    # 배분 합계가 100을 넘으면 다른 규칙 배분을 비율대로 줄여 맞춘다(끄면 400)
    shrink_others: bool = False

    @field_validator("tiers")
    @classmethod
    def _tiers(cls, v: list[DipBuyTier]) -> list[DipBuyTier]:
        error = validate_tiers([t.model_dump() for t in v])
        if error:
            raise ValueError(error)
        return v


class DipBuyComplete(BaseModel):
    """추매 완료 기록 — `amount_krw`는 실제로 산 금액(없으면 안내 금액)."""

    amount_krw: PositiveAmount | None = None
    # 산 계좌 — 계좌 여윳돈일 때 고른 계좌 중 하나(하나뿐이면 생략 가능)
    account_id: uuid.UUID | None = None


class DipBuyTierStatus(BaseModel):
    tier: int
    drawdown_pct: float
    ratio_pct: float
    amount_krw: float
    state: Literal["DONE", "DUE", "WAITING"]
    done_amount_krw: float | None = None


class DipBuyEtf(BaseModel):
    """안내 금액으로 이 ETF만 산다면 — 같은 지수 ETF끼리는 대안."""

    ticker: str
    name: str
    market: str
    price_krw: float
    shares: int
    amount_krw: float
    amount_usd: float | None = None  # 해외 종목이면 필요 달러(환율 실값일 때만)
    price_usd: float | None = None  # 해외 종목 1주 달러가(환율 실값일 때만)
    tier_price_krw: list[float] = []  # 규칙 구간 순서대로 도달 시 1주가 추정(낙폭 모르면 빈 목록)
    tier_price_usd: list[float] | None = None  # 해외 종목·환율 실값일 때만


class DipBuyReserveAccountOut(BaseModel):
    account_id: uuid.UUID
    name: str
    asset_type: str
    deposit_krw: float
    deposit_usd: float  # 여행 등 추가 환전 항목에 둔 달러를 뺀 값
    cash_krw: float  # 원화 + 달러 환산
    as_of: datetime | None  # 잔액 기준 시각(브로커는 마지막 동기화, 수기는 마지막 수정)
    is_manual: bool = False  # 수기 계좌 — 동기화 대신 사용자가 잔액을 고쳐야 추매가 반영된다


class DipBuySettingsOut(BaseModel):
    reserve_krw: float  # 지금 여윳돈 — ACCOUNTS면 계산값
    notify_mode: NotifyMode
    notify_day: int | None
    is_active: bool
    reserve_source: ReserveSource = "MANUAL"
    reserve_account_ids: list[uuid.UUID] = []
    reserve_keep_krw: float = 0
    manual_reserve_krw: float = 0  # 직접 입력 저장값(계좌 모드에서 직접 입력으로 돌아갈 때 채우는 값)
    reserve_accounts: list[DipBuyReserveAccountOut] = []
    pending_spent_krw: float = 0  # 계좌 잔액에 아직 반영 안 된 추매액
    usd_rate_is_live: bool = True
    missing_account_count: int = 0  # 골랐지만 지금은 없는(삭제된) 계좌 수


class DipBuyRuleStatus(BaseModel):
    id: uuid.UUID
    index_ticker: DipBuyIndex
    allocation_pct: float
    is_active: bool
    base_krw: float  # 이 규칙 몫(사이클 중이면 고정 기준액)
    spent_krw: float  # 이번 사이클 추매액
    remaining_krw: float
    tiers: list[DipBuyTierStatus]
    drawdown_pct: float | None  # 52주 고점 대비(%, 0 이하). None = 확인 불가
    due_amount_krw: float
    due_tiers: list[int]
    etfs: list[DipBuyEtf]
    reset_drawdown_pct: float  # 고점 대비 이 % 이내로 회복하면 사이클 종료(3%와 첫 구간 절반 중 얕은 값)


class DipBuyStatusResponse(BaseModel):
    settings: DipBuySettingsOut | None
    rules: list[DipBuyRuleStatus]
    next_notify_date: date | None  # 알림 방식이 매달 정한 날일 때만
    due_amount_krw: float
    # 전술 연동 정기 적립식 자동매수가 방어 국면이라 보류 중인 포트폴리오(추매는 별개로 안내)
    dca_held_portfolios: list[str]
    # 등록 후보 ETF 중 QQQ·SPY 지수를 추종하는 ETF가 하나라도 있는지(없으면 금액만 안내)
    has_candidates: bool
    # 지수별 52주 고점 대비 낙폭(규칙이 없는 지수도) — None = 확인 불가
    index_drawdowns: dict[str, float | None]
    reset_drawdown_pct: float
