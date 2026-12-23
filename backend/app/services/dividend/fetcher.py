"""배당 데이터 멀티소스 조회 체인.

Naver Finance(ETF) → yfinance → KIS ETF API → KIS 일반 → DART → 정적 폴백
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from functools import partial
from typing import TYPE_CHECKING

import structlog

from app.constants import DOMESTIC_MARKETS
from app.kis.domestic_quote import get_domestic_dividend_info, get_domestic_etf_dividend_info
from app.services.dart_service import fetch_dart_dividend
from app.services.dividend.constants import (
    KNOWN_DIVIDEND_INFO,
    KNOWN_DIVIDEND_SCHEDULES,
    is_korean_etf,
)
from app.services.dividend.sync_sources import (
    PAYMENT_RULE_DEFAULT,
    PAYMENT_RULE_KR_ETF,
    PAYMENT_RULE_KR_STOCK,
    PAYMENT_RULE_US,
    sync_fetch_dividend_months,
    sync_naver_etf_dividend_info,
    sync_yahoo_dividend_info,
)
from app.services.market_data.yahoo_price import run_yf_bounded
from app.services.market_data.yahoo_price import to_yf_symbol as _to_yahoo_symbol
from app.utils.cache_keys import (
    TTL_DIVIDEND_INFO,
    TTL_DIVIDEND_MONTHS,
    TTL_DIVIDEND_NO_DIVIDEND_UNCERTAIN,
    dividend_info_key,
    dividend_months_key,
)
from app.utils.circuit_breaker import naver_circuit

if TYPE_CHECKING:
    from app.core.cache_store import CacheStore

logger = structlog.get_logger()


# ── 개별 소스 fetcher (try/except 캡슐화) ────────────────────────

# 예외로 끝난 소스 — "배당 없음" 응답과 구분해야 무배당 음성 캐시가 장애를 0으로 굳히지 않는다
_EMPTY_DIV: dict = {"dps": 0, "dividend_yield": 0, "fetch_failed": True}
_EMPTY_DIV_WITH_MONTHS: dict = {"dps": 0, "dividend_yield": 0, "dividend_months": [], "fetch_failed": True}


async def _try_source(coro, log_key: str, ticker: str, fallback: dict | None = None) -> dict:
    """코루틴을 실행하고 예외 발생 시 fallback dict를 반환하는 공통 래퍼."""
    try:
        return await coro
    except Exception as e:
        logger.warning(log_key, ticker=ticker, error=str(e))
        return fallback if fallback is not None else _EMPTY_DIV


async def _try_naver_etf(ticker: str, loop: asyncio.AbstractEventLoop) -> dict:
    """Naver ETF 분배금 조회. 실패 시 빈 결과, 일반주면 `not_etf` 표식."""
    return await _try_source(
        naver_circuit.call(loop.run_in_executor, None, partial(sync_naver_etf_dividend_info, ticker)),
        "naver_dividend_circuit_skipped",
        ticker,
        _EMPTY_DIV_WITH_MONTHS,
    )


async def _try_kis(fetch: Callable[..., Awaitable[dict]], ticker: str, kis_creds: dict, failure_event: str) -> dict:
    """KIS 배당 조회. 실패 시 빈 결과 반환."""
    return await _try_source(
        fetch(
            app_key=kis_creds["app_key"],
            app_secret=kis_creds["app_secret"],
            access_token=kis_creds["access_token"],
            ticker=ticker,
            is_mock=kis_creds["is_mock"],
        ),
        failure_event,
        ticker,
    )


def _merge_source(src: dict, dps: float, yield_decimal: float) -> tuple[float, float]:
    """소스 결과를 현재값에 병합. 기존값이 0일 때만 덮어쓴다."""
    new_dps = src["dps"] if src.get("dps", 0) > 0 and dps == 0.0 else dps
    new_yield = src["dividend_yield"] if src.get("dividend_yield", 0) > 0 and yield_decimal == 0.0 else yield_decimal
    return new_dps, new_yield


# ── 국내 종목 fallback 체인 ──────────────────────────────────────


async def _fetch_dart_and_static(
    ticker: str,
    market: str,
    dart_key: str,
    dps: float,
    yield_decimal: float,
) -> tuple[float, float]:
    """DART 조회 및 정적 폴백 — 마지막 수단.

    DPS가 0이면 yield 유무와 무관하게 DART를 시도한다.
    Naver는 yield만 반환하고 DPS를 주지 않으므로, DPS가 0인 채로
    DART를 건너뛰면 수량 기반 배당금 계산이 불가능해진다.
    """
    if dps == 0.0:
        dart = await fetch_dart_dividend(ticker, api_key=dart_key)
        if dart:
            if dps == 0.0:
                dps = dart["dps"]
            if yield_decimal == 0.0:
                yield_decimal = dart["dividend_yield"]
    if dps == 0.0 and yield_decimal == 0.0:
        known_info = KNOWN_DIVIDEND_INFO.get((ticker, market.upper()))
        if known_info:
            dps, yield_decimal = known_info
            logger.info("known_dividend_info_used", ticker=ticker, market=market)
        elif len(ticker) == 6 and ticker[-1] == "5":
            # 우선주(마지막 자리 5)에 대한 데이터가 없으면 보통주(마지막 자리 0) 폴백
            common_ticker = ticker[:-1] + "0"
            common_info = KNOWN_DIVIDEND_INFO.get((common_ticker, market.upper()))
            if common_info:
                dps, yield_decimal = common_info
                logger.info(
                    "preferred_stock_fallback_to_common",
                    preferred=ticker,
                    common=common_ticker,
                    market=market,
                )
    return dps, yield_decimal


async def _fetch_korean_fallbacks(
    ticker: str,
    market: str,
    is_etf: bool,
    dps: float,
    yield_decimal: float,
    kis_creds: dict | None,
    dart_key: str,
) -> tuple[float, float, bool]:
    """국내 종목 fallback 체인: KIS ETF → KIS 일반 → DART → 정적.

    세 번째 값은 예외로 끝난 소스가 있었는지 — 0으로 끝났을 때 "배당 없음"을 오래 굳히지 않는 데 쓴다.
    """
    failed = False
    if is_etf and (dps == 0.0 or yield_decimal == 0.0) and kis_creds:
        prev_dps = dps
        src = await _try_kis(get_domestic_etf_dividend_info, ticker, kis_creds, "kis_etf_dividend_fallback_failed")
        failed = failed or bool(src.get("fetch_failed"))
        dps, yield_decimal = _merge_source(src, dps, yield_decimal)
        if dps != prev_dps:
            logger.info("kis_etf_dividend_fallback_used", ticker=ticker)

    if (dps == 0.0 or yield_decimal == 0.0) and kis_creds:
        prev_dps = dps
        src = await _try_kis(get_domestic_dividend_info, ticker, kis_creds, "kis_dividend_fallback_failed")
        failed = failed or bool(src.get("fetch_failed"))
        dps, yield_decimal = _merge_source(src, dps, yield_decimal)
        if dps != prev_dps:
            logger.info("kis_dividend_fallback_used", ticker=ticker)

    dps, yield_decimal = await _fetch_dart_and_static(ticker, market, dart_key, dps, yield_decimal)
    return dps, yield_decimal, failed


# ── 네트워크 소스 체인 (sem 내부) ──────────────────────────────────


async def _fetch_from_network(
    ticker: str,
    market: str,
    is_korean: bool,
    yahoo_sym: str,
    loop: asyncio.AbstractEventLoop,
    dps: float,
    yield_decimal: float,
    months: list[int],
    need_months_fetch: bool,
    kis_creds: dict | None,
    dart_key: str,
) -> tuple[float, float, str | None, list[int], bool, bool, bool]:
    """네트워크 소스 전체 체인. (yield_decimal, dps, ex_div_date, months, months_failed, answered,
    fallback_failed) 반환.

    months_failed: 배당월 조회가 실패했고 대신 쓸 Naver 기준월도 없어 빈 목록인지 — 호출부가 짧게만 기억한다.

    answered: 주 소스(Naver ETF·Yahoo) 중 하나라도 예외 없이 응답했는지 — 0이 "배당 없음"인지 "조회 실패"인지 가른다.
    fallback_failed: 국내 후속 소스(KIS)나 Naver 중 예외로 끝난 게 있는지 — 있으면 "배당 없음"을 짧게만 기억한다.
    """
    ex_dividend_date = None
    answered = False
    fallback_failed = False
    etf_answered = False
    naver_failed = False
    not_etf = False
    record_months: list[int] = []

    if is_korean:
        naver_info = await _try_naver_etf(ticker, loop)
        not_etf = bool(naver_info.get("not_etf"))
        naver_failed = bool(naver_info.get("fetch_failed"))
        # Naver가 ETF라고 답하면 0도 그대로 믿는다 — 다른 소스는 국내 ETF 분배금을 모른다(plans/240)
        answered = etf_answered = not naver_failed and not not_etf
        dps, yield_decimal = _merge_source(naver_info, dps, yield_decimal)
        record_months = naver_info["dividend_months"]
        if naver_info.get("dps", 0) > 0 or naver_info.get("dividend_yield", 0) > 0:
            logger.debug("naver_dividend_used", ticker=ticker)

    if not etf_answered and (dps == 0.0 or yield_decimal == 0.0):
        # 공용 yfinance 동시성 슬롯 안에서 — 따로 executor로 부르면 리스크·추천 계산과 겹쳐 Yahoo 동시 호출이 늘어난다
        info = await run_yf_bounded(sync_yahoo_dividend_info, yahoo_sym)
        answered = answered or not info.get("fetch_failed")
        prev_dps, prev_yield = dps, yield_decimal
        dps, yield_decimal = _merge_source(info, dps, yield_decimal)
        if dps != prev_dps or yield_decimal != prev_yield:
            logger.debug("yahoo_dividend_used", ticker=ticker)
        ex_dividend_date = info.get("ex_dividend_date")

        if is_korean:
            # Naver 장애일 때만 종목코드로 ETF를 추측한다 — 코드로는 상장 ETF의 90%를 놓친다(plans/239)
            is_etf = naver_failed and is_korean_etf(ticker, market)
            dps, yield_decimal, fallback_failed = await _fetch_korean_fallbacks(
                ticker, market, is_etf, dps, yield_decimal, kis_creds, dart_key
            )
            # ETF 분배금은 Naver만 안다 — 장애 중의 0을 하루 동안 "배당 없음"으로 굳히지 않는다
            fallback_failed = fallback_failed or naver_failed

    months_failed = False
    if need_months_fetch:
        fetched = await run_yf_bounded(
            sync_fetch_dividend_months, yahoo_sym, _payment_rule(is_korean, etf_answered=etf_answered, not_etf=not_etf)
        )
        months = fetched or []
        if not months:
            # Naver는 올해 분배 **기준월**만 준다 — 지급은 다음 달. 연초엔 몇 달뿐이라 Yahoo 이력이 없을 때만 쓴다
            months = sorted(m % 12 + 1 for m in record_months)
        months_failed = fetched is None and not months

    return yield_decimal, dps, ex_dividend_date, months, months_failed, answered, fallback_failed


def _payment_rule(is_korean: bool, *, etf_answered: bool, not_etf: bool) -> str:
    """배당락 → 지급월 규칙. 국내는 Naver가 일반주라고 답했을 때만 일반주 규칙 — 장애로 모르면 예전 규칙(+1)."""
    if not is_korean:
        return PAYMENT_RULE_US
    if not_etf and not etf_answered:
        return PAYMENT_RULE_KR_STOCK
    return PAYMENT_RULE_KR_ETF if etf_answered else PAYMENT_RULE_DEFAULT


# ── 공개 API ────────────────────────────────────────────────────


async def fetch_ticker_dividend_info(
    ticker: str,
    market: str,
    cache: CacheStore,
    sem: asyncio.Semaphore,
    kis_creds: dict | None,
    dart_key: str,
) -> tuple[float, float, list[int], str | None]:
    """배당 수익률, DPS, 배당월, 배당락일을 멀티소스 폴백 체인으로 조회한다.

    Returns: (yield_decimal, dps, months, ex_dividend_date)
    소스 우선순위: Naver(ETF만) → yfinance → KIS ETF → KIS 일반 → DART → 정적 폴백
    """
    loop = asyncio.get_running_loop()
    is_korean = market.upper() in DOMESTIC_MARKETS
    yahoo_sym = _to_yahoo_symbol(ticker, market)
    yield_decimal = 0.0
    dps = 0.0
    ex_dividend_date = None

    # 배당월: 정적 스케줄 > 캐시 > 네트워크
    known = KNOWN_DIVIDEND_SCHEDULES.get((ticker, market.upper()))
    months: list[int] = known if known is not None else []
    need_months_fetch = known is None

    months_cache_key = dividend_months_key(ticker, market)
    info_cache_key = dividend_info_key(ticker, market)

    if need_months_fetch:
        cached_months = await cache.get(months_cache_key)
        if cached_months:
            try:
                months = json.loads(cached_months)
                need_months_fetch = False
            except (json.JSONDecodeError, TypeError):
                await cache.delete(months_cache_key)

    months_uncached = need_months_fetch
    cached_info = await cache.get(info_cache_key)
    if cached_info:
        try:
            cached = json.loads(cached_info)
            if cached.get("no_dividend"):
                # 소스가 정상 응답한 "배당 없음" — 성장주·TR ETF·금이 매 미스마다 7개 소스를 다시 타지 않게
                return 0.0, 0.0, months, ex_dividend_date
            dps = cached["dps"] if dps == 0.0 else dps
            yield_decimal = cached["yield_decimal"] if yield_decimal == 0.0 else yield_decimal
        except (json.JSONDecodeError, TypeError, KeyError):
            await cache.delete(info_cache_key)

    if dps > 0 and yield_decimal > 0 and not need_months_fetch:
        return yield_decimal, dps, months, ex_dividend_date

    async with sem:
        (
            yield_decimal,
            dps,
            ex_dividend_date,
            months,
            months_failed,
            answered,
            fallback_failed,
        ) = await _fetch_from_network(
            ticker,
            market,
            is_korean,
            yahoo_sym,
            loop,
            dps,
            yield_decimal,
            months,
            need_months_fetch,
            kis_creds,
            dart_key,
        )

    if months_uncached:
        # 실패한 빈 배당월을 7일 굳히면 월별 예상 배당에서 그 종목이 통째로 빠진다(plans/243)
        months_ttl = TTL_DIVIDEND_NO_DIVIDEND_UNCERTAIN if months_failed else TTL_DIVIDEND_MONTHS
        await cache.setex(months_cache_key, months_ttl, json.dumps(months))

    if dps > 0 or yield_decimal > 0:
        await cache.setex(info_cache_key, TTL_DIVIDEND_INFO, json.dumps({"dps": dps, "yield_decimal": yield_decimal}))
    elif answered:
        # 후속 소스가 장애였으면 그 소스가 배당을 알려줬을 수도 있다 — 하루가 아니라 짧게만 "배당 없음"(plans/126 B5)
        ttl = TTL_DIVIDEND_NO_DIVIDEND_UNCERTAIN if fallback_failed else TTL_DIVIDEND_INFO
        await cache.setex(info_cache_key, ttl, json.dumps({"dps": 0.0, "yield_decimal": 0.0, "no_dividend": True}))
    else:
        logger.warning("dividend_all_sources_failed", ticker=ticker, market=market)

    return yield_decimal, dps, months, ex_dividend_date
