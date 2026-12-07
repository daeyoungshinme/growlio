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

from app.constants import DOMESTIC_MARKETS
from app.core.database import release_read_connection
from app.models.asset import AssetAccount, Position
from app.services.market_data.price_service import _domestic_price_sem
from app.services.market_data.price_sync_sources import sync_naver_daily_change
from app.services.market_data.yahoo_price import fetch_yahoo_daily_changes
from app.utils.cache_keys import TTL_PRICE_CURRENT, CacheStoreType, daily_change_key
from app.utils.circuit_breaker import CircuitOpenError, naver_circuit

logger = structlog.get_logger()

# 한 요청이 외부 조회를 너무 많이 일으키지 않게 — 보유 종목이 이보다 많으면 앞에서부터만
MAX_DAILY_CHANGE_ITEMS = 200


async def _naver_change(ticker: str, loop: asyncio.AbstractEventLoop) -> float | None:
    async with _domestic_price_sem:
        try:
            result: float | None = await naver_circuit.call(
                loop.run_in_executor, None, partial(sync_naver_daily_change, ticker)
            )
            return result
        except CircuitOpenError:
            return None
        except Exception as e:
            logger.warning("naver_daily_change_failed", ticker=ticker, error=str(e))
            return None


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
    fetched: dict[str, float] = {}

    domestic = [(t, m) for t, m in remaining if m in DOMESTIC_MARKETS]
    if domestic:
        loop = asyncio.get_running_loop()
        results = await asyncio.gather(*(_naver_change(t, loop) for t, _ in domestic))
        for (ticker, _), pct in zip(domestic, results, strict=False):
            if pct is not None:
                fetched[ticker] = pct

    yahoo_targets = [(t, m) for t, m in remaining if t not in fetched]
    fetched.update(await fetch_yahoo_daily_changes(yahoo_targets))

    if cache and fetched:
        await asyncio.gather(
            *(
                cache.set(daily_change_key(t, m), str(fetched[t]), ex=TTL_PRICE_CURRENT)
                for t, m in remaining
                if t in fetched
            )
        )
    changes.update(fetched)
    return changes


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
    items = [(r.ticker, r.market) for r in rows if r.ticker]
    # 외부 조회 동안 커넥션을 쥐고 있지 않는다(풀 고갈 방지)
    await release_read_connection(db)
    changes = await fetch_daily_changes(items, cache)
    return [{"ticker": t, "market": m, "change_pct": changes[t]} for t, m in items if t in changes]
