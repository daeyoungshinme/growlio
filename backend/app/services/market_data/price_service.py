"""현재가 조회 서비스.

우선순위:
  1. 국내(KOSPI/KOSDAQ): Naver Finance → pykrx → Yahoo Finance → KIS API
  2. 해외: Yahoo Finance (API 키 불필요, ~15분 지연) → KIS API (설정된 경우, 실시간)

Yahoo Finance가 Render 등 클라우드 호스팅 IP를 차단해 401을 반환하는 경우를 대비해
국내 종목은 Naver/pykrx를 우선 시도한다 (yfinance 함수 → yahoo_price.py,
국내 폴백 함수 → price_sync_sources.py).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable, Mapping
from functools import partial

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import DOMESTIC_MARKETS
from app.core.config import settings
from app.models.asset import AssetAccount
from app.services.accounts._account_queries import active_accounts_stmt
from app.services.accounts.credential_service import decrypt_kis_credentials
from app.services.market_data.fx_official import ensure_official_fx
from app.services.market_data.price_sync_sources import sync_naver_quote, sync_pykrx_price
from app.services.market_data.yahoo_price import (
    _sync_pykrx_returns_batch,
    fetch_yahoo_batch,
    fetch_yahoo_returns_batch,
    run_yf_bounded,
)
from app.utils.cache_keys import (
    PRICE_RETURN_MISS,
    TTL_PRICE_CURRENT,
    TTL_PRICE_MISS,
    TTL_PRICE_MISS_SUSPECT,
    TTL_PRICE_RETURN,
    CacheStoreType,
    current_price_key,
    daily_change_key,
    price_miss_key,
    price_miss_suspect_key,
    price_return_key,
)
from app.utils.circuit_breaker import CircuitOpenError, kis_circuit, naver_circuit, yahoo_circuit
from app.utils.currency import get_live_or_cached_usd_krw, get_usd_krw_rate

logger = structlog.get_logger()

# 국내 시세는 종목마다 스레드(Naver → pykrx)를 하나씩 쓴다 — 보유 종목이 많은 콜드 조회가 기본 스레드풀을 채우면
# 인증(JWT 검증도 to_thread)까지 줄을 선다(plans/151 A4). Yahoo 슬롯(_yfinance_sem)과는 따로 둔다
_DOMESTIC_PRICE_CONCURRENCY = 4
_domestic_price_sem = asyncio.Semaphore(_DOMESTIC_PRICE_CONCURRENCY)


async def _bounded_domestic_price(
    ticker: str, loop: asyncio.AbstractEventLoop, change_sink: dict[str, float] | None = None
) -> float | None:
    async with _domestic_price_sem:
        return await domestic_price_fallback(ticker, loop, change_sink=change_sink)


async def domestic_price_fallback(
    ticker: str, loop: asyncio.AbstractEventLoop, *, change_sink: dict[str, float] | None = None
) -> float | None:
    """국내 종목 전용 폴백: Naver Finance → pykrx 순으로 시도.

    `change_sink`를 주면 같은 Naver 응답의 전일 대비 등락률을 담는다 — 호출부가 등락률 캐시도 채워 종목 현황이
    같은 API를 다시 부르지 않게(plans/213 후속).
    """
    try:
        price, change = await naver_circuit.call(loop.run_in_executor, None, partial(sync_naver_quote, ticker))
    except CircuitOpenError:
        price, change = None, None
    except Exception as e:
        logger.warning("naver_price_failed", ticker=ticker, error=str(e))
        price, change = None, None
    if change_sink is not None and change is not None:
        change_sink[ticker] = change
    if price:
        return price

    return await loop.run_in_executor(None, partial(sync_pykrx_price, ticker))


async def _read_cached_prices(cache: CacheStoreType, tickers: list[tuple[str, str]]) -> dict[str, float]:
    """배치 대상 티커의 현재가 캐시를 일괄 조회."""
    price_map: dict[str, float] = {}
    if not cache:
        return price_map
    cached_values = await cache.mget([current_price_key(t, m) for t, m in tickers])
    for (ticker, _), cached in zip(tickers, cached_values, strict=False):
        if cached:
            try:
                price_map[ticker] = float(cached)
            except (ValueError, TypeError):
                logger.warning("price_cache_malformed", ticker=ticker, cached=cached)
    return price_map


async def _read_known_misses(cache: CacheStoreType, tickers: list[tuple[str, str]]) -> set[str]:
    """최근 공개 소스(Naver·pykrx·Yahoo)가 모두 실패한 티커 — 그 단계를 건너뛴다(plans/151 A2)."""
    if not cache or not tickers:
        return set()
    flags = await cache.mget([price_miss_key(t, m) for t, m in tickers])
    return {t for (t, _), flag in zip(tickers, flags, strict=False) if flag}


def classify_misses(
    targets: list[tuple[str, str]],
    found: Callable[[tuple[str, str]], bool],
    source_ok: Callable[[bool], bool],
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """못 받은 종목을 (바로 기록, 의심)으로 나눈다 — 소스 묶음(국내·해외) 단위.

    - 조회 뒤 그 묶음의 소스 서킷이 열려 있으면 둘 다 아님 — 서킷은 2분이면 닫히는데 미스 표식은 10분이라,
      기록하면 짧은 장애가 10분짜리 시세 공백이 된다(`source_ok(domestic)`이 False).
    - 같은 묶음에서 다른 종목은 받았으면 바로 기록.
    - 묶음 전체가 비었으면 일시 장애일 수도 있어 의심만 — 연달아 또 실패하면 `resolve_misses`가 기록한다.
      단일 종목 호출이나 다른 종목이 캐시 적중이라 혼자 조회된 상장폐지 종목도 이렇게 잡힌다.
    """
    confirmed: list[tuple[str, str]] = []
    suspects: list[tuple[str, str]] = []
    for domestic in (True, False):
        group = [tm for tm in targets if (tm[1].upper() in DOMESTIC_MARKETS) is domestic]
        failed = [tm for tm in group if not found(tm)]
        if not failed or not source_ok(domestic):
            continue
        (confirmed if len(failed) < len(group) else suspects).extend(failed)
    return confirmed, suspects


async def resolve_misses(
    cache: CacheStoreType,
    scope: str,
    targets: list[tuple[str, str]],
    found: Callable[[tuple[str, str]], bool],
    source_ok: Callable[[bool], bool],
) -> list[tuple[str, str]]:
    """미스로 기록할 종목 — `classify_misses`의 의심 종목은 직전 의심 표식이 있을 때만(두 번째 연속 실패)."""
    confirmed, suspects = classify_misses(targets, found, source_ok)
    if not cache or not suspects:
        return confirmed
    keys = [price_miss_suspect_key(scope, t, m) for t, m in suspects]
    flags = await cache.mget(keys)
    confirmed += [tm for tm, flag in zip(suspects, flags, strict=False) if flag]
    await asyncio.gather(
        *(cache.set(k, "1", ex=TTL_PRICE_MISS_SUSPECT) for k, flag in zip(keys, flags, strict=False) if not flag)
    )
    return confirmed


def _current_price_sources_ok(domestic: bool) -> bool:
    """현재가 공개 소스 서킷이 닫혀 있나 — 국내는 Naver와 Yahoo(마지막 폴백), 해외는 Yahoo."""
    return yahoo_circuit.is_available() and (not domestic or naver_circuit.is_available())


def _return_sources_ok(_domestic: bool) -> bool:
    return yahoo_circuit.is_available()


async def _write_known_misses(cache: CacheStoreType, misses: list[tuple[str, str]]) -> None:
    if not cache or not misses:
        return
    await asyncio.gather(*(cache.set(price_miss_key(t, m), "1", ex=TTL_PRICE_MISS) for t, m in misses))


async def _write_cached_prices(
    cache: CacheStoreType, tickers: list[tuple[str, str]], price_map: dict[str, float]
) -> None:
    """새로 조회된 가격을 현재가 캐시에 저장."""
    if not cache:
        return
    newly_fetched = [(t, m) for t, m in tickers if price_map.get(t)]
    if not newly_fetched:
        return
    await asyncio.gather(
        *(
            cache.set(current_price_key(ticker, market), str(price_map[ticker]), ex=TTL_PRICE_CURRENT)
            for ticker, market in newly_fetched
        )
    )


async def _write_cached_daily_changes(
    cache: CacheStoreType, tickers: list[tuple[str, str]], changes: dict[str, float]
) -> None:
    """현재가와 함께 받은 등락률을 종목 현황(`market_data/daily_change`)의 캐시에 넣는다 — 0%도 값이다."""
    if not cache or not changes:
        return
    await asyncio.gather(
        *(
            cache.set(daily_change_key(t, m.upper()), str(changes[t]), ex=TTL_PRICE_CURRENT)
            for t, m in tickers
            if t in changes
        )
    )


async def fetch_prices_batch(
    user_id: uuid.UUID,
    tickers: list[tuple[str, str]],
    db: AsyncSession,
    cache: CacheStoreType = None,
    kis_accounts: Mapping[str, AssetAccount] | None = None,
) -> dict[str, float]:
    """여러 종목 현재가를 한 번에 조회. {ticker: price}

    국내 종목은 Naver/pykrx로 먼저 채우고, 남은 종목만 Yahoo Finance 배치 조회 →
    그래도 실패한 종목은 KIS로 보완한다. 캐시(15분)를 우선 조회하고, 새로 조회한 가격은 캐시에 반영한다.

    `kis_accounts`(티커 → 소유 검증된 계좌)를 주면 KIS 폴백은 그 계좌로만, 매핑된 티커만 시도한다
    (`/stocks` 라우터 — 사용자가 지정한 계좌). `None`이면 유저의 아무 KIS 계좌를 쓴다(내부 호출).
    """
    if not tickers:
        return {}

    loop = asyncio.get_running_loop()
    price_map: dict[str, float] = await _read_cached_prices(cache, tickers)
    remaining = [(t, m) for t, m in tickers if t not in price_map]
    # 상장폐지·비상장 코드는 공개 소스 체인을 매 요청 다시 돌지 않는다. KIS는 계좌마다 결과가 달라 그대로 시도한다
    known_misses = await _read_known_misses(cache, remaining)
    public_targets = [(t, m) for t, m in remaining if t not in known_misses]

    domestic = [(t, m) for t, m in public_targets if m.upper() in DOMESTIC_MARKETS]
    changes: dict[str, float] = {}
    if domestic:
        domestic_results = await asyncio.gather(
            *(_bounded_domestic_price(t, loop, changes) for t, _ in domestic), return_exceptions=True
        )
        await _write_cached_daily_changes(cache, domestic, changes)
        for (ticker, _), result in zip(domestic, domestic_results, strict=False):
            if isinstance(result, (int, float)) and result > 0:
                price_map[ticker] = float(result)

    yahoo_targets = [(t, m) for t, m in public_targets if t not in price_map]
    price_map.update(await fetch_yahoo_batch(yahoo_targets))
    misses = await resolve_misses(
        cache, "current", public_targets, lambda tm: bool(price_map.get(tm[0])), _current_price_sources_ok
    )
    await _write_known_misses(cache, misses)

    missing = [(t, m) for t, m in remaining if t not in price_map or price_map[t] == 0]
    # Actions 백업 알림(plans/163 C)은 자격증명 키가 없다 — 복호화 실패를 시도하지 않고 공개 소스 결과만 쓴다
    if missing and settings.job_runner != "actions":
        if kis_accounts is None:
            any_account = await _get_any_kis_account(user_id, db)
            kis_targets = [(t, m, any_account) for t, m in missing] if any_account else []
        else:
            kis_targets = [(t, m, kis_accounts[t]) for t, m in missing if t in kis_accounts]
        # KIS 폴백은 토큰 조회·저장으로 같은 AsyncSession을 쓴다 — 동시 사용 불가라 순차 실행
        # (KIS 호출 자체도 rate limiter로 직렬화되므로 느려지지 않는다).
        for ticker, market, account in kis_targets:
            try:
                result = await _fetch_fallback(account, ticker, market, db, cache)
            except Exception as e:
                logger.warning("kis_price_fallback_failed", ticker=ticker, error=str(e))
                continue
            if isinstance(result, (int, float)) and result > 0:
                price_map[ticker] = float(result)

    await _write_cached_prices(cache, remaining, price_map)

    return price_map


async def fetch_prices_batch_krw(
    user_id: uuid.UUID,
    tickers: list[tuple[str, str]],
    db: AsyncSession,
    cache: CacheStoreType = None,
    kis_accounts: Mapping[str, AssetAccount] | None = None,
    *,
    require_live_rate: bool = False,
) -> dict[str, float]:
    """`fetch_prices_batch()`의 원시 가격(해외는 USD)을 KRW로 환산해 반환한다. `kis_accounts`는 그대로 전달.

    `require_live_rate=True`면 실환율(실시간·캐시)이 없을 때 해외 종목을 결과에서 뺀다 — 고정 fallback(1300)으로
    환산한 값으로 알림을 판정하면 BELOW가 거짓 발동한다(plans/128 C3). 평가액 환산 호출부는 기본값(fallback 허용).

    해외 종목은 Yahoo Finance가 원종목 통화(USD) 그대로 응답하므로, `positions.py` 동기화
    로직과 동일하게 환율을 곱해야 KRW 전용 필드(`current_price_krw` 등)에 안전하게 대입할 수
    있다 — 호출부가 직접 환산하지 않고 원시 가격을 그대로 쓰면 목표금액(KRW)을 USD 가격으로
    나누는 계산에서 수량이 환율 배수만큼 부풀려진다.
    """
    price_map = await fetch_prices_batch(user_id, tickers, db, cache, kis_accounts=kis_accounts)
    market_by_ticker = dict(tickers)
    has_overseas = any(market.upper() not in DOMESTIC_MARKETS for _, market in tickers)
    if not has_overseas:
        return price_map

    def is_overseas(ticker: str) -> bool:
        return market_by_ticker.get(ticker, "").upper() not in DOMESTIC_MARKETS

    if require_live_rate:
        usd_rate, is_live = await get_live_or_cached_usd_krw(cache)
        if not is_live:
            logger.warning("overseas_prices_skipped_no_live_rate", tickers=len(price_map))
            return {ticker: price for ticker, price in price_map.items() if not is_overseas(ticker)}
    else:
        usd_rate = await get_usd_krw_rate(cache)
    return {ticker: (price * usd_rate if is_overseas(ticker) else price) for ticker, price in price_map.items()}


async def get_historical_returns(
    tickers: list[tuple[str, str]],
    cache: CacheStoreType = None,
    years: int = 10,
) -> dict[tuple[str, str], dict]:
    """각 종목의 최근 N년 누적/연환산 수익률을 **원화 기준**으로 반환한다(미국 상장 종목은 환율 변동 포함, plans/217).

    Yahoo Finance는 종목별 개별 호출 대신 한 번의 batch download로 조회한다(`_sync_calc_returns_batch`).
    Yahoo가 실패했거나(클라우드 호스팅 IP 차단 등) 회로가 열려 있어도, 국내(KOSPI/KOSDAQ) 종목은
    pykrx로 보완한다(`_sync_pykrx_returns_batch`) — 해외 종목은 대체 소스가 없어 그대로 누락된다.
    """
    if not tickers:
        return {}

    return_map: dict[tuple[str, str], dict] = {}
    missing: list[tuple[str, str]] = []

    cached_values: list[str | None] = [None] * len(tickers)
    if cache:
        cached_values = await cache.mget([price_return_key(years, t, m) for t, m in tickers])

    for (ticker, market), cached in zip(tickers, cached_values, strict=False):
        if not cached:
            missing.append((ticker, market))
            continue
        parsed = json.loads(cached)
        # PRICE_RETURN_MISS("null") — 최근 Yahoo·pykrx 모두 실패, 결과에서 빠지는 건 조회 실패와 같다(plans/151 A2)
        if parsed is not None:
            return_map[(ticker, market)] = parsed

    newly_fetched: dict[tuple[str, str], dict] = {}

    if missing:
        await ensure_official_fx()
        batch_result = await fetch_yahoo_returns_batch(missing, years)
        newly_fetched.update(batch_result)
        missing = [tm for tm in missing if tm not in batch_result]

    domestic_missing = [(t, m) for t, m in missing if m.upper() in DOMESTIC_MARKETS]
    if domestic_missing:
        # pykrx는 스레드 안전성이 보장되지 않아(동시 호출 시 프로세스 크래시 관측됨) Yahoo와
        # 동일한 세마포어로 동시 실행 개수를 제한한다 — 목표 역산 기간별 추천처럼 여러 조합이
        # asyncio.gather로 병렬 호출하는 경로에서 특히 중요하다.
        pykrx_result = await run_yf_bounded(_sync_pykrx_returns_batch, domestic_missing, years)
        newly_fetched.update(pykrx_result)

    return_map.update(newly_fetched)

    if newly_fetched and cache:
        await asyncio.gather(
            *(
                cache.setex(price_return_key(years, t, m), TTL_PRICE_RETURN, json.dumps(result))
                for (t, m), result in newly_fetched.items()
            )
        )
    asked = list(newly_fetched) + missing
    still_missing = await resolve_misses(
        cache, f"return{years}y", asked, lambda tm: tm in newly_fetched, _return_sources_ok
    )
    if still_missing and cache:
        await asyncio.gather(
            *(cache.setex(price_return_key(years, t, m), TTL_PRICE_MISS, PRICE_RETURN_MISS) for t, m in still_missing)
        )

    return return_map


async def _get_any_kis_account(user_id: uuid.UUID, db: AsyncSession) -> AssetAccount | None:
    """유저의 활성 KIS 계좌 중 자격증명이 있는 첫 번째 계좌를 반환."""
    return await db.scalar(
        active_accounts_stmt(user_id).where(
            AssetAccount.data_source == "KIS_API",
            AssetAccount.kis_app_key.is_not(None),
        )
    )


async def _fetch_fallback(
    account: AssetAccount, ticker: str, market: str, db: AsyncSession, cache: CacheStoreType
) -> float | None:
    try:
        price = await price_via_kis(account, ticker, market, db, cache)
        if price:
            return price
    except Exception as e:
        logger.warning("kis_price_fallback_failed", ticker=ticker, error=str(e), exc_type=type(e).__name__)
    return None


async def price_via_kis(
    account: AssetAccount, ticker: str, market: str, db: AsyncSession, cache: CacheStoreType
) -> float | None:
    """KIS API로 현재가 조회 — 다른 소스가 실패했을 때만 쓰는 최후 폴백.
    반복 실패 시 빠른 실패를 위해 `kis_circuit`으로 보호한다."""
    if not kis_circuit.is_available():
        return None
    # 소문자 "kospi"가 해외 시세 TR로 가지 않게 — 국내/해외 판정과 KIS 거래소 코드 매핑 모두 대문자 기준
    market = market.upper()

    from app.kis.auth import get_access_token

    creds = decrypt_kis_credentials(account)
    if creds is None:
        return None
    app_key, app_secret = creds

    try:
        is_mock = account.is_mock_mode
        token = await get_access_token(
            app_key,
            app_secret,
            is_mock=is_mock,
            cache=cache,
            db=db,
            user_id=str(account.user_id),
            account_id=str(account.id),
        )
        price: float | None
        if market in DOMESTIC_MARKETS:
            from app.kis.domestic_quote import get_domestic_price

            price = await get_domestic_price(app_key, app_secret, token, ticker, is_mock=is_mock)
        else:
            from app.kis.exchange_master import resolve_kis_overseas_market
            from app.kis.overseas_quote import get_overseas_price

            kis_market = await resolve_kis_overseas_market(ticker, market, cache)
            result = await get_overseas_price(app_key, app_secret, token, ticker, kis_market, is_mock=is_mock)
            # 현지통화(USD) 시세 — Yahoo 경로와 같은 단위. 과거 "price" 키를 읽어 항상 None이던 버그 수정.
            price = float(result.get("price_usd", 0)) or None
    except Exception as e:
        logger.warning("kis_price_fetch_failed", ticker=ticker, market=market, error=str(e))
        kis_circuit.record_failure()
        raise

    kis_circuit.record_success()
    return price
