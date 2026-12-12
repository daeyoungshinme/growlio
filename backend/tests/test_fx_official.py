"""fx_official — 과거 시세를 원화로 바꿀 때 쓰는 연준 공표 환율(plans/216)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pandas as pd
import pytest

from app.core.config import settings
from app.services.backtest.backtest_metrics import convert_prices_to_krw
from app.services.market_data import fx_official
from app.services.market_data.krw_series import USDKRW_SYMBOL, build_krw_close_frame

_FETCH = "app.services.market_signal.economic_indicator_service.fred_get_observations"


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    monkeypatch.setattr(fx_official, "_rates", {})
    monkeypatch.setattr(fx_official, "_next_refresh", 0.0)


def _obs(rows: dict[str, str]) -> list[dict]:
    return [{"date": d, "value": v} for d, v in sorted(rows.items(), reverse=True)]


async def test_fetches_once_a_day_and_skips_holidays(monkeypatch):
    monkeypatch.setattr(settings, "fred_api_key", "k")
    with patch(_FETCH, new=AsyncMock(return_value=_obs({"2012-01-02": ".", "2012-01-03": "1150.5"}))) as fetch:
        await fx_official.ensure_official_fx()
        await fx_official.ensure_official_fx()
    fetch.assert_awaited_once()
    assert fx_official._rates == {"2012-01-03": 1150.5}


async def test_failure_keeps_previous_rates_and_retries_later(monkeypatch):
    monkeypatch.setattr(settings, "fred_api_key", "k")
    monkeypatch.setattr(fx_official, "_rates", {"2012-01-03": 1150.5})
    with patch(_FETCH, new=AsyncMock(side_effect=RuntimeError("down"))) as fetch:
        await fx_official.ensure_official_fx()
        await fx_official.ensure_official_fx()  # 10분 안엔 다시 부르지 않는다
    fetch.assert_awaited_once()
    assert fx_official._rates == {"2012-01-03": 1150.5}


async def test_without_key_does_not_call(monkeypatch):
    with patch(_FETCH, new=AsyncMock()) as fetch:
        await fx_official.ensure_official_fx()
    fetch.assert_not_awaited()


def test_yahoo_only_fills_after_last_official_date(monkeypatch):
    yahoo = [("2012-06-15", 1165.0), ("2012-06-18", 1131.0), ("2012-06-19", 1157.0), ("2012-06-20", 1152.0)]
    assert fx_official.merge_official_rows(yahoo) == yahoo

    monkeypatch.setattr(fx_official, "_rates", {"2012-06-15": 1164.0, "2012-06-18": 1162.0, "2012-06-19": 1156.0})
    assert fx_official.merge_official_rows(yahoo) == [
        ("2012-06-15", 1164.0),
        ("2012-06-18", 1162.0),
        ("2012-06-19", 1156.0),
        ("2012-06-20", 1152.0),
    ]


def test_backtest_prices_ignore_yahoo_one_day_spike(monkeypatch):
    """Yahoo 환율이 하루 튀어도 달러 가격이 그대로면 원화 가격도 거의 그대로다."""
    monkeypatch.setattr(fx_official, "_rates", {"2012-06-15": 1164.0, "2012-06-18": 1162.0, "2012-06-19": 1156.0})
    days = ["2012-06-15", "2012-06-18", "2012-06-19"]
    prices, fx_start = convert_prices_to_krw(
        {"SPY": [(d, 100.0) for d in days], USDKRW_SYMBOL: [(days[0], 1165.0), (days[1], 1131.0), (days[2], 1157.0)]}
    )
    assert [p for _, p in prices["SPY"]] == [116400.0, 116200.0, 115600.0]
    assert fx_start is None


def test_frame_uses_official_rate_even_without_yahoo_fx(monkeypatch):
    monkeypatch.setattr(fx_official, "_rates", {"2026-01-05": 1400.0, "2026-01-06": 1410.0})
    idx = pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07"])
    frame, no_fx = build_krw_close_frame({"SPY": pd.Series([10.0, 10.0, 10.0], index=idx)}, {"SPY"}, ["SPY"])
    assert no_fx == []
    assert frame["SPY"].tolist() == [14000.0, 14100.0, 14100.0]
