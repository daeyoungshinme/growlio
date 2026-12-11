"""종목 전일 대비 등락률(plans/200) — Naver·Yahoo 소스, 캐시, 보유 종목 조회."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pandas as pd
import pytest
import requests

from app.core.cache_store import CacheStore

_MOD = "app.services.market_data.daily_change"


# ── 소스 ─────────────────────────────────────────────────────


class TestNaverDailyChange:
    def test_parses_ratio(self, override_settings):
        from app.services.market_data.price_sync_sources import sync_naver_quote

        with patch(
            "app.services.market_data.price_sync_sources.naver_get_json",
            return_value={"fluctuationsRatio": "-1.43"},
        ):
            assert sync_naver_quote("005930")[1] == -1.43

    def test_missing_or_failure_is_none(self, override_settings):
        from app.services.market_data.price_sync_sources import sync_naver_quote

        with patch("app.services.market_data.price_sync_sources.naver_get_json", return_value={}):
            assert sync_naver_quote("005930")[1] is None
        with patch(
            "app.services.market_data.price_sync_sources.naver_get_json",
            side_effect=requests.ConnectionError("down"),
        ):
            assert sync_naver_quote("005930")[1] is None


class TestYahooDailyChanges:
    def _download(self, close: pd.DataFrame | None) -> MagicMock:
        data = MagicMock()
        data.get.return_value = close
        return data

    def test_last_two_closes(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_yahoo_daily_changes

        close = pd.DataFrame({"SPY": [600.0, 610.0, 600.0], "ONE": [None, None, 5.0]})
        with patch("yfinance.download", return_value=self._download(close)):
            out = _sync_yahoo_daily_changes([("SPY", "AMEX"), ("ONE", "NASDAQ")])
        assert out == {"SPY": pytest.approx(-1.64, abs=0.01)}  # 봉 하나뿐이면 비교 불가 — 빠진다

    def test_empty_or_failure(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_yahoo_daily_changes

        assert _sync_yahoo_daily_changes([]) == {}
        with patch("yfinance.download", return_value=self._download(None)):
            assert _sync_yahoo_daily_changes([("SPY", "AMEX")]) == {}
        with patch("yfinance.download", side_effect=Exception("rate limit")):
            assert _sync_yahoo_daily_changes([("SPY", "AMEX")]) == {}


# ── fetch_daily_changes ─────────────────────────────────────


@pytest.mark.asyncio
async def test_domestic_naver_then_yahoo_for_rest_and_caches_zero(override_settings):
    from app.services.market_data.daily_change import fetch_daily_changes
    from app.utils.cache_keys import current_price_key, daily_change_key

    cache = CacheStore()
    # 069500은 Naver 실패
    naver = MagicMock(side_effect=lambda t: {"005930": (70000.0, 0.0)}.get(t, (None, None)))
    yahoo = AsyncMock(return_value={"069500": -0.69, "SPY": 1.2})
    with (
        patch(f"{_MOD}.sync_naver_quote", naver),
        patch(f"{_MOD}.fetch_yahoo_daily_changes", yahoo),
    ):
        out = await fetch_daily_changes([("005930", "kospi"), ("069500", "KOSPI"), ("SPY", "AMEX")], cache)

    assert out == {"005930": 0.0, "069500": -0.69, "SPY": 1.2}
    assert yahoo.await_args.args[0] == [("069500", "KOSPI"), ("SPY", "AMEX")]
    # 0%도 값이다 — falsy로 캐시를 건너뛰지 않는다
    assert await cache.get(daily_change_key("005930", "KOSPI")) == "0.0"
    # 같은 Naver 응답의 현재가는 현재가 캐시에도 넣는다 — 실패한 종목은 넣지 않는다
    assert await cache.get(current_price_key("005930", "KOSPI")) == "70000.0"
    assert await cache.get(current_price_key("069500", "KOSPI")) is None


@pytest.mark.asyncio
async def test_cache_hit_skips_sources_and_missing_ticker_is_omitted(override_settings):
    from app.services.market_data.daily_change import fetch_daily_changes
    from app.utils.cache_keys import daily_change_key

    cache = CacheStore()
    await cache.set(daily_change_key("SPY", "AMEX"), "0.5", ex=60)
    yahoo = AsyncMock(return_value={})
    with patch(f"{_MOD}.fetch_yahoo_daily_changes", yahoo):
        out = await fetch_daily_changes([("SPY", "AMEX"), ("GONE", "NASDAQ")], cache)
    assert out == {"SPY": 0.5}
    assert yahoo.await_args.args[0] == [("GONE", "NASDAQ")]


@pytest.mark.asyncio
async def test_naver_circuit_open_falls_back_to_yahoo(override_settings):
    from app.services.market_data.daily_change import fetch_daily_changes
    from app.utils.circuit_breaker import CircuitOpenError

    with (
        patch(f"{_MOD}.naver_circuit.call", AsyncMock(side_effect=CircuitOpenError("naver"))),
        patch(f"{_MOD}.fetch_yahoo_daily_changes", AsyncMock(return_value={"005930": 2.0})),
    ):
        assert await fetch_daily_changes([("005930", "KOSPI")]) == {"005930": 2.0}


@pytest.mark.asyncio
async def test_lone_unpriceable_ticker_stops_hitting_yahoo(override_settings):
    """다른 종목이 캐시된 뒤 못 받는 종목만 남아도 Yahoo를 매번 부르지 않는다 — 두 번 연속 실패면 표식(plans/201)."""
    from app.services.market_data.daily_change import fetch_daily_changes
    from app.utils.cache_keys import daily_change_key

    cache = CacheStore()
    await cache.set(daily_change_key("SPY", "AMEX"), "0.5", ex=600)
    yahoo = AsyncMock(return_value={})
    with patch(f"{_MOD}.fetch_yahoo_daily_changes", yahoo):
        for _ in range(4):
            assert await fetch_daily_changes([("SPY", "AMEX"), ("GONE", "NASDAQ")], cache) == {"SPY": 0.5}
    assert yahoo.await_count == 2  # 1회차 의심, 2회차 확정 기록, 이후 건너뜀


@pytest.mark.asyncio
async def test_current_price_miss_marker_is_respected(override_settings):
    from app.services.market_data.daily_change import fetch_daily_changes
    from app.utils.cache_keys import price_miss_key

    cache = CacheStore()
    await cache.set(price_miss_key("DELISTED", "NASDAQ"), "1", ex=600)
    yahoo = AsyncMock(return_value={})
    with patch(f"{_MOD}.fetch_yahoo_daily_changes", yahoo):
        assert await fetch_daily_changes([("DELISTED", "NASDAQ")], cache) == {}
    yahoo.assert_not_awaited()


# ── get_holdings_daily_changes ─────────────────────────────


@pytest.mark.asyncio
async def test_holdings_query_releases_connection_before_fetch(mock_db, override_settings):
    from app.services.market_data.daily_change import get_holdings_daily_changes

    result = MagicMock()
    result.all.return_value = [
        SimpleNamespace(ticker="005930", market="KOSPI"),
        SimpleNamespace(ticker="SPY", market="AMEX"),
        SimpleNamespace(ticker="CASH", market="KRW"),  # 합성 항목 — 외부 조회 대상 아님
    ]
    mock_db.execute = AsyncMock(return_value=result)
    release = AsyncMock()
    fetch = AsyncMock(return_value={"005930": -1.4})
    with (
        patch(f"{_MOD}.release_read_connection", release),
        patch(f"{_MOD}.fetch_daily_changes", fetch),
    ):
        out = await get_holdings_daily_changes(uuid.uuid4(), mock_db, None)

    release.assert_awaited_once_with(mock_db)
    assert fetch.await_args.args[0] == [("005930", "KOSPI"), ("SPY", "AMEX")]
    assert out == [{"ticker": "005930", "market": "KOSPI", "change_pct": -1.4}]
