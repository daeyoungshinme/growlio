"""krw_series — 날짜로 맞춘 원화 주간 수익률(plans/215)."""

from __future__ import annotations

import random
from unittest.mock import AsyncMock, patch

import numpy as np
import pandas as pd
import pytest

from app.core.cache_store import CacheStore
from app.services.estimation import annualized_weekly_covariance, common_week_returns
from app.services.market_data.krw_series import (
    USDKRW_SYMBOL,
    fetch_weekly_krw_returns,
    get_weekly_krw_returns,
    is_usd_symbol,
)

_MOD = "app.services.market_data.krw_series"


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [("SPY", True), ("BRK-B", True), ("^GSPC", True), ("005930.KS", False), ("7203.T", False), ("USDKRW=X", False)],
)
def test_is_usd_symbol(symbol, expected):
    assert is_usd_symbol(symbol) is expected


def _same_index_two_markets() -> dict[str, pd.Series]:
    """같은 지수를 따르는 미국(달러)·국내(원화) ETF — 휴장일이 서로 다르고 환율도 움직인다."""
    rng = random.Random(7)
    dates = pd.bdate_range("2025-11-03", periods=285)
    index = np.cumprod([1 + rng.gauss(0.0005, 0.01) for _ in dates]) * 100
    fx = np.cumprod([1 + rng.gauss(0.0, 0.004) for _ in dates]) * 1300
    us = pd.Series(index, index=dates)
    kr = pd.Series(index * fx / 100, index=dates)
    return {
        "SPY": us.drop(dates[[10, 60, 130, 200]]),
        "360750.KS": kr.drop(dates[[25, 26, 90, 91, 92, 170, 240]]),
        USDKRW_SYMBOL: pd.Series(fx, index=dates),
    }


def _correlation(cov: np.ndarray) -> float:
    return float(cov[0, 1] / np.sqrt(cov[0, 0] * cov[1, 1]))


def test_same_index_in_two_markets_is_highly_correlated():
    closes = _same_index_two_markets()
    with patch(f"{_MOD}.fetch_yf_close_series", return_value=closes) as fetch:
        result = fetch_weekly_krw_returns(["SPY", "360750.KS"])
    assert USDKRW_SYMBOL in fetch.call_args.args[0]
    rets = common_week_returns(["SPY", "360750.KS"], result)
    assert rets.shape[1] >= 45
    assert _correlation(annualized_weekly_covariance(rets)) > 0.95

    # 예전 방식(날짜를 버리고 뒤에서부터 순번으로 짝짓기)은 상관이 사라졌다
    a, b = (closes[s].pct_change().dropna().to_numpy() for s in ("SPY", "360750.KS"))
    n = min(len(a), len(b))
    assert float(np.corrcoef(a[-n:], b[-n:])[0, 1]) < 0.6


def test_missing_fx_drops_usd_symbols_only():
    closes = _same_index_two_markets()
    closes.pop(USDKRW_SYMBOL)
    with patch(f"{_MOD}.fetch_yf_close_series", return_value=closes):
        assert set(fetch_weekly_krw_returns(["SPY", "360750.KS"])) == {"360750.KS"}


def test_domestic_only_does_not_request_fx():
    with patch(f"{_MOD}.fetch_yf_close_series", return_value={}) as fetch:
        assert fetch_weekly_krw_returns(["005930.KS"]) == {}
    assert fetch.call_args.args[0] == ["005930.KS"]
    assert fetch_weekly_krw_returns([]) == {}


def test_common_weeks_only():
    rets = common_week_returns(["A", "B"], {"A": {"w1": 0.1, "w2": 0.2, "w3": 0.3}, "B": {"w2": 0.5, "w3": 0.6}})
    assert rets.tolist() == [[0.2, 0.3], [0.5, 0.6]]


@pytest.mark.asyncio
async def test_symbols_are_cached_individually_and_misses_are_retried(override_settings):
    cache = CacheStore()
    fetch = AsyncMock(return_value={"A": {"2026-01-02": 0.01}})
    with patch(f"{_MOD}.run_yf_bounded", new=fetch):
        first = await get_weekly_krw_returns(cache, ["A", "B", "A"])
        second = await get_weekly_krw_returns(cache, ["A", "B"])
    assert first == second == {"A": {"2026-01-02": 0.01}}
    assert [c.args[1] for c in fetch.await_args_list] == [["A", "B"], ["B"]]
