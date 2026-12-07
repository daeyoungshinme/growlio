"""적립식 투자 챌린지 스키마 (challenges.py 라우터 전용)."""

from __future__ import annotations

import re
import uuid

from pydantic import BaseModel, field_validator, model_validator

from app.models.challenge import (
    CHALLENGE_DEPOSIT,
    CHALLENGE_STATUSES,
    CHALLENGE_TYPES,
)
from app.schemas._validators import NonNegativeAmount

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _validate_month(v: str | None) -> str | None:
    if v is not None and not _MONTH_RE.match(v):
        raise ValueError("월 형식은 YYYY-MM 이어야 합니다")
    return v


def _validate_pct(v: float | None) -> float | None:
    if v is not None and not (-100 <= v <= 1000):
        raise ValueError("목표 수익률은 -100~1000% 범위여야 합니다")
    return v


def _validate_months(v: int | None) -> int | None:
    if v is not None and not (1 <= v <= 600):
        raise ValueError("연속 목표 개월수는 1~600 범위여야 합니다")
    return v


def check_type_targets(
    challenge_type: str,
    *,
    target_amount: float | None,
    target_pct: float | None,
    target_months: int | None,
    account_id: uuid.UUID | None,
) -> None:
    """유형별 목표 필드 규칙 — 생성 스키마와 수정 라우터(기존 값과 병합한 상태)가 함께 쓴다."""
    if challenge_type == CHALLENGE_DEPOSIT:
        if target_pct is not None:
            raise ValueError("입금 챌린지에는 목표 수익률을 설정할 수 없습니다")
    else:
        if account_id is not None:
            raise ValueError("수익률/평가금액 챌린지는 전체 투자자산 기준만 지원합니다")
        if target_months is not None:
            raise ValueError("이 유형에는 연속 목표 개월수를 설정할 수 없습니다")
    if challenge_type == "RETURN_PCT" and target_pct is None:
        raise ValueError("수익률 챌린지에는 목표 수익률이 필요합니다")
    if challenge_type == "TARGET_VALUE" and not target_amount:
        raise ValueError("평가금액 챌린지에는 목표 금액이 필요합니다")


class ChallengeBase(BaseModel):
    title: str
    challenge_type: str
    target_amount: NonNegativeAmount | None = None
    target_pct: float | None = None
    target_months: int | None = None
    account_id: uuid.UUID | None = None
    start_month: str
    deadline_month: str | None = None
    reminder_enabled: bool = True

    @field_validator("title")
    @classmethod
    def _validate_title(cls, v: str) -> str:
        v = v.strip()
        if not (1 <= len(v) <= 100):
            raise ValueError("제목은 1~100자여야 합니다")
        return v

    @field_validator("challenge_type")
    @classmethod
    def _validate_type(cls, v: str) -> str:
        if v not in CHALLENGE_TYPES:
            raise ValueError("지원하지 않는 챌린지 유형입니다")
        return v

    @field_validator("target_pct")
    @classmethod
    def _validate_pct(cls, v: float | None) -> float | None:
        return _validate_pct(v)

    @field_validator("target_months")
    @classmethod
    def _validate_months(cls, v: int | None) -> int | None:
        return _validate_months(v)

    @field_validator("start_month", "deadline_month")
    @classmethod
    def _validate_month_fields(cls, v: str | None) -> str | None:
        return _validate_month(v)

    @model_validator(mode="after")
    def _validate_type_targets(self) -> ChallengeBase:
        check_type_targets(
            self.challenge_type,
            target_amount=self.target_amount,
            target_pct=self.target_pct,
            target_months=self.target_months,
            account_id=self.account_id,
        )
        if self.deadline_month is not None and self.deadline_month < self.start_month:
            raise ValueError("마감 월은 시작 월보다 빠를 수 없습니다")
        return self


class ChallengeCreate(ChallengeBase):
    pass


class ChallengeUpdate(BaseModel):
    title: str | None = None
    target_amount: NonNegativeAmount | None = None
    target_pct: float | None = None
    target_months: int | None = None
    deadline_month: str | None = None
    reminder_enabled: bool | None = None
    status: str | None = None

    # 명시적 null은 NOT NULL 컬럼(title·reminder_enabled·status)에 그대로 들어가 500이 났다 — 생략만 허용한다.
    # 범위 검증은 생성과 같은 규칙을 쓴다(없으면 Numeric 오버플로 500·음수 진행률, plans/61 A3).
    @field_validator("title", "reminder_enabled", "status", mode="before")
    @classmethod
    def _reject_null(cls, v: object) -> object:
        if v is None:
            raise ValueError("null로 비울 수 없는 필드입니다")
        return v

    @field_validator("target_pct")
    @classmethod
    def _validate_pct(cls, v: float | None) -> float | None:
        return _validate_pct(v)

    @field_validator("target_months")
    @classmethod
    def _validate_months(cls, v: int | None) -> int | None:
        return _validate_months(v)

    @field_validator("title")
    @classmethod
    def _validate_title(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not (1 <= len(v) <= 100):
            raise ValueError("제목은 1~100자여야 합니다")
        return v

    @field_validator("deadline_month")
    @classmethod
    def _validate_month_fields(cls, v: str | None) -> str | None:
        return _validate_month(v)

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str | None) -> str | None:
        if v is not None and v not in CHALLENGE_STATUSES:
            raise ValueError("지원하지 않는 상태입니다")
        return v


class ChallengeMonth(BaseModel):
    month: str  # "2026-01"
    net_krw: float
    satisfied: bool  # 순입금 > 0
    target_met: bool  # 순입금 >= target_amount (target_amount 없으면 satisfied와 동일)


class ChallengeProgress(BaseModel):
    progress_pct: float | None = None
    current_streak: int = 0
    longest_streak: int = 0
    this_month_net_krw: float = 0.0
    this_month_satisfied: bool = False
    this_month_target_met: bool = False
    current_value_krw: float | None = None
    current_return_pct: float | None = None
    months: list[ChallengeMonth] = []
    is_expired: bool = False  # 마감월(deadline_month)이 지났다 — 표시 전용, status는 바꾸지 않는다
    months_left: int | None = None  # 이번 달부터 마감월까지 남은 개월 수(마감월 없으면 None)


class ChallengeResponse(BaseModel):
    id: uuid.UUID
    title: str
    challenge_type: str
    target_amount: float | None
    target_pct: float | None
    target_months: int | None
    account_id: uuid.UUID | None
    start_month: str
    deadline_month: str | None
    reminder_enabled: bool
    status: str
    completed_at: str | None
    created_at: str
    progress: ChallengeProgress


class ChallengeSummary(BaseModel):
    needs_attention: bool
    count: int  # 이번 달 미충족 ACTIVE 입금 챌린지 수 — 독려 기간(매월 20일~) 밖에서는 조회하지 않아 항상 0
