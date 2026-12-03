"""AUTO 모드 스케줄일 판정(alerts.calculator.is_auto_schedule_day / next_auto_schedule_date) — 계획 37 E5.

AUTO 잡은 장이 열린 거래일에만 돌기 때문에 지정일이 주말·KRX 휴장일이면 다음 거래일로 미뤄야 그달 실행이
누락되지 않는다(휴장일은 plans/122 A1).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from app.services.alerts.calculator import is_auto_schedule_day, next_auto_schedule_date
from app.utils.market_hours import is_krx_trading_day


def _alert(schedule_type="MONTHLY", day_of_month=None, day_of_week=None, last_triggered_at=None):
    return SimpleNamespace(
        schedule_type=schedule_type,
        schedule_day_of_month=day_of_month,
        schedule_day_of_week=day_of_week,
        last_triggered_at=last_triggered_at,
    )


def test_daily_is_always_due():
    assert is_auto_schedule_day(_alert("DAILY"), date(2026, 9, 26))


def test_monthly_weekday_target_is_due_only_on_that_day():
    alert = _alert(day_of_month=25)
    assert is_auto_schedule_day(alert, date(2026, 11, 25))  # 수요일
    assert not is_auto_schedule_day(alert, date(2026, 11, 24))
    assert not is_auto_schedule_day(alert, date(2026, 11, 26))


def test_monthly_weekend_target_rolls_to_next_monday():
    alert = _alert(day_of_month=25)  # 2026-10-25 = 일요일
    assert not is_auto_schedule_day(alert, date(2026, 10, 23))
    assert not is_auto_schedule_day(alert, date(2026, 10, 25))
    assert is_auto_schedule_day(alert, date(2026, 10, 26))


def test_month_end_weekend_target_rolls_into_next_month():
    # 2026-02-28 = 토요일, 3월 2일(월)은 삼일절 대체 휴장 → 3월 3일(화)
    alert = _alert(day_of_month=28)
    assert not is_auto_schedule_day(alert, date(2026, 3, 2))
    assert is_auto_schedule_day(alert, date(2026, 3, 3))
    assert not is_auto_schedule_day(alert, date(2026, 3, 4))


def test_monthly_target_on_krx_holiday_rolls_to_next_trading_day():
    alert = _alert(day_of_month=25)  # 2026-09-25 = 추석(금) → 9월 28일(월)
    assert not is_auto_schedule_day(alert, date(2026, 9, 25))
    assert is_auto_schedule_day(alert, date(2026, 9, 28))


@pytest.mark.parametrize(
    ("day_of_week", "today", "expected"),
    [
        (2, date(2026, 9, 30), True),  # 수요일 지정 · 수요일
        (2, date(2026, 10, 1), False),
        (5, date(2026, 9, 26), False),  # 토요일 지정 · 토요일(장 안 열림)
        (5, date(2026, 9, 28), True),  # 토요일 지정 → 다음 월요일
        (6, date(2026, 9, 28), True),  # 일요일 지정 → 다음 월요일
    ],
)
def test_weekly(day_of_week, today, expected):
    assert is_auto_schedule_day(_alert("WEEKLY", day_of_week=day_of_week), today) is expected


def test_quarterly_respects_cooldown():
    recent = _alert("QUARTERLY", day_of_month=25, last_triggered_at=datetime(2026, 10, 26, tzinfo=UTC))
    assert not is_auto_schedule_day(recent, date(2026, 11, 25))
    old = _alert("QUARTERLY", day_of_month=25, last_triggered_at=datetime(2026, 8, 25, tzinfo=UTC))
    assert is_auto_schedule_day(old, date(2026, 11, 25))


def test_next_auto_schedule_date_excludes_today_and_rolls_weekend():
    alert = _alert(day_of_month=25)
    assert next_auto_schedule_date(alert, date(2026, 10, 22)) == date(2026, 10, 26)
    assert next_auto_schedule_date(alert, date(2026, 11, 25)) == date(2026, 12, 28)  # 12-25 성탄절 휴장


# ── NOTIFY(should_fire_today)·AUTO 공용 규칙 일관성 (docs/plans/39 N2) ─────────────


def _days(start: date, n: int):
    from datetime import timedelta

    return [start + timedelta(days=i) for i in range(n)]


def _oracle_notify(alert, d: date) -> bool:
    """NOTIFY 규칙 — 지정일이 평일이면 그날, 주말이면 월요일(운영 서버가 주말에 쉰다, plans/168)."""
    from datetime import timedelta

    if d.weekday() >= 5:
        return False
    candidates = [d, d - timedelta(days=1), d - timedelta(days=2)] if d.weekday() == 0 else [d]
    return any(_designated(alert, c, d) for c in candidates)


def _designated(alert, d: date, fire_day: date) -> bool:
    import calendar

    s = alert.schedule_type
    if s == "WEEKLY":
        return d.weekday() == (alert.schedule_day_of_week or 0)
    due = d.day == min(alert.schedule_day_of_month or 1, calendar.monthrange(d.year, d.month)[1])
    if s == "MONTHLY" or not due or alert.last_triggered_at is None:
        return due
    return (fire_day - alert.last_triggered_at.date()).days >= {"QUARTERLY": 80, "SEMIANNUAL": 170, "ANNUAL": 350}[s]


_CONSISTENCY_ALERTS = [
    _alert("WEEKLY", day_of_week=2),
    _alert("WEEKLY", day_of_week=6),
    _alert("MONTHLY", day_of_month=1),
    _alert("MONTHLY", day_of_month=25),
    _alert("MONTHLY", day_of_month=31),
    _alert("QUARTERLY", day_of_month=15, last_triggered_at=datetime(2026, 1, 15, 1, tzinfo=UTC)),
    _alert("ANNUAL", day_of_month=31, last_triggered_at=None),
]


@pytest.mark.parametrize("alert", _CONSISTENCY_ALERTS)
def test_notify_and_auto_share_rules(alert):
    """NOTIFY는 주말만 월요일로 밀리고, 거래일 NOTIFY 발송일은 AUTO에서도 실행일이다(차이는 주말·휴장 이월뿐)."""
    from datetime import timedelta
    from unittest.mock import patch

    from app.services.alerts import calculator

    for d in _days(date(2026, 1, 1), 730):
        with patch.object(calculator, "today_kst", return_value=d):
            notify = calculator.should_fire_today(alert)
        assert notify == _oracle_notify(alert, d), d
        if notify and is_krx_trading_day(d):
            assert is_auto_schedule_day(alert, d), d
        if is_auto_schedule_day(alert, d) and not notify:
            assert is_krx_trading_day(d), d
            assert not is_krx_trading_day(d - timedelta(days=1)), d  # 휴장 지정일이 다음 거래일로 밀린 경우만


# ── upcoming_schedule_date (진단 "다음 예정일", plans/136) ─────────────────────


def _mode_alert(mode, **kwargs):
    alert = _alert(**kwargs)
    alert.mode = mode
    return alert


def test_upcoming_includes_today_until_fired():
    from app.services.alerts.calculator import upcoming_schedule_date

    alert = _mode_alert("NOTIFY", day_of_month=19)
    assert upcoming_schedule_date(alert, date(2026, 11, 19)) == date(2026, 11, 19)

    fired = _mode_alert("NOTIFY", day_of_month=19, last_triggered_at=datetime(2026, 11, 19, 0, 0, tzinfo=UTC))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.services.alerts.calculator.already_fired_today", lambda _a: True)
        # 2026-12-19는 토요일 → 월요일(plans/168)
        assert upcoming_schedule_date(fired, date(2026, 11, 19)) == date(2026, 12, 21)


def test_upcoming_auto_rolls_to_trading_day_but_notify_only_past_weekend():
    from app.services.alerts.calculator import upcoming_schedule_date

    # 2026-12-25 성탄절(금) — AUTO는 다음 거래일 12-28(월), NOTIFY는 지정일 그대로
    assert upcoming_schedule_date(_mode_alert("AUTO", day_of_month=25), date(2026, 12, 1)) == date(2026, 12, 28)
    assert upcoming_schedule_date(_mode_alert("NOTIFY", day_of_month=25), date(2026, 12, 1)) == date(2026, 12, 25)
    # 2026-12-05(토) — NOTIFY도 월요일로
    assert upcoming_schedule_date(_mode_alert("NOTIFY", day_of_month=5), date(2026, 12, 1)) == date(2026, 12, 7)
