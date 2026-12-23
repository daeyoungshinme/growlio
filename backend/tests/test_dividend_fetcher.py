"""dividend_fetcher.py 단위 테스트 — fetch_ticker_dividend_info 폴백 체인."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_EMPTY_NAVER = {"dps": 0, "dividend_yield": 0, "dividend_months": []}


@pytest.fixture
def mock_cache():
    cache = AsyncMock()
    cache.get = AsyncMock(return_value=None)
    cache.setex = AsyncMock()
    cache.delete = AsyncMock()
    return cache


async def _call_fetcher(ticker, market, cache, kis_creds=None, dart_key="test"):
    """fetch_ticker_dividend_info 호출 헬퍼."""
    from app.services.dividend.fetcher import fetch_ticker_dividend_info

    sem = asyncio.Semaphore(1)
    return await fetch_ticker_dividend_info(
        ticker=ticker,
        market=market,
        cache=cache,
        sem=sem,
        kis_creds=kis_creds,
        dart_key=dart_key,
    )


class TestFetchTickerDividendInfo:
    @pytest.mark.asyncio
    async def test_cache_hit_skips_network(self, mock_cache, override_settings):
        """Cache 캐시에 dps + yield 있으면 네트워크 소스 생략 후 반환."""
        # months cache hit
        mock_cache.get = AsyncMock(
            side_effect=[
                json.dumps([3, 6, 9, 12]).encode(),  # months cache
                json.dumps({"dps": 500.0, "yield_decimal": 0.025}).encode(),  # info cache
            ]
        )

        with patch("app.services.dividend.fetcher.sync_yahoo_dividend_info") as mock_yahoo:
            result = await _call_fetcher("AAPL", "NASDAQ", mock_cache)

        mock_yahoo.assert_not_called()
        assert result[0] == pytest.approx(0.025)  # yield_decimal
        assert result[1] == pytest.approx(500.0)  # dps

    @pytest.mark.asyncio
    async def test_foreign_ticker_yahoo_used(self, mock_cache, override_settings):
        """해외 종목은 Yahoo Finance 사용 (Naver 미사용)."""
        mock_cache.get = AsyncMock(return_value=None)

        yahoo_result = {"dividend_yield": 0.015, "dps": 1.0, "ex_dividend_date": None}

        loop_mock = MagicMock()

        async def fake_executor(_, fn, *args):
            if callable(fn):
                return fn(*args)
            return None

        loop_mock.run_in_executor = fake_executor

        with (
            patch("app.services.dividend.fetcher.sync_yahoo_dividend_info", return_value=yahoo_result),
            patch("app.services.dividend.fetcher.sync_naver_etf_dividend_info") as mock_naver,
            patch("app.services.dividend.fetcher.sync_fetch_dividend_months", return_value=[3, 9]),
            patch("asyncio.get_running_loop", return_value=loop_mock),
        ):
            result = await _call_fetcher("AAPL", "NASDAQ", mock_cache)

        mock_naver.assert_not_called()
        assert result[0] == pytest.approx(0.015)

    @pytest.mark.asyncio
    async def test_known_schedule_used_directly(self, mock_cache, override_settings):
        """KNOWN_DIVIDEND_SCHEDULES에 있는 종목은 배당월 직접 사용."""
        from app.services.dividend.constants import KNOWN_DIVIDEND_SCHEDULES

        # 비어 있으면 조용히 skip하지 않고 실패한다 — 이 테스트가 지키는 경로가 사라졌다는 뜻이다(plans/116 D5)
        assert KNOWN_DIVIDEND_SCHEDULES, "KNOWN_DIVIDEND_SCHEDULES is empty"

        known_ticker, known_market = next(iter(KNOWN_DIVIDEND_SCHEDULES.keys()))
        expected_months = KNOWN_DIVIDEND_SCHEDULES[(known_ticker, known_market.upper())]

        mock_cache.get = AsyncMock(return_value=None)

        yahoo_result = {"dividend_yield": 0.02, "dps": 100.0, "ex_dividend_date": None}

        loop_mock = MagicMock()

        async def fake_executor(_, fn, *args):
            if callable(fn):
                return fn(*args)
            return None

        loop_mock.run_in_executor = fake_executor

        # 첫 known 종목은 국내(005930)라 Naver가 먼저 호출됨 — 패치 누락 시 실네트워크로 CI가 timeout
        with (
            patch("app.services.dividend.fetcher.sync_naver_etf_dividend_info", return_value=dict(_EMPTY_NAVER)),
            patch("app.services.dividend.fetcher.sync_yahoo_dividend_info", return_value=yahoo_result),
            patch("app.services.dividend.fetcher.sync_fetch_dividend_months", return_value=[]),
            patch("asyncio.get_running_loop", return_value=loop_mock),
        ):
            result = await _call_fetcher(known_ticker, known_market, mock_cache)

        # months from KNOWN_DIVIDEND_SCHEDULES should be used
        assert result[2] == expected_months

    @pytest.mark.asyncio
    async def test_months_cached_in_cache(self, mock_cache, override_settings):
        """배당월 조회 후 Cache에 캐시 저장."""
        mock_cache.get = AsyncMock(return_value=None)

        yahoo_result = {"dividend_yield": 0.02, "dps": 1.5, "ex_dividend_date": None}

        loop_mock = MagicMock()

        async def fake_executor(_, fn, *args):
            if callable(fn):
                return fn(*args)
            return None

        loop_mock.run_in_executor = fake_executor

        with (
            patch("app.services.dividend.fetcher.sync_yahoo_dividend_info", return_value=yahoo_result),
            patch("app.services.dividend.fetcher.sync_fetch_dividend_months", return_value=[3, 9]),
            patch("asyncio.get_running_loop", return_value=loop_mock),
        ):
            await _call_fetcher("AAPL", "NASDAQ", mock_cache)

        mock_cache.setex.assert_called()


class TestNoDividendNegativeCache:
    """plans/125 A2 — 소스가 정상 응답한 "배당 없음"은 캐시하고, 전부 실패는 캐시하지 않는다."""

    @staticmethod
    def _loop():
        loop_mock = MagicMock()

        async def fake_executor(_, fn, *args):
            return fn(*args) if callable(fn) else None

        loop_mock.run_in_executor = fake_executor
        return loop_mock

    @pytest.mark.asyncio
    async def test_answered_zero_is_cached(self, mock_cache, override_settings):
        with (
            patch(
                "app.services.dividend.fetcher.sync_yahoo_dividend_info",
                return_value={"dividend_yield": 0.0, "dps": 0.0, "ex_dividend_date": None},
            ),
            patch("app.services.dividend.fetcher.sync_fetch_dividend_months", return_value=[]),
            patch("asyncio.get_running_loop", return_value=self._loop()),
        ):
            result = await _call_fetcher("TSLA", "NASDAQ", mock_cache)

        assert result[0] == 0.0
        assert result[1] == 0.0
        info_writes = [c for c in mock_cache.setex.call_args_list if json.loads(c.args[2]) != []]
        assert len(info_writes) == 1
        assert json.loads(info_writes[0].args[2])["no_dividend"] is True

    @pytest.mark.asyncio
    async def test_all_failed_is_not_cached(self, mock_cache, override_settings):
        with (
            patch(
                "app.services.dividend.fetcher.sync_yahoo_dividend_info",
                return_value={"dividend_yield": 0.0, "dps": 0.0, "ex_dividend_date": None, "fetch_failed": True},
            ),
            patch("app.services.dividend.fetcher.sync_fetch_dividend_months", return_value=[]),
            patch("asyncio.get_running_loop", return_value=self._loop()),
        ):
            await _call_fetcher("TSLA", "NASDAQ", mock_cache)

        written = [json.loads(c.args[2]) for c in mock_cache.setex.call_args_list]
        assert not any(isinstance(w, dict) for w in written)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("kis_failed", "expected_ttl"), [(True, 600), (False, 86400)])
    async def test_korean_zero_with_failed_fallback_is_cached_briefly(
        self, mock_cache, override_settings, kis_failed, expected_ttl
    ):
        """plans/126 B5 — Yahoo가 0으로 답해도 후속 소스(KIS)가 장애였으면 "배당 없음"을 10분만 기억한다."""
        zero = {"dps": 0, "dividend_yield": 0, "dividend_months": [], "not_etf": True}
        kis = {"dps": 0, "dividend_yield": 0, "fetch_failed": kis_failed}
        creds = {"app_key": "k", "app_secret": "s", "access_token": "t", "is_mock": False}
        with (
            patch("app.services.dividend.fetcher._try_naver_etf", new=AsyncMock(return_value=zero)),
            patch(
                "app.services.dividend.fetcher.sync_yahoo_dividend_info",
                return_value={"dividend_yield": 0.0, "dps": 0.0, "ex_dividend_date": None},
            ),
            patch("app.services.dividend.fetcher._try_kis", new=AsyncMock(return_value=kis)),
            patch("app.services.dividend.fetcher.fetch_dart_dividend", new=AsyncMock(return_value=None)),
            patch("app.services.dividend.fetcher.sync_fetch_dividend_months", return_value=[]),
            patch("asyncio.get_running_loop", return_value=self._loop()),
        ):
            await _call_fetcher("123450", "KOSPI", mock_cache, kis_creds=creds)

        info_writes = [c for c in mock_cache.setex.call_args_list if isinstance(json.loads(c.args[2]), dict)]
        assert len(info_writes) == 1
        assert json.loads(info_writes[0].args[2])["no_dividend"] is True
        assert info_writes[0].args[1] == expected_ttl

    @pytest.mark.asyncio
    async def test_no_dividend_cache_hit_skips_network(self, mock_cache, override_settings):
        mock_cache.get = AsyncMock(
            side_effect=[
                None,  # months cache miss
                json.dumps({"dps": 0.0, "yield_decimal": 0.0, "no_dividend": True}).encode(),
            ]
        )
        with (
            patch("app.services.dividend.fetcher.sync_yahoo_dividend_info") as mock_yahoo,
            patch("app.services.dividend.fetcher.sync_fetch_dividend_months") as mock_months,
        ):
            result = await _call_fetcher("TSLA", "NASDAQ", mock_cache)

        mock_yahoo.assert_not_called()
        mock_months.assert_not_called()
        assert result[0] == 0.0
        assert result[1] == 0.0


class TestDomesticEtfDetection:
    """국내 ETF 판별은 종목코드가 아니라 Naver ETF 주소의 답으로 한다(plans/239)."""

    async def _run(self, cache, ticker, naver, yahoo, yahoo_months=()):
        with (
            patch("app.services.dividend.fetcher.sync_naver_etf_dividend_info", return_value=naver),
            patch("app.services.dividend.fetcher.sync_yahoo_dividend_info", return_value=yahoo) as yahoo_mock,
            patch("app.services.dividend.fetcher.fetch_dart_dividend", new=AsyncMock(return_value=None)),
            patch("app.services.dividend.fetcher.sync_fetch_dividend_months", return_value=list(yahoo_months)),
        ):
            return await _call_fetcher(ticker, "KOSPI", cache), yahoo_mock

    @pytest.mark.asyncio
    async def test_etf_outside_code_prefixes_gets_distribution(self, mock_cache, override_settings):
        naver = {"dps": 372.0, "dividend_yield": 0.03, "dividend_months": [1, 4, 12]}
        result, yahoo = await self._run(mock_cache, "489250", naver, {})
        # Yahoo 이력이 없으면 Naver 기준월의 다음 달을 지급월로 본다
        assert result[:3] == (0.03, 372.0, [1, 2, 5])
        yahoo.assert_not_called()
        # 배당월도 저장해야 다음 조회가 네트워크를 다시 타지 않는다
        assert [1, 2, 5] in [json.loads(c.args[2]) for c in mock_cache.setex.call_args_list]

    @pytest.mark.asyncio
    async def test_stock_sharing_etf_code_prefix_uses_yahoo(self, mock_cache, override_settings):
        """넷마블(251270)은 코드 앞자리가 ETF와 같지만 일반주다."""
        naver = {"dps": 0.0, "dividend_yield": 0.0, "dividend_months": [], "not_etf": True}
        result, _ = await self._run(mock_cache, "251270", naver, {"dps": 879.65, "dividend_yield": 0.0287})
        assert result[:2] == (0.0287, 879.65)

    @pytest.mark.asyncio
    async def test_yahoo_history_beats_this_year_months(self, mock_cache, override_settings):
        """연초의 Naver는 한 달만 준다 — 연 배당이 그 달에 몰려 보이지 않게 이력을 쓴다(plans/240)."""
        naver = {"dps": 253.0, "dividend_yield": 0.0106, "dividend_months": [1]}
        result, _ = await self._run(mock_cache, "360750", naver, {}, yahoo_months=(2, 5, 8, 11))
        assert result[2] == [2, 5, 8, 11]

    @pytest.mark.asyncio
    async def test_etf_answered_zero_is_final(self, mock_cache, override_settings):
        """Naver가 분배금 없는 ETF라고 답하면 다른 소스를 부르지 않고 하루 기억한다."""
        naver = {"dps": 0.0, "dividend_yield": 0.0, "dividend_months": []}
        result, yahoo = await self._run(mock_cache, "411060", naver, {"dps": 9.0, "dividend_yield": 0.5})
        assert result[:2] == (0.0, 0.0)
        yahoo.assert_not_called()
        info = [c for c in mock_cache.setex.call_args_list if isinstance(json.loads(c.args[2]), dict)]
        assert [c.args[1] for c in info] == [86400]

    @pytest.mark.asyncio
    async def test_naver_outage_zero_is_cached_briefly(self, mock_cache, override_settings):
        naver = {"dps": 0.0, "dividend_yield": 0.0, "dividend_months": [], "fetch_failed": True}
        await self._run(mock_cache, "489250", naver, {"dps": 0.0, "dividend_yield": 0.0})
        info = [c for c in mock_cache.setex.call_args_list if isinstance(json.loads(c.args[2]), dict)]
        assert [c.args[1] for c in info] == [600]


@pytest.mark.parametrize(
    ("ticker", "name", "is_etf"),
    [
        ("251270", "넷마블", False),
        ("489250", "KODEX 미국배당다우존스", True),
        ("069500", "", True),
        ("069500", "069500", True),
    ],
)
def test_looks_like_korean_etf_trusts_name(ticker, name, is_etf):
    from app.services.goal.goal_candidate_service import looks_like_korean_etf

    assert looks_like_korean_etf({"ticker": ticker, "name": name, "market": "KOSPI"}) is is_etf


@pytest.mark.asyncio
async def test_recommendation_yields_use_etf_source_then_yahoo(mock_cache, override_settings):
    """추천 후보 배당률 — ETF는 Naver, 일반주는 Yahoo, 조회 실패는 캐시하지 않는다(plans/239)."""
    from app.services.goal import _goal_recommendation_common as common

    naver = {
        "489250": {"dps": 372.0, "dividend_yield": 0.03},
        "005930": {"dps": 0.0, "dividend_yield": 0.0, "not_etf": True},
        "091160": {"dps": 0.0, "dividend_yield": 0.0, "fetch_failed": True},
    }
    save = AsyncMock()
    with (
        patch.object(common, "sync_naver_etf_dividend_info", side_effect=naver.__getitem__),
        patch.object(common, "sync_yahoo_dividend_info", return_value={"dps": 1312.0, "dividend_yield": 0.007}),
        patch.object(common, "get_cached_json", new=AsyncMock(return_value=None)),
        patch.object(common, "set_cached_json", new=save),
    ):
        result = await common._fetch_dividend_yields(mock_cache, [(t, "KOSPI") for t in naver])
    assert result == {("489250", "KOSPI"): pytest.approx(3.0), ("005930", "KOSPI"): pytest.approx(0.7)}
    assert save.await_count == 2


class TestDividendMonthsFailure:
    """배당월 조회 실패를 7일 동안 "배당월 없음"으로 굳히지 않는다(plans/243)."""

    async def _run(self, cache, ticker, market, naver, months):
        with (
            patch("app.services.dividend.fetcher.sync_naver_etf_dividend_info", return_value=naver),
            patch(
                "app.services.dividend.fetcher.sync_yahoo_dividend_info",
                return_value={"dps": 1.0, "dividend_yield": 0.02},
            ),
            patch("app.services.dividend.fetcher.fetch_dart_dividend", new=AsyncMock(return_value=None)),
            patch("app.services.dividend.fetcher.sync_fetch_dividend_months", return_value=months),
        ):
            return await _call_fetcher(ticker, market, cache)

    @staticmethod
    def _months_ttl(cache) -> tuple[int, list[int]]:
        from app.utils.cache_keys import dividend_months_key

        call = next(c for c in cache.setex.call_args_list if c.args[0] == dividend_months_key("AAPL", "NASDAQ"))
        return call.args[1], json.loads(call.args[2])

    @pytest.mark.asyncio
    async def test_failed_months_cached_briefly(self, mock_cache, override_settings):
        from app.utils.cache_keys import TTL_DIVIDEND_NO_DIVIDEND_UNCERTAIN

        result = await self._run(mock_cache, "AAPL", "NASDAQ", _EMPTY_NAVER, None)
        assert result[2] == []
        assert self._months_ttl(mock_cache) == (TTL_DIVIDEND_NO_DIVIDEND_UNCERTAIN, [])

    @pytest.mark.asyncio
    async def test_no_history_cached_for_a_week(self, mock_cache, override_settings):
        """정상 응답한 "이력 없음"은 지금처럼 오래 기억한다."""
        from app.utils.cache_keys import TTL_DIVIDEND_MONTHS

        await self._run(mock_cache, "AAPL", "NASDAQ", _EMPTY_NAVER, [])
        assert self._months_ttl(mock_cache) == (TTL_DIVIDEND_MONTHS, [])

    @pytest.mark.asyncio
    async def test_failed_yahoo_with_naver_months_is_kept(self, mock_cache, override_settings):
        """Yahoo가 실패해도 Naver 기준월로 채웠으면 그 값을 평소대로 저장한다."""
        from app.utils.cache_keys import TTL_DIVIDEND_MONTHS, dividend_months_key

        naver = {"dps": 372.0, "dividend_yield": 0.03, "dividend_months": [3, 6]}
        result = await self._run(mock_cache, "489250", "KOSPI", naver, None)
        assert result[2] == [4, 7]
        call = next(c for c in mock_cache.setex.call_args_list if c.args[0] == dividend_months_key("489250", "KOSPI"))
        assert (call.args[1], json.loads(call.args[2])) == (TTL_DIVIDEND_MONTHS, [4, 7])


class TestPaymentRulePassed:
    """배당월 조회에 종목 종류별 지급월 규칙을 넘긴다(plans/246)."""

    async def _rule(self, cache, ticker, market, naver):
        months = patch("app.services.dividend.fetcher.sync_fetch_dividend_months", return_value=[4])
        with (
            patch("app.services.dividend.fetcher.sync_naver_etf_dividend_info", return_value=naver),
            patch(
                "app.services.dividend.fetcher.sync_yahoo_dividend_info",
                return_value={"dps": 1.0, "dividend_yield": 0.02},
            ),
            patch("app.services.dividend.fetcher.fetch_dart_dividend", new=AsyncMock(return_value=None)),
            months as fetch_months,
        ):
            await _call_fetcher(ticker, market, cache)
        return fetch_months.call_args.args[1]

    @pytest.mark.asyncio
    async def test_domestic_stock_uses_stock_rule(self, mock_cache, override_settings):
        from app.services.dividend.sync_sources import PAYMENT_RULE_KR_STOCK

        naver = {**_EMPTY_NAVER, "not_etf": True, "fetch_failed": False}
        assert await self._rule(mock_cache, "000660", "KOSPI", naver) == PAYMENT_RULE_KR_STOCK

    @pytest.mark.asyncio
    async def test_domestic_etf_uses_etf_rule(self, mock_cache, override_settings):
        from app.services.dividend.sync_sources import PAYMENT_RULE_KR_ETF

        naver = {"dps": 100.0, "dividend_yield": 0.01, "dividend_months": [1, 4, 7, 10]}
        assert await self._rule(mock_cache, "360200", "KOSPI", naver) == PAYMENT_RULE_KR_ETF

    @pytest.mark.asyncio
    async def test_us_uses_us_rule(self, mock_cache, override_settings):
        from app.services.dividend.sync_sources import PAYMENT_RULE_US

        assert await self._rule(mock_cache, "VOO", "NYSE", _EMPTY_NAVER) == PAYMENT_RULE_US
