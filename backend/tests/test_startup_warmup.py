"""기동 예열 잡 — 항목별 실패 격리."""

from unittest.mock import AsyncMock, patch

import pytest

from app.jobs import startup_warmup


@pytest.mark.asyncio
async def test_warmup_isolates_failures():
    fx = AsyncMock(return_value=1400.0)
    signal = AsyncMock(side_effect=RuntimeError("fred down"))
    tech = AsyncMock(return_value={})
    closes = AsyncMock(return_value=[1400.0])
    with (
        patch("app.services.fx_plan_service.fetch_usd_krw_closes", closes),
        patch("app.utils.currency.fetch_usd_krw", fx),
        patch("app.services.market_signal.market_signal_service.get_market_signal", signal),
        patch("app.services.market_signal.technical_signal_service.get_technical_signals", tech),
        patch("app.services.tactical.tactical_tilt.get_tilt_inputs", AsyncMock(return_value={})),
        patch.object(startup_warmup, "_warm_jwks", AsyncMock()),
        patch.object(startup_warmup, "DEFERRED_WARMUP_DELAY_SEC", 0),
        patch.object(startup_warmup, "logger") as log,
    ):
        await startup_warmup.run_startup_warmup()

    fx.assert_awaited_once()
    assert fx.await_args.kwargs == {"force_refresh": True}
    tech.assert_awaited_once()
    closes.assert_awaited_once()
    log.warning.assert_called_once()
    assert "market_signal" in log.warning.call_args.kwargs["failed"]


@pytest.mark.asyncio
async def test_home_unrelated_warmups_wait_for_delay():
    """환전 탭 일봉·전술 틸트는 홈 예열 뒤 지연해서 — 첫 홈 요청과 CPU·다운로드 락을 다투지 않게(plans/213 A4)."""
    order: list[str] = []

    def _rec(name):
        async def _fn(*_a, **_kw):
            order.append(name)

        return _fn

    async def _sleep(sec):
        order.append(f"sleep:{sec}")

    with (
        patch("app.services.fx_plan_service.fetch_usd_krw_closes", _rec("closes")),
        patch("app.utils.currency.fetch_usd_krw", _rec("fx")),
        patch("app.services.market_signal.market_signal_service.get_market_signal", _rec("signal")),
        patch("app.services.market_signal.technical_signal_service.get_technical_signals", _rec("tech")),
        patch("app.services.tactical.tactical_tilt.get_tilt_inputs", _rec("tilt")),
        patch.object(startup_warmup, "_warm_jwks", _rec("jwks")),
        patch.object(startup_warmup.asyncio, "sleep", _sleep),
    ):
        await startup_warmup.run_startup_warmup()

    sleep_at = order.index(f"sleep:{startup_warmup.DEFERRED_WARMUP_DELAY_SEC}")
    assert set(order[:sleep_at]) == {"fx", "jwks", "signal", "tech"}
    assert set(order[sleep_at + 1 :]) == {"closes", "tilt"}


@pytest.mark.asyncio
async def test_warm_jwks_skips_without_project_url(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "supabase_project_url", "")
    with patch("app.services.auth_service._get_jwks_client") as get_client:
        await startup_warmup._warm_jwks()
    get_client.assert_not_called()
