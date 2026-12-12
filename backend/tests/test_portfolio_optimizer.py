"""portfolio_optimizer.py 단위 테스트 — 현재·목표의 위험-수익 위치(plans/215 B4·B5)."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pytest

from app.services.portfolio_optimizer import RISK_FREE_RATE_PCT, compute_risk_return_positions


def _weeks(n: int, *, mean: float, vol: float, seed: int, skip: int = 0) -> dict[str, float]:
    rng = random.Random(seed)
    start = date(2025, 1, 3)
    return {(start + timedelta(weeks=i)).isoformat(): rng.gauss(mean, vol) for i in range(skip, n)}


_RETURNS = {
    "A": _weeks(50, mean=0.004, vol=0.02, seed=1),
    "B": _weeks(50, mean=0.001, vol=0.04, seed=2),
    "C": _weeks(50, mean=-0.001, vol=0.01, seed=3),
}


def test_same_weights_give_same_position():
    """목표대로 보유하면 변화가 없다 — 양쪽을 같은 추정치로 계산한다."""
    w = {"A": 0.5, "B": 0.5}
    current, target = compute_risk_return_positions(w, dict(w), _RETURNS)
    assert current == target
    assert current["risk"] > 0


def test_cash_share_scales_position_toward_risk_free():
    full, half = compute_risk_return_positions({"A": 1.0}, {"A": 0.5}, _RETURNS)
    assert half["risk"] == pytest.approx(full["risk"] / 2, abs=0.01)
    assert half["return"] == pytest.approx(full["return"] / 2 + RISK_FREE_RATE_PCT / 2, abs=0.01)


def test_all_cash_target_is_riskless():
    current, target = compute_risk_return_positions({"A": 1.0}, {}, _RETURNS)
    assert current is not None
    assert target == {"risk": 0.0, "return": RISK_FREE_RATE_PCT}


def test_expected_returns_differ_between_holdings():
    """축소추정의 노이즈 가정은 % 단위다 — 소수로 넘기면 3종목 이상에서 기대수익이 전부 같아졌다."""
    returns = {
        "A": _weeks(50, mean=0.012, vol=0.01, seed=1),
        "B": _weeks(50, mean=0.0, vol=0.01, seed=2),
        "C": _weeks(50, mean=-0.006, vol=0.01, seed=3),
    }
    high, low = compute_risk_return_positions({"A": 1.0}, {"B": 0.5, "C": 0.5}, returns)
    assert high["return"] > low["return"] + 10


def test_weights_above_total_are_capped():
    """합산 제외 계좌가 섞여 비중 합이 1을 넘어도 빚낸 투자로 보지 않는다."""
    over, full = compute_risk_return_positions({"A": 1.5}, {"A": 1.0}, _RETURNS)
    assert over == full


def test_missing_prices_return_none_for_that_side():
    current, target = compute_risk_return_positions({"X": 1.0}, {"A": 1.0}, _RETURNS)
    assert current is None
    assert target is not None


def test_short_history_symbol_is_dropped_and_rest_renormalized():
    returns = {**_RETURNS, "NEW": _weeks(50, mean=0.0, vol=0.02, seed=9, skip=45)}
    current, target = compute_risk_return_positions({"A": 0.5, "NEW": 0.5}, {"A": 1.0}, returns)
    assert current == target


def test_no_prices_at_all():
    assert compute_risk_return_positions({"A": 1.0}, {"B": 1.0}, {}) == (None, None)


def test_new_listing_does_not_shorten_other_holdings_return():
    """석 달 된 종목이 섞여도 기존 종목의 기대수익률은 자기 1년 이력으로 낸다(plans/216 D3)."""
    old = {f"2026-{i:03d}": (0.0 if i < 40 else 0.02) for i in range(52)}  # 앞 40주 0%, 최근 12주 주 2%
    young = {f"2026-{i:03d}": 0.001 * (-1) ** i for i in range(40, 52)}
    alone, _ = compute_risk_return_positions({"OLD": 1.0}, {"OLD": 1.0}, {"OLD": old})
    mixed, _ = compute_risk_return_positions({"OLD": 1.0}, {"NEW": 1.0}, {"OLD": old, "NEW": young})
    assert alone is not None
    assert mixed is not None
    assert mixed["return"] == alone["return"]
