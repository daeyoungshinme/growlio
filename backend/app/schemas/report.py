"""연간 투자 결산 API(`api/v1/reports.py`) 스키마 — plans/261 E."""

from __future__ import annotations

from pydantic import BaseModel


class AnnualReportMonth(BaseModel):
    month: str  # "YYYY-MM"
    total_krw: float | None  # 그달 마지막 동기화 값(기록 없는 달은 None)
    net_deposit_krw: float
    market_gain_krw: float | None  # 전월 값이 없으면 None
    dividend_krw: float
    interest_krw: float


class AnnualReportResponse(BaseModel):
    year: int
    is_partial: bool  # 올해 — 아직 진행 중
    start_month: str | None  # 기초로 쓴 달(전년 12월, 없으면 그해 첫 기록 달)
    end_month: str | None
    start_total_krw: float | None
    end_total_krw: float | None
    net_deposit_krw: float
    market_gain_krw: float | None
    return_pct: float | None  # 기간 수익률(Modified Dietz, 연환산 아님)
    dividend_krw: float
    interest_krw: float
    sold_amount_krw: float
    realized_pnl_krw: float | None
    unknown_pnl_count: int
    best_month: str | None
    worst_month: str | None
    months: list[AnnualReportMonth]
