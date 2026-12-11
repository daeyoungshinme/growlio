"""종목 전일 대비 등락률 — 종목 현황 화면 전용(plans/200).

현재가 경로(`price_service.fetch_prices_batch`)는 가격만 캐시하므로 등락률은 여기서 따로 받는다.
국내는 Naver 모바일 API의 등락률, 실패분과 해외는 Yahoo 5일 일봉의 마지막 두 종가. KIS 폴백은 두지 않는다
(표시 전용 — 못 받으면 화면에서 빈칸). 해외는 현지 통화 기준이라 환율 변동이 섞이지 않는다.
"""

from __future__ import annotations

import asyncio
import uuid
from functools import partial

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import DOMESTIC_MARKETS, is_non_tradable
from app.core.database import release_read_connection
from app.models.asset import AssetAccount, Position
from app.services.market_data.price_service import (
    _current_price_sources_ok,
    _domestic_price_sem,
    resolve_misses,
)
from app.services.market_data.price_sync_sources import sync_naver_quote
from app.services.market_data.yahoo_price import fetch_yahoo_daily_changes
from app.utils.cache_keys import (
    TTL_PRICE_CURRENT,
    TTL_PRICE_MISS,
    CacheStoreType,
    current_price_key,
    daily_change_key,
    daily_change_miss_key,
    price_miss_key,
)
from app.utils.circuit_breaker import CircuitOpenError, naver_circuit

logger = structlog.get_logger()

# 한 요청이 외부 조회를 너무 많이 일으키지 않게 — 보유 종목이 이보다 많으면 앞에서부터만
MAX_DAILY_CHANGE_ITEMS = 200


async def _naver_quote(ticker: str, loop: asyncio.AbstractEventLoop) -> tuple[float | None, float | None]:
    """(현재가, 등락률%) — 같은 Naver 응답의 현재가는 현재가 캐시에도 넣는다(plans/213 후속)."""
    async with _domestic_price_sem:
        try:
            result: tuple[float | None, float | None] = await naver_circuit.call(
                loop.run_in_executor, None, partial(sync_naver_quote, ticker)
            )
            return result
        except CircuitOpenError:
            return None, None
        except Exception as e:
            logger.warning("naver_daily_change_failed", ticker=ticker, error=str(e))
            return None, None


async def fetch_daily_changes(items: list[tuple[str, str]], cache: CacheStoreType = None) -> dict[str, float]:
    """{ticker: 등락률%} — 캐시(15분, 현재가와 같은 수명) 우선. 못 받은 종목은 빠진다(0%와 구분)."""
    items = list(dict.fromkeys((t, m.upper()) for t, m in items))
    if not items:
        return {}
    changes: dict[str, float] = {}
    if cache:
        cached = await cache.mget([daily_change_key(t, m) for t, m in items])
        for (ticker, _), raw in zip(items, cached, strict=False):
            if raw is None or raw == "":
                continue
            try:
                changes[ticker] = float(raw)
            except (TypeError, ValueError):
                logger.warning("daily_change_cache_malformed", ticker=ticker)
    remaining = [(t, m) for t, m in items if t not in changes]
    # 못 받는 종목(상장폐지·펀드 코드 등)을 요청마다 다시 부르면, 다른 종목이 캐시된 뒤엔 그 종목만 Yahoo로 가서
    # 빈 결과 = 공용 Yahoo 서킷 실패가 쌓인다(5회면 전 사용자 현재가가 2분 막힘). 현재가 경로의 미스 표식도 함께 본다
    remaining = await _drop_known_misses(cache, remaining)
    fetched: dict[str, float] = {}

    domestic = [(t, m) for t, m in remaining if m in DOMESTIC_MARKETS]
    prices: dict[tuple[str, str], float] = {}
    if domestic:
        loop = asyncio.get_running_loop()
        results = await asyncio.gather(*(_naver_quote(t, loop) for t, _ in domestic))
        for (ticker, market), (price, pct) in zip(domestic, results, strict=False):
            if pct is not None:
                fetched[ticker] = pct
            if price:
                prices[(ticker, market)] = price

    yahoo_targets = [(t, m) for t, m in remaining if t not in fetched]
    if yahoo_targets:
        fetched.update(await fetch_yahoo_daily_changes(yahoo_targets))

    if cache and fetched:
        await asyncio.gather(
            *(
                cache.set(daily_change_key(t, m), str(fetched[t]), ex=TTL_PRICE_CURRENT)
                for t, m in remaining
                if t in fetched
            )
        )
    if cache and prices:
        # 같은 응답의 현재가 — 뒤이은 현재가 조회(fetch_prices_batch)가 Naver를 다시 부르지 않게 같은 수명으로
        await asyncio.gather(
            *(cache.set(current_price_key(t, m), str(p), ex=TTL_PRICE_CURRENT) for (t, m), p in prices.items())
        )
    misses = await resolve_misses(cache, "daychg", remaining, lambda tm: tm[0] in fetched, _current_price_sources_ok)
    if cache and misses:
        await asyncio.gather(*(cache.set(daily_change_miss_key(t, m), "1", ex=TTL_PRICE_MISS) for t, m in misses))
    changes.update(fetched)
    return changes


async def _drop_known_misses(cache: CacheStoreType, items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    if not cache or not items:
        return items
    flags = await cache.mget([k for t, m in items for k in (daily_change_miss_key(t, m), price_miss_key(t, m))])
    return [tm for i, tm in enumerate(items) if not (flags[2 * i] or flags[2 * i + 1])]


async def get_holdings_daily_changes(
    user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType = None
) -> list[dict[str, object]]:
    """사용자의 활성 계좌 현재 보유 종목(합산 제외 계좌 포함 — 계좌별 보기에서도 쓴다)의 등락률 목록."""
    rows = (
        await db.execute(
            select(Position.ticker, Position.market)
            .join(AssetAccount, AssetAccount.id == Position.account_id)
            .where(
                AssetAccount.user_id == user_id,
                AssetAccount.is_active == True,
                Position.snapshot_id.is_(None),
                Position.qty > 0,
            )
            .distinct()
            .order_by(Position.ticker, Position.market)
            .limit(MAX_DAILY_CHANGE_ITEMS)
        )
    ).all()
    # 예수금·현금성·부동산 같은 합성 항목은 시세가 없다 — 외부 조회 대상에서 처음부터 뺀다
    items = [(r.ticker, r.market) for r in rows if r.ticker and not is_non_tradable(r.ticker, r.market)]
    # 외부 조회 동안 커넥션을 쥐고 있지 않는다(풀 고갈 방지)
    await release_read_connection(db)
    changes = await fetch_daily_changes(items, cache)
    return [{"ticker": t, "market": m, "change_pct": changes[t]} for t, m in items if t in changes]
