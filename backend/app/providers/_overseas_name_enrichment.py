"""해외 포지션 메타데이터(영문명·상장 시장) 보강 헬퍼.

두 가지 불일치를 동기화 시점에 바로잡는다:

1. **종목명 한/영 혼재** — KIS/키움/토스가 반환하는 해외 종목명은 한글(예: "QQQ 인베스코
   ETF")인 반면 수동입력은 Yahoo Finance 검색을 거쳐 대부분 영문으로 저장된다.
2. **상장 시장 미확정** — 키움 `ust21070`은 거래소를 신뢰성 있게 주지 않아(`stex_nm`이
   항상 "미국") `"US"` 센티널로 들어온다. 그대로 두면 같은 종목이 계좌마다 다른 market으로
   저장돼 `position_aggregator`의 `"{ticker}-{market}"` 매칭 키가 어긋난다.

티커 기준으로 Yahoo Finance에서 영문 캐노니컬 이름과 시장을 조회해 보강하고 티커당 7일
캐싱한다(회사명·상장 거래소는 사실상 불변). 조회 실패 시 이름은 브로커 원본을, 시장은
NASDAQ을 폴백으로 쓴다 — `"US"` 센티널이 그대로 Position까지 흘러가면 `is_overseas_market()`
이 국내로 오판(주문 실행 경로 오동작)하므로 항상 유효 미국 시장으로 확정한다.

조회가 실패하면 NASDAQ보다 먼저 **같은 사용자의 현재 보유에 저장된 그 종목의 미국 시장**을 쓴다(plans/257).
메모리 캐시는 서버를 다시 켜면 사라져, 조회 실패 하루마다 NYSE 종목이 NASDAQ으로 저장됐다(2026-12-21 SPYG).
그 하루가 매도 추정(234)·반복 억제(251)·리밸런싱 분석(256)을 흔들었다.

NASDAQ 폴백은 키움 해외 주문의 거래소 코드(`stex_tp`)로 그대로 쓰이므로 NYSE/AMEX 종목이면 오라우팅될
수 있다(권위 있는 거래소 소스가 없어 완전 수정은 불가). 그래서 폴백 시 경고 로그를 남기고, 시장을 못 찾은
부분 결과는 짧게(`TTL_OVERSEAS_STOCK_META_PARTIAL`)만 캐싱해 다음 동기화에서 재조회하게 한다.

브로커가 이미 확정한 시장(KIS는 거래소별 조회라 NYSE/NASDAQ/AMEX가 정확)은 건드리지 않는다.
"""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from typing import TYPE_CHECKING

import structlog
from sqlalchemy import select

from app.services.market_data.stock_search_service import resolve_ticker_meta
from app.utils.cache_keys import (
    TTL_OVERSEAS_STOCK_META,
    TTL_OVERSEAS_STOCK_META_PARTIAL,
    get_cached_json,
    overseas_stock_meta_key,
    set_cached_json,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.cache_store import CacheStore

logger = structlog.get_logger()

# 브로커가 해외 상장 시장을 확정하지 못했음을 나타내는 센티널 (키움 balance.py / 토스 balance.py).
UNRESOLVED_MARKET = "US"
_FALLBACK_MARKET = "NASDAQ"
_VALID_US_MARKETS = {"NYSE", "NASDAQ", "AMEX"}


def _needs_market_resolution(market: str | None) -> bool:
    return (market or "").strip().upper() in {"", UNRESOLVED_MARKET}


async def known_overseas_markets(db: AsyncSession, user_id: uuid.UUID | str, tickers: set[str]) -> dict[str, str]:
    """같은 사용자의 현재 보유(`snapshot_id IS NULL`)에 저장된 종목별 미국 시장 — 가장 많이 나온 이름.

    조회 실패 폴백 전용이라 실패해도 빈 dict(동기화를 막지 않는다).
    """
    if not tickers:
        return {}
    from app.models.asset import AssetAccount, Position

    try:
        rows = (
            await db.execute(
                select(Position.ticker, Position.market)
                .join(AssetAccount, AssetAccount.id == Position.account_id)
                .where(
                    AssetAccount.user_id == uuid.UUID(str(user_id)),
                    Position.snapshot_id.is_(None),
                    Position.ticker.in_(tickers),
                    Position.market.in_(_VALID_US_MARKETS),
                )
            )
        ).all()
        counts: dict[str, Counter[str]] = {}
        for ticker, market in rows:
            counts.setdefault(str(ticker), Counter())[str(market)] += 1
    except Exception as e:
        logger.warning("overseas_known_market_lookup_failed", error=str(e))
        return {}
    return {ticker: c.most_common(1)[0][0] for ticker, c in counts.items()}


async def enrich_overseas_positions(
    positions: list[dict],
    cache: CacheStore,
    *,
    db: AsyncSession | None = None,
    user_id: uuid.UUID | str | None = None,
) -> list[dict]:
    """해외 포지션 리스트의 name·market을 보강한 새 리스트를 반환한다.

    - name: 조회 성공 시 영문 캐노니컬 이름으로 교체(실패 시 브로커 원본 유지).
    - market: `_needs_market_resolution`(빈 값 또는 "US" 센티널)인 경우에만 조회 시장으로
      채운다(실패 시 `db`·`user_id`가 있으면 저장된 시장, 그다음 NASDAQ 폴백). 브로커가 확정한 시장은 그대로 둔다.
    """
    tickers = {p["ticker"] for p in positions}
    meta: dict[str, dict[str, str | None]] = {}
    uncached: list[str] = []

    for ticker in tickers:
        cached = await get_cached_json(cache, overseas_stock_meta_key(ticker))
        if cached:
            meta[ticker] = cached
        else:
            uncached.append(ticker)

    if uncached:
        resolved = await asyncio.gather(*(resolve_ticker_meta(t) for t in uncached))
        for ticker, (name, market) in zip(uncached, resolved, strict=True):
            norm_market = market if market in _VALID_US_MARKETS else None
            entry: dict[str, str | None] = {"name": name, "market": norm_market}
            meta[ticker] = entry
            if name or norm_market:
                ttl = TTL_OVERSEAS_STOCK_META if norm_market else TTL_OVERSEAS_STOCK_META_PARTIAL
                await set_cached_json(cache, overseas_stock_meta_key(ticker), entry, ttl)

    unresolved = {
        p["ticker"]
        for p in positions
        if _needs_market_resolution(p.get("market")) and not meta.get(p["ticker"], {}).get("market")
    }
    known = await known_overseas_markets(db, user_id, unresolved) if db is not None and user_id and unresolved else {}

    enriched: list[dict] = []
    for p in positions:
        m = meta.get(p["ticker"], {})
        name = m.get("name") or p["name"]
        if _needs_market_resolution(p.get("market")):
            market = m.get("market") or known.get(p["ticker"]) or _FALLBACK_MARKET
            if not m.get("market"):
                logger.warning(
                    "overseas_market_fallback",
                    ticker=p["ticker"],
                    fallback=market,
                    source="stored" if p["ticker"] in known else "default",
                )
        else:
            market = p["market"]
        enriched.append({**p, "name": name, "market": market})
    return enriched
