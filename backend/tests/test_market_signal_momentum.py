"""매크로 위험지수 변화 속도 가산(plans/190) — 지표 상한 안에서만 더한다."""

from unittest.mock import AsyncMock, patch

import pytest

from app.services.market_signal.market_signal_indicators import (
    fetch_high_yield_spread_signal,
    fetch_vix_signal,
    fetch_yield_curve_signal,
)
from app.services.market_signal.market_signal_scoring import (
    curve_uninversion_points,
    hy_widening_points,
    vix_spike_points,
)

_FRED = "app.services.market_signal.economic_indicator_service.fred_get_observations"


def _obs(values_newest_first: list[float]) -> list[dict]:
    return [{"date": f"2026-12-{31 - i:02d}", "value": str(v)} for i, v in enumerate(values_newest_first)]


@pytest.mark.parametrize(
    ("latest", "five_back", "expected"),
    [(26.0, 20.0, 2), (25.9, 20.0, 0), (19.0, 12.0, 0), (30.0, None, 0), (40.0, 0.0, 0)],
)
def test_vix_spike_points(latest, five_back, expected):
    assert vix_spike_points(latest, five_back) == expected


@pytest.mark.parametrize(
    ("latest", "month_back", "expected"), [(4.5, 3.5, 2), (4.0, 3.5, 1), (3.9, 3.5, 0), (5.0, None, 0)]
)
def test_hy_widening_points(latest, month_back, expected):
    assert hy_widening_points(latest, month_back) == expected


@pytest.mark.parametrize(
    ("latest", "recent_min", "expected"), [(0.2, -0.3, 2), (-0.1, -0.3, 0), (0.6, 0.1, 0), (0.2, None, 0)]
)
def test_curve_uninversion_points(latest, recent_min, expected):
    assert curve_uninversion_points(latest, recent_min) == expected


async def test_vix_spike_adds_within_cap():
    # 최신 22(MEDIUM 1점), 5거래일 전 16 → +37.5% → +2 → 3점
    values = [22.0, 21.0, 20.0, 18.0, 17.0, 16.0] + [15.0] * 24
    with patch(_FRED, AsyncMock(return_value=_obs(values))):
        result = await fetch_vix_signal()
    assert result is not None
    assert result["sub_score"] == 3
    assert result["momentum_points"] == 2
    assert "급등" in result["momentum_reason"]


async def test_vix_spike_capped_at_tier_max():
    values = [35.0, 30.0, 28.0, 26.0, 25.0, 20.0] + [18.0] * 24
    with patch(_FRED, AsyncMock(return_value=_obs(values))):
        result = await fetch_vix_signal()
    assert result is not None
    assert result["sub_score"] == 4  # HIGH 4 + 가산 2 → 상한 4


async def test_hy_widening_adds():
    values = [4.6] + [4.0] * 19 + [3.5] * 10  # 20번째 이전 값 3.5 → +1.1%p
    with patch(_FRED, AsyncMock(return_value=_obs(values))):
        result = await fetch_high_yield_spread_signal()
    assert result is not None
    assert result["sub_score"] == 1 + 2
    assert result["prev_value"] == 3.5


async def test_curve_uninversion_adds_and_caps():
    values = [0.2] * 30 + [-0.4] * 100  # 지금 양수(FLAT 1점), 6개월 안에 역전
    with patch(_FRED, AsyncMock(return_value=_obs(values))):
        result = await fetch_yield_curve_signal()
    assert result is not None
    assert result["sub_score"] == 3
    assert result["momentum_points"] == 2


async def test_curve_without_enough_history_no_momentum():
    with patch(_FRED, AsyncMock(return_value=_obs([0.2] * 5))):
        result = await fetch_yield_curve_signal()
    assert result is not None
    assert result["momentum_points"] == 0
    assert result["sub_score"] == 1


async def test_curve_inversion_older_than_window_ignored():
    """6개월(126거래일)보다 오래된 역전은 가산하지 않는다 — 1년 창은 너무 자주 켜졌다."""
    values = [0.2] * 130 + [-0.4] * 10
    with patch(_FRED, AsyncMock(return_value=_obs(values))):
        result = await fetch_yield_curve_signal()
    assert result is not None
    assert result["momentum_points"] == 0
