"""직접 테스트가 없던 순수 함수 경계값(plans/184 D)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.services.etf.etf_index_classifier import is_domestic_listed
from app.services.goal.goal_return_solver import future_value_monthly
from app.services.tax.tax_action_overseas import deadline_passed

_DEADLINE = date(2026, 12, 28)  # 미국 날짜


class TestDeadlinePassed:
    def test_on_or_before_deadline_is_open(self):
        assert deadline_passed(date(2026, 12, 27), _DEADLINE) is False
        assert deadline_passed(_DEADLINE, _DEADLINE) is False

    def test_two_days_after_is_closed(self):
        assert deadline_passed(date(2026, 12, 30), _DEADLINE) is True

    def test_kst_next_day_before_us_close_is_open(self):
        # KST 12/29 05:00 = ET 12/28 15:00(EST) — 마감일 장중이라 아직 주문할 수 있다
        now = datetime(2026, 12, 28, 20, 0, tzinfo=UTC)
        assert deadline_passed(date(2026, 12, 29), _DEADLINE, now=now) is False

    def test_kst_next_day_after_us_close_is_closed(self):
        # ET 12/28 16:00(EST) = UTC 21:00
        now = datetime(2026, 12, 28, 21, 0, tzinfo=UTC)
        assert deadline_passed(date(2026, 12, 29), _DEADLINE, now=now) is True


class TestIsDomesticListed:
    @pytest.mark.parametrize("market", ["KOSPI", "kosdaq"])
    def test_domestic(self, market):
        assert is_domestic_listed(market) is True

    @pytest.mark.parametrize("market", ["NASDAQ", "NYSE", "US", "TOKYO"])
    def test_overseas(self, market):
        assert is_domestic_listed(market) is False


class TestFutureValueMonthly:
    def test_zero_rate_is_plain_sum(self):
        assert future_value_monthly(1_000_000, 100_000, 0.0, 12) == 2_200_000

    def test_compounds_principal_and_payments(self):
        r = 0.01
        expected = 1_000_000 * (1 + r) ** 12 + 100_000 * (((1 + r) ** 12 - 1) / r)
        assert future_value_monthly(1_000_000, 100_000, r, 12) == pytest.approx(expected)

    def test_overflow_is_infinite(self):
        assert future_value_monthly(1.0, 1.0, 10.0, 10_000) == float("inf")
