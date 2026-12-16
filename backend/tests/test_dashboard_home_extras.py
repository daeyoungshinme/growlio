"""대시보드가 홈용 주식 평가손익·목표 달성 예상월을 함께 싣는다(plans/151 B1)."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.exc import OperationalError

_AGG = "app.services.portfolio.asset_aggregator"

_OVERVIEW = {"total_stock_krw": 12_000_000.0, "unrealized_pnl_krw": 1_500_000.0, "stock_return_pct": 14.29}
_NO_FX = {"total_gain_krw": None, "gain_pct": None, "avg_rate": None}
_NO_DAILY = {"daily_change_krw": None, "daily_change_pct": None, "daily_change_base_date": None}


async def _extras(goal_settings=None, overview=None, month="2031-04", **patches):
    from app.services.portfolio.asset_aggregator import _home_extras

    with (
        patch(
            f"{_AGG}.build_portfolio_overview",
            new=patches.get("overview_mock") or AsyncMock(return_value=overview or _OVERVIEW),
        ) as ov,
        patch(f"{_AGG}.compute_goal_expected_month", new=AsyncMock(return_value=month)) as goal,
        patch(
            f"{_AGG}._get_daily_change",
            new=patches.get("daily_mock") or AsyncMock(return_value=dict(_NO_DAILY)),
        ),
        patch(f"{_AGG}.get_fx_gain", new=AsyncMock(return_value=patches.get("fx") or _NO_FX)),
    ):
        result, ok = await _home_extras(uuid.uuid4(), AsyncMock(), None, goal_settings, 50_000_000.0, 60_000_000.0)
    assert ok is patches.get("expect_ok", True)
    return result, ov, goal


@pytest.mark.asyncio
async def test_stock_pnl_uses_lite_overview_excluding_out_of_total(override_settings):
    result, ov, _ = await _extras()
    assert result["stock_pnl"] == {
        "total_stock_krw": 12_000_000.0,
        "unrealized_pnl_krw": 1_500_000.0,
        "return_pct": 14.29,
    }
    kwargs = ov.await_args.kwargs
    assert kwargs["lite"] is True
    assert kwargs["exclude_out_of_total"] is True  # 자산 탭과 같은 기준


@pytest.mark.asyncio
async def test_no_stock_means_no_stock_pnl(override_settings):
    result, _, _ = await _extras(overview={**_OVERVIEW, "total_stock_krw": 0.0})
    assert result["stock_pnl"] is None


@pytest.mark.asyncio
async def test_goal_month_only_with_goal_settings(override_settings):
    without, _, goal = await _extras(goal_settings=None)
    assert without["goal_expected_month"] is None
    goal.assert_not_awaited()

    with_goal, _, _ = await _extras(goal_settings=SimpleNamespace(goal_amount=1))
    assert with_goal["goal_expected_month"] == "2031-04"


@pytest.mark.asyncio
async def test_non_db_failure_is_isolated(override_settings):
    result, _, _ = await _extras(overview_mock=AsyncMock(side_effect=KeyError("total_stock_krw")), expect_ok=False)
    assert result == {"stock_pnl": None, "goal_expected_month": None, "fx_gain": None, **_NO_DAILY}


@pytest.mark.asyncio
async def test_daily_change_is_home_only_extra_on_total_assets(override_settings):
    """ "어제보다"는 홈만 쓴다 — 챌린지·인사이트·nestlio·잡이 같이 쓰는 공용 요약이 아니라 부가 필드(plans/198)."""
    daily = AsyncMock(
        return_value={"daily_change_krw": -500, "daily_change_pct": -0.5, "daily_change_base_date": "2026-12-04"}
    )
    result, _, _ = await _extras(daily_mock=daily)
    assert result["daily_change_krw"] == -500
    assert result["daily_change_base_date"] == "2026-12-04"
    assert daily.await_args.args[2] == 60_000_000.0  # 분모 계산용 전체 자산(부동산 포함)


@pytest.mark.asyncio
async def test_fx_gain_total_for_home(override_settings):
    result, _, _ = await _extras(fx={"total_gain_krw": -100, "gain_pct": -1.5, "avg_rate": 1350.0})
    assert result["fx_gain"] == {"total_gain_krw": -100, "gain_pct": -1.5}


@pytest.mark.asyncio
async def test_fx_gain_without_live_rate_is_cached_briefly(override_settings):
    result, _, _ = await _extras(fx={**_NO_FX, "avg_rate": 1350.0}, expect_ok=False)
    assert result["fx_gain"] is None
    assert result["stock_pnl"] is not None


@pytest.mark.asyncio
async def test_db_failure_propagates(override_settings):
    """rollback으로 삼키면 같은 세션을 이어 쓰는 호출부의 ORM 객체가 만료된다 — 다른 집계 쿼리처럼 올린다."""
    with pytest.raises(OperationalError):
        await _extras(overview_mock=AsyncMock(side_effect=OperationalError("select", {}, Exception("down"))))


# ── get_home_dashboard — 공용 요약 + 홈 전용 필드(따로 캐시, plans/152 B3) ──

_SUMMARY = {"total_assets_krw": 1.0, "investable_assets_krw": 50_000_000.0, "goal_amount": 100_000_000.0}


async def _home(cache, extras_result):
    from app.services.portfolio.asset_aggregator import get_home_dashboard

    user_id = uuid.UUID(int=1)
    with (
        patch(f"{_AGG}._home_summary", new=AsyncMock(return_value=(dict(_SUMMARY), False))),
        patch(f"{_AGG}.get_settings_row", new=AsyncMock(return_value=SimpleNamespace(goal_amount=1))),
        patch(f"{_AGG}._home_extras", new=AsyncMock(return_value=extras_result)) as extras,
    ):
        result = await get_home_dashboard(user_id, AsyncMock(), cache)
    return result, extras


@pytest.mark.asyncio
async def test_home_dashboard_merges_and_caches_extras(override_settings):
    from app.core.cache_store import CacheStore
    from app.utils.cache_keys import TTL_DASHBOARD_HOME_EXTRAS, dashboard_home_extras_key

    cache = CacheStore()
    ok = ({"stock_pnl": None, "goal_expected_month": "2031-04"}, True)
    with patch.object(cache, "setex", wraps=cache.setex) as setex:
        first, extras = await _home(cache, ok)
    assert first["goal_expected_month"] == "2031-04"
    assert first["total_assets_krw"] == 1.0
    assert extras.await_args.args[4:] == (50_000_000.0, 1.0)  # 투자 자산·전체 자산
    assert setex.call_args.args[:2] == (dashboard_home_extras_key(uuid.UUID(int=1)), TTL_DASHBOARD_HOME_EXTRAS)

    second, extras2 = await _home(cache, ok)
    assert second == first
    extras2.assert_not_awaited()  # 캐시 재사용


@pytest.mark.asyncio
async def test_home_dashboard_failed_extras_cached_briefly(override_settings):
    from app.core.cache_store import CacheStore
    from app.utils.cache_keys import TTL_DASHBOARD_HOME_EXTRAS_FAILED

    cache = CacheStore()
    failed = ({"stock_pnl": None, "goal_expected_month": None}, False)
    with patch.object(cache, "setex", wraps=cache.setex) as setex:
        result, _ = await _home(cache, failed)
    assert result["stock_pnl"] is None
    assert setex.call_args.args[1] == TTL_DASHBOARD_HOME_EXTRAS_FAILED


@pytest.mark.asyncio
async def test_home_dashboard_reports_dividend_pending(override_settings):
    from app.core.cache_store import CacheStore
    from app.services.portfolio.asset_aggregator import get_home_dashboard

    with (
        patch(f"{_AGG}._home_summary", new=AsyncMock(return_value=(dict(_SUMMARY), True))),
        patch(f"{_AGG}.get_settings_row", new=AsyncMock(return_value=None)),
        patch(f"{_AGG}._home_extras", new=AsyncMock(return_value=({}, True))),
    ):
        result = await get_home_dashboard(uuid.UUID(int=1), AsyncMock(), CacheStore())
    assert result["dividend_pending"] is True


# ── _home_summary — 콜드 배당은 기다리지 않는다(plans/213 A2) ──


async def _home_summary_with(cache, user_id):
    from app.services.portfolio import asset_aggregator as agg

    full = AsyncMock(return_value={"estimated_annual_dividends": 120_000.0})
    partial = AsyncMock(return_value={"estimated_annual_dividends": None})
    warm = AsyncMock()
    with (
        patch(f"{_AGG}.get_dashboard_summary", new=full),
        patch(f"{_AGG}._compute_dashboard_summary", new=partial),
        patch(f"{_AGG}._warm_dashboard_summary", new=warm),
    ):
        result = await agg._home_summary(user_id, AsyncMock(), cache)
        # 띄운 데우기 작업이 patch 안에서 끝나게 한다
        for task in list(agg._dividend_warmups.values()):
            await task
    return result, full, partial, warm


@pytest.mark.asyncio
async def test_home_summary_cold_dividends_returns_partial_and_warms_once(override_settings):
    from app.core.cache_store import CacheStore

    user_id = uuid.uuid4()
    (summary, pending), full, partial, warm = await _home_summary_with(CacheStore(), user_id)
    assert pending is True
    assert summary["estimated_annual_dividends"] is None
    full.assert_not_awaited()  # 요청은 배당 외부 체인을 기다리지 않는다
    assert partial.await_args.kwargs == {"pending_dividends": True}
    warm.assert_awaited_once()
    assert warm.await_args.args[0] == user_id


@pytest.mark.asyncio
@pytest.mark.parametrize("cached", ["summary", "by_ticker"])
async def test_home_summary_waits_when_dividends_cached(override_settings, cached):
    """동기화는 배당 요약만 지운다 — 종목별 캐시만 남아도 "계산 중"으로 돌아가지 않는다(plans/215 A1)."""
    from app.core.cache_store import CacheStore
    from app.utils.cache_keys import dividend_summary_key, dividend_ticker_summary_key, set_cached_json
    from app.utils.kst import today_kst

    user_id = uuid.uuid4()
    cache = CacheStore()
    key = (
        dividend_summary_key(user_id) if cached == "summary" else dividend_ticker_summary_key(user_id, today_kst().year)
    )
    await set_cached_json(cache, key, {"estimated_annual": 1.0}, 60)
    (summary, pending), full, partial, warm = await _home_summary_with(cache, user_id)
    assert pending is False
    assert summary["estimated_annual_dividends"] == 120_000.0
    partial.assert_not_awaited()
    warm.assert_not_awaited()


@pytest.mark.asyncio
async def test_home_summary_warmup_deduped_per_user(override_settings):
    import asyncio

    from app.services.portfolio import asset_aggregator as agg

    gate = asyncio.Event()

    async def _slow(*_a):
        await gate.wait()

    user_id = uuid.uuid4()
    with patch(f"{_AGG}._warm_dashboard_summary", new=AsyncMock(side_effect=_slow)) as warm:
        agg._start_summary_warmup(user_id, None)
        agg._start_summary_warmup(user_id, None)
        await asyncio.sleep(0)
        assert warm.await_count == 1
        gate.set()
        await agg._dividend_warmups[user_id]
    await asyncio.sleep(0)
    assert user_id not in agg._dividend_warmups


@pytest.mark.asyncio
async def test_compute_summary_pending_skips_dividends_and_cache(override_settings):
    from datetime import date

    from app.core.cache_store import CacheStore
    from app.services.portfolio.asset_aggregator import _compute_dashboard_summary
    from app.utils.cache_keys import dashboard_summary_key, get_cached_json

    user_id = uuid.uuid4()
    cache = CacheStore()
    with (
        patch(f"{_AGG}._get_scalar_init_data", new=AsyncMock(return_value=(date(2025, 1, 1), 0.0, 0.0, 0.0))),
        patch(f"{_AGG}.get_settings_row", new=AsyncMock(return_value=None)),
        patch(f"{_AGG}.get_dividend_summary", new=AsyncMock()) as dividends,
        patch(f"{_AGG}.build_asset_totals", new=AsyncMock(return_value=(1_000.0, 800.0, 900.0, {"STOCK": 900.0}))),
        patch(f"{_AGG}._calc_xirr", new=AsyncMock(return_value=(None, False))),
    ):
        result = await _compute_dashboard_summary(user_id, AsyncMock(), cache, pending_dividends=True)
    dividends.assert_not_awaited()
    assert result["estimated_annual_dividends"] is None
    assert result["dividend_goal_achievement_pct"] is None
    assert await get_cached_json(cache, dashboard_summary_key(user_id)) is None  # 공용 키에 부분 결과를 넣지 않는다
