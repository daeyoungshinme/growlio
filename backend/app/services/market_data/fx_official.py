"""연준 공표 원/달러 환율(FRED `DEXKOUS`, 뉴욕 정오) — 과거 시세를 원화로 바꿀 때 쓰는 일별 시계열(plans/216).

함정: Yahoo `USDKRW=X` 일봉은 과거 수익률 계산에 쓰기엔 거칠다.
- 2004~2014년에 하루만 2~5% 튀었다 되돌아오는 값이 수십 건 있다 — SPY 원화 변동성이 2012~14년 12.7% → 19.3%로 부푼다.
- 2010년대 중반부터 날짜가 대체로 하루 늦게 찍혀, 같은 날 주가와 환율이 서로 상쇄하는 몫이 사라진다.
공표가 1주쯤 늦으므로 그 뒤 며칠만 Yahoo 값으로 잇는다. FRED를 못 받으면 Yahoo만 쓴다(정확도만 떨어진다).
"""

from __future__ import annotations

import asyncio
import time
from bisect import bisect_right
from datetime import date
from typing import TYPE_CHECKING

import structlog

from app.core.config import settings
from app.services.market_signal import economic_indicator_service
from app.utils.circuit_breaker import fred_circuit

if TYPE_CHECKING:
    import pandas as pd

logger = structlog.get_logger()

USDKRW_SYMBOL = "USDKRW=X"
"""Yahoo 원/달러 심볼 — 공표 환율이 비는 최근 며칠과 폴백에만 쓴다."""

_SERIES = "DEXKOUS"
_START = date(1990, 1, 1)
_REFRESH_SECONDS = 86400
_RETRY_SECONDS = 600
_MAX_ROWS = 100_000

# 프로세스 공용 — 동기 계산(스레드)이 읽으므로 캐시 대신 모듈 상태로 둔다. 통째로 교체만 한다
_rates: dict[str, float] = {}
_next_refresh = 0.0
_refresh_lock = asyncio.Lock()


async def ensure_official_fx() -> None:
    """공표 환율을 하루 한 번 받아 둔다. 실패하면 기존 값을 두고 10분 뒤 다시 시도한다 — 예외를 올리지 않는다."""
    global _rates, _next_refresh
    if not settings.fred_api_key or time.monotonic() < _next_refresh:
        return
    async with _refresh_lock:
        if time.monotonic() < _next_refresh:
            return
        try:
            obs = await fred_circuit.call(
                economic_indicator_service.fred_get_observations, _SERIES, limit=_MAX_ROWS, observation_start=_START
            )
            rates = {p["date"]: float(p["value"]) for p in economic_indicator_service.parse_fred_obs(obs)}
        except Exception as e:
            logger.warning("official_fx_fetch_failed", error=type(e).__name__)
            rates = {}
        if rates:
            _rates = rates
        _next_refresh = time.monotonic() + (_REFRESH_SECONDS if rates else _RETRY_SECONDS)
        logger.info("official_fx_refreshed", rows=len(rates), last=max(rates, default=None))


def merge_official_rows(yahoo: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """[(날짜, 환율)] — 공표 환율에, 마지막 공표일 뒤는 Yahoo를 잇는다. 공표 환율이 없으면 Yahoo 그대로."""
    official = _rates
    if not official:
        return sorted(yahoo)
    last = max(official)
    return sorted(official.items()) + sorted((d, r) for d, r in yahoo if d > last)


def rates_on(fx_rows: list[tuple[str, float]], dates: list[str]) -> list[float]:
    """각 날짜의 환율(없으면 직전 값, 첫 기록보다 앞이면 첫 값). `fx_rows`는 날짜순이고 비어 있지 않아야 한다."""
    fx_dates = [d for d, _ in fx_rows]
    return [fx_rows[max(bisect_right(fx_dates, d) - 1, 0)][1] for d in dates]


def merge_official_series(yahoo: pd.Series | None) -> pd.Series | None:
    """`merge_official_rows`의 pandas판 — 인덱스는 시간대 없는 자정 날짜여야 한다."""
    import pandas as pd

    if not _rates:
        return yahoo
    rows = [] if yahoo is None else [(d.strftime("%Y-%m-%d"), float(r)) for d, r in yahoo.dropna().items()]
    merged = merge_official_rows(rows)
    return pd.Series([r for _, r in merged], index=pd.to_datetime([d for d, _ in merged]))
