"""화면 사용 기록 API(`api/v1/usage.py`) 스키마 — plans/158 C."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

# 프론트 `utils/usageTracking.ts`의 화면 키 형식(예: "rebalancing:진단", "tool:백테스트"). 한글·영문·숫자·공백·:/_-·
SCREEN_KEY_PATTERN = r"^[\w가-힣 :/·\-]{1,60}$"


class UsageEvent(BaseModel):
    screen: str = Field(pattern=SCREEN_KEY_PATTERN)
    count: int = Field(ge=1, le=1000)


class UsageReport(BaseModel):
    events: list[UsageEvent] = Field(min_length=1, max_length=100)


class UsageSummaryItem(BaseModel):
    screen: str
    total: int
    days_used: int
    last_day: date


class UsageSummaryResponse(BaseModel):
    days: int
    items: list[UsageSummaryItem]  # total 내림차순
