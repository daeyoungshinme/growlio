"""기동 직후 1회 — 콜드 스타트 첫 요청들이 외부 API를 직접 기다리지 않도록 공용 캐시를 미리 채운다.

Render 무료 플랜은 15분 무요청 시 잠들어 인메모리 캐시가 비워진다. 깨어난 직후 홈 화면 요청이 한꺼번에
들어오면 환율·환율 1년 일봉·시장 신호(FRED 8종)·기술적 신호(yfinance)·Supabase JWKS를 각 요청이 동기 대기했다.
특히 환율 캐시가 비어 있으면 설정 fallback(1300원)으로 계산된 배당 요약·대시보드가 캐시에 남았다.
항목별로 실패를 격리한다 — 예열 실패는 기존처럼 요청 시점 조회로 폴백할 뿐이다.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import structlog

from app.core.cache_store import get_cache_store

logger = structlog.get_logger()


async def _warm_jwks() -> None:
    from app.core.config import settings
    from app.services.auth_service import _get_jwks_client

    if not settings.supabase_project_url:
        return
    # PyJWKClient는 동기 urllib으로 받는다 — 첫 인증 요청이 이벤트 루프를 막지 않도록 스레드에서 미리 받아 캐시
    await asyncio.to_thread(_get_jwks_client().get_signing_keys)


# 홈 첫 화면이 쓰지 않는 예열(환전 탭·전술 탭)은 이만큼 늦춘다 — 깨어난 직후 0.1 CPU와 yfinance 다운로드 락
# (`_yf_download_lock`)을 첫 홈 요청과 다투지 않게(plans/213 A4)
DEFERRED_WARMUP_DELAY_SEC = 20


async def _run_group(tasks: dict[str, Callable[[], Awaitable[Any]]]) -> dict[str, str]:
    results = await asyncio.gather(*(fn() for fn in tasks.values()), return_exceptions=True)
    return {name: str(r) for name, r in zip(tasks, results, strict=True) if isinstance(r, BaseException)}


async def run_startup_warmup() -> None:
    from app.services.fx_plan_service import fetch_usd_krw_closes
    from app.services.market_signal.market_signal_service import get_market_signal
    from app.services.market_signal.technical_signal_service import get_technical_signals
    from app.services.tactical.tactical_tilt import get_tilt_inputs
    from app.utils.currency import fetch_usd_krw

    cache = await get_cache_store()
    # 홈이 바로 쓰는 것 — 환율(총자산 환산)·JWKS(인증)·시장 신호·기술적 신호(지금 할 일의 낙폭 추매)
    immediate: dict[str, Callable[[], Awaitable[Any]]] = {
        "usd_krw": lambda: fetch_usd_krw(cache, force_refresh=True),
        "jwks": _warm_jwks,
        "market_signal": lambda: get_market_signal(cache),
        "technical_signals": lambda: get_technical_signals(cache),
    }
    deferred: dict[str, Callable[[], Awaitable[Any]]] = {
        # 환전 계획·추가 환전의 1년 위치 계산용 일봉 — 슬립 후 첫 진입이 Yahoo 1년 다운로드를 기다리지 않게(plans/124 C)
        "usd_krw_history": lambda: fetch_usd_krw_closes(cache),
        # 전술 탭 틸트 입력(FRED 실질금리 + QQQ/SPY 종가) — 깨어난 뒤 첫 전술 조회가 기다리지 않게(plans/125 B2)
        "tilt_inputs": lambda: get_tilt_inputs(cache),
    }
    failed = await _run_group(immediate)
    await asyncio.sleep(DEFERRED_WARMUP_DELAY_SEC)
    failed |= await _run_group(deferred)
    if failed:
        logger.warning("startup_warmup_partial", failed=failed)
    else:
        logger.info("startup_warmup_done")
