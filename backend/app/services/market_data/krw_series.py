"""원화 기준 가격·수익률 시계열 — 위험 지표·백테스트·효율 분석·목표 추천이 함께 쓴다(plans/215).

함정:
- 종가는 **날짜로** 맞춘다 — 한국·미국 휴장일이 달라 순번으로 짝지으면 다른 날 수익률이 섞여 상관이 사라진다
  (같은 S&P500인 SPY–TIGER 미국S&P500이 순번 0.25, 날짜·원화·주간 0.83).
- 미국 상장 종목은 환율을 곱해 원화로 본다(원화 투자자가 실제로 겪는 변동). 환율은 `fx_official`(연준 공표) + 최근 며칠
  Yahoo이고, 비동기 호출부가 `ensure_official_fx()`를 먼저 부른다. 환율이 없으면 결과에서 뺀다.
- 시장 간 비교는 **주간** 수익률 — 장 시간차 때문에 같은 날 일간 상관은 과소 추정된다.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from datetime import timedelta
from typing import TYPE_CHECKING

import structlog

from app.services.market_data.fx_official import ensure_official_fx, merge_official_series
from app.services.market_data.market_data_fetcher import fetch_yf_close_series
from app.services.market_data.yahoo_price import run_yf_bounded
from app.utils.cache_keys import (
    TTL_WEEKLY_RETURNS,
    CacheStoreType,
    get_cached_json,
    set_cached_json,
    weekly_krw_returns_key,
)
from app.utils.kst import today_kst

if TYPE_CHECKING:
    import pandas as pd

logger = structlog.get_logger()

USDKRW_SYMBOL = "USDKRW=X"
LOOKBACK_ROWS = 252  # 최근 1년 거래일
_FFILL_LIMIT = 3  # 휴장일 메우기 상한(연휴 포함)
_FETCH_DAYS = 400  # 252거래일 + 연휴·주간 리샘플 여유

type WeeklyReturns = dict[str, float]
"""주 마감일(금요일, "YYYY-MM-DD") → 그 주 원화 수익률(소수). 날짜를 키로 들고 다녀야 종목끼리 맞출 수 있다."""


def is_usd_symbol(symbol: str) -> bool:
    """Yahoo 심볼이 달러로 거래되는지 — `.KS`·`.T` 같은 거래소 접미사와 환율(`=X`)이 아니면 미국 상장이다."""
    return "." not in symbol and "=" not in symbol


def normalize_index(series: pd.Series) -> pd.Series:
    """Yahoo(시간대 포함)·pykrx(날짜) 인덱스를 시간대 없는 자정 날짜로 맞춘다."""
    import pandas as pd

    idx = pd.DatetimeIndex(pd.to_datetime(series.index))
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    out = series.copy()
    out.index = idx.normalize()
    return out[~out.index.duplicated(keep="last")]


def to_krw(series: pd.Series, fx: pd.Series | None) -> pd.Series | None:
    """달러 종가 × 같은 날(없으면 직전) 환율. 환율이 없으면 None — 원화 기준을 지킬 수 없다."""
    if fx is None or fx.empty:
        return None
    rate = fx.reindex(fx.index.union(series.index)).ffill().reindex(series.index)
    return (series * rate).dropna()


def build_krw_close_frame(
    closes: dict[str, pd.Series], usd_symbols: set[str], symbols: list[str]
) -> tuple[pd.DataFrame, list[str]]:
    """종목별 종가 → 원화 종가 DataFrame(날짜 정렬·휴장일 메움·최근 1년).

    Returns: (frame, 환율이 없어 원화로 못 바꾼 달러 종목)
    """
    import pandas as pd

    fx_raw = closes.get(USDKRW_SYMBOL)
    fx = merge_official_series(normalize_index(fx_raw) if fx_raw is not None else None)
    columns: dict[str, pd.Series] = {}
    no_fx: list[str] = []
    for sym in symbols:
        raw = closes.get(sym)
        if raw is None or raw.empty:
            continue
        s = normalize_index(raw)
        if sym in usd_symbols:
            converted = to_krw(s, fx)
            if converted is None:
                no_fx.append(sym)
                continue
            s = converted
        columns[sym] = s
    if not columns:
        return pd.DataFrame(), no_fx
    frame = pd.concat(columns, axis=1).sort_index()
    frame = frame.ffill(limit=_FFILL_LIMIT)
    return frame.tail(LOOKBACK_ROWS + 1), no_fx


def _weekly_change(level: pd.Series) -> pd.Series:
    # resample은 pandas 내부 numpy 경고를 내서(테스트 경고 게이트) 주 단위 groupby로 같은 값을 만든다
    return level.groupby(level.index.to_period("W-FRI")).last().pct_change(fill_method=None).dropna()


def weekly_returns(daily: pd.Series) -> list[float]:
    """일간 수익률 → 주간 수익률(금요일 마감)."""
    return [float(x) for x in _weekly_change((1 + daily).cumprod()) if math.isfinite(x)]


def fetch_weekly_krw_returns(symbols: list[str]) -> dict[str, WeeklyReturns]:
    """최근 1년 원화 주간 수익률(동기 — executor에서 실행). 시세나 환율을 못 받은 종목은 결과에서 빠진다."""
    if not symbols:
        return {}
    usd = {s for s in symbols if is_usd_symbol(s)}
    end = today_kst()
    wanted = sorted({*symbols, USDKRW_SYMBOL}) if usd else sorted(set(symbols))
    closes = fetch_yf_close_series(wanted, end - timedelta(days=_FETCH_DAYS), end)
    frame, no_fx = build_krw_close_frame(closes, usd, list(dict.fromkeys(symbols)))
    if no_fx:
        logger.warning("weekly_returns_fx_missing", symbols=no_fx[:5])
    result: dict[str, WeeklyReturns] = {}
    for sym in frame.columns:
        weekly = _weekly_change(frame[sym].ffill())
        result[str(sym)] = {
            period.end_time.strftime("%Y-%m-%d"): float(value)
            for period, value in weekly.items()
            if math.isfinite(value)
        }
    return result


async def get_weekly_krw_returns(
    cache: CacheStoreType,
    symbols: list[str],
    fetch: Callable[[list[str]], dict[str, WeeklyReturns]] = fetch_weekly_krw_returns,
) -> dict[str, WeeklyReturns]:
    """심볼별 1일 전역 캐시를 거친 `fetch_weekly_krw_returns` — 못 받은 심볼은 캐시하지 않아 다음에 다시 받는다."""
    unique = list(dict.fromkeys(symbols))
    cached = await asyncio.gather(*(get_cached_json(cache, weekly_krw_returns_key(s)) for s in unique))
    result: dict[str, WeeklyReturns] = {s: v for s, v in zip(unique, cached, strict=True) if isinstance(v, dict)}
    missing = [s for s in unique if s not in result]
    logger.info("weekly_returns_cache", hit=len(result), miss=len(missing))
    if missing:
        await ensure_official_fx()
        fetched = await run_yf_bounded(fetch, missing)
        result.update(fetched)
        for sym in missing:
            if fetched.get(sym):
                await set_cached_json(cache, weekly_krw_returns_key(sym), fetched[sym], TTL_WEEKLY_RETURNS)
    return result
