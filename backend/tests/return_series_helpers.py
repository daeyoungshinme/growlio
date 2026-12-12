"""수익률 시계열 테스트 헬퍼 — 추천은 주 마감일이 붙은 주간 수익률을 받는다(`krw_series.WeeklyReturns`)."""

from __future__ import annotations

import math
from datetime import date, timedelta

_LAST_WEEK = date(2026, 12, 11)


def weekly_from_daily(daily: list[float]) -> dict[str, float]:
    """일별 수익률을 최근부터 5일씩 묶어 {주 마감일: 주간 수익률}로 바꾼다. 남는 앞부분은 버린다."""
    weeks = len(daily) // 5
    recent = daily[len(daily) - weeks * 5 :]
    return {
        (_LAST_WEEK - timedelta(weeks=weeks - 1 - i)).isoformat(): math.prod(1 + r for r in recent[i * 5 : i * 5 + 5])
        - 1
        for i in range(weeks)
    }
