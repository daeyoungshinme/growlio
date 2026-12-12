"""Yahoo Finance 종목 가격 조회 유틸리티.

**이 모듈의 책임:** 개별 종목의 현재가·배치 가격·기간 수익률 조회 (종목 단위 I/O).
거시 지표(VIX, 금리차 등)는 market_data_fetcher.py가 담당한다.

티커 변환:
  KOSPI  005930  →  005930.KS
  KOSDAQ 035720  →  035720.KQ
  NYSE/NASDAQ AAPL → AAPL
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any

import structlog

from app.constants import DOMESTIC_MARKETS
from app.core.config import settings
from app.services.market_data.fx_official import USDKRW_SYMBOL, merge_official_rows, rates_on
from app.services.market_data.price_sync_sources import sync_fdr_kosdaq_tickers, sync_pykrx_close_series
from app.utils.circuit_breaker import yahoo_circuit
from app.utils.kst import today_kst

if TYPE_CHECKING:
    from datetime import date

logger = structlog.get_logger()

_yfinance_sem = asyncio.Semaphore(settings.api_semaphore_limit)

# yfinance 0.2.x `download()`는 호출마다 전역 `shared._DFS`를 비우고 거기에 종목별 결과를 모은다.
# executor에서 두 호출이 겹치면(공용 세마포어는 5칸) 한쪽이 다른 쪽 결과를 지워 종목이 조용히 빠졌다 —
# 그래서 download만 프로세스 안에서 직렬화한다(plans/79 G). Ticker 단건 조회(`history`)는 전역 상태가 없어 대상 아님.
_yf_download_lock = threading.Lock()


def yf_download(tickers: Any, **kwargs: Any) -> Any:
    """`yfinance.download` 직렬화 래퍼 — 앱 코드의 모든 배치 다운로드는 이것을 쓴다."""
    import yfinance as yf

    with _yf_download_lock:
        return yf.download(tickers, **kwargs)


_kosdaq_tickers: frozenset[str] = frozenset()
"""KOSDAQ 상장 코드 집합 — KIS/키움/토스 잔고 파서가 국내 보유종목 market을 전부 "KOSPI"로 채워
(KOSDAQ 미구분) KOSDAQ 종목이 `.KS`로 조회되어 Yahoo 404가 나던 문제를 심볼 변환 단계에서 교정한다.
저장된 market은 `"{ticker}-{market}"` 매칭 키에 쓰이므로 건드리지 않는다. 비어 있으면(로드 전·실패)
기존대로 `.KS`를 쓴다. `refresh_kosdaq_tickers()`가 기동 시 + 매일 갱신."""


def to_yf_symbol(ticker: str, market: str) -> str:
    """Yahoo Finance 심볼 변환 (KOSPI/KRX → .KS, KOSDAQ → .KQ, 해외 그대로).

    market이 KOSPI/KRX여도 KOSDAQ 상장 코드면 `.KQ`로 보정한다(`_kosdaq_tickers` 참고)."""
    m = market.upper()
    if m in ("KOSPI", "KRX"):
        code = ticker.zfill(6)
        return f"{code}.KQ" if code in _kosdaq_tickers else f"{code}.KS"
    if m == "KOSDAQ":
        return f"{ticker.zfill(6)}.KQ"
    return ticker


def is_usd_symbol(symbol: str) -> bool:
    """Yahoo 심볼이 달러로 거래되는지 — `.KS`·`.T` 같은 거래소 접미사와 환율(`=X`)이 아니면 미국 상장이다."""
    return "." not in symbol and "=" not in symbol


_KOSDAQ_RETRY_DELAY_SECONDS = 300.0
"""집합이 비어 있는 상태(기동 직후 첫 로드 실패)에서만 쓰는 1회 재시도 지연 — 다음 정기 실행(07:35)까지
KOSDAQ 보유종목이 `.KS`로 조회되는 구간을 줄인다. 이미 로드된 집합이 있으면 재시도하지 않는다(전일 값으로 충분)."""


async def refresh_kosdaq_tickers(retry_delay: float = _KOSDAQ_RETRY_DELAY_SECONDS) -> None:
    """KOSDAQ 상장 코드 집합을 갱신한다. 실패 시 기존 집합 유지(fail-soft)."""
    global _kosdaq_tickers
    loop = asyncio.get_running_loop()
    for attempt in range(2):
        codes = await loop.run_in_executor(None, sync_fdr_kosdaq_tickers)
        if codes:
            _kosdaq_tickers = codes
            logger.info("kosdaq_tickers_refreshed", count=len(codes), attempt=attempt + 1)
            return
        logger.warning("kosdaq_tickers_refresh_empty", attempt=attempt + 1, loaded=len(_kosdaq_tickers))
        if _kosdaq_tickers or attempt == 1:
            return
        await asyncio.sleep(retry_delay)


def _sync_usdkrw() -> float:
    """동기 함수 — run_in_executor로 호출. 실패 시 0.0 반환."""
    import yfinance as yf

    try:
        hist = yf.Ticker(USDKRW_SYMBOL).history(period="5d")
        if not hist.empty:
            rate = float(hist["Close"].iloc[-1])
            if rate > 0:
                return rate
    except Exception as e:
        logger.warning("usdkrw_fetch_failed", error=str(e))
    return 0.0


def _sync_yahoo_batch(items: list[tuple[str, str]]) -> dict[str, float]:
    """여러 종목을 한 번의 download 호출로 조회. {ticker: price}"""

    if not items:
        return {}

    sym_map = {to_yf_symbol(t, m): t for t, m in items}
    symbols = list(sym_map.keys())

    for attempt in range(3):
        try:
            data = yf_download(
                symbols,
                period="5d",
                auto_adjust=True,
                progress=False,
                threads=False,
            )
            close = data.get("Close")
            if close is None or (hasattr(close, "empty") and close.empty):
                if attempt < 2:
                    time.sleep(1)
                    continue
                return {}

            result: dict[str, float] = {}
            for sym, orig in sym_map.items():
                try:
                    col = close[sym].dropna()
                    if not col.empty:
                        val = float(col.iloc[-1])
                        if val > 0:
                            result[orig] = val
                except (KeyError, IndexError, ValueError) as e:
                    logger.debug("yahoo_price_parse_skip", sym=sym, error=str(e))
            return result
        except Exception as e:
            logger.warning("yahoo_batch_failed", attempt=attempt + 1, error=str(e))
            if attempt < 2:
                time.sleep(1)
    return {}


def _sync_yahoo_daily_changes(items: list[tuple[str, str]]) -> dict[str, float]:
    """여러 종목의 전일 대비 등락률(%) {ticker: pct} — 5일 일봉의 마지막 두 종가(장중엔 오늘 봉이 마지막).

    현지 통화 기준이라 해외 종목은 환율 변동을 섞지 않는다. 한 번의 download로 묶는다(`_sync_yahoo_batch`와 같은 패턴).
    """
    if not items:
        return {}
    sym_map = {to_yf_symbol(t, m): t for t, m in items}
    try:
        data = yf_download(list(sym_map), period="5d", auto_adjust=True, progress=False, threads=False)
    except Exception as e:
        logger.warning("yahoo_daily_change_failed", error=str(e))
        return {}
    close = data.get("Close")
    if close is None or (hasattr(close, "empty") and close.empty):
        return {}
    result: dict[str, float] = {}
    for sym, orig in sym_map.items():
        try:
            col = close[sym].dropna()
            if len(col) < 2:
                continue
            prev, last = float(col.iloc[-2]), float(col.iloc[-1])
            if prev > 0 and last > 0:
                result[orig] = round((last / prev - 1) * 100, 2)
        except (KeyError, IndexError, ValueError) as e:
            logger.debug("yahoo_daily_change_parse_skip", sym=sym, error=str(e))
    return result


# ── 비동기 진입점 — 모듈 밖에서는 `_sync_*`를 직접 부르지 말고 이것을 쓴다 ──────────────
# 서킷 브레이커(yahoo_circuit)·동시성 세마포어(_yfinance_sem)를 거쳐 Yahoo 장애 시 요청이 쌓이지 않게 한다.
# 서킷이 열려 있으면 조회 없이 실패값(0.0 / None / {})을 돌려주므로 호출부 폴백 경로를 그대로 탄다.


async def run_yf_bounded[T](func: Callable[..., T], *args: Any) -> T:
    """동기 Yahoo/pykrx 조회를 공유 동시성 슬롯(`_yfinance_sem`) 안에서 executor로 실행한다.

    서킷 브레이커는 다루지 않는다 — `fetch_yf_close_series`/`fetch_yf_info`처럼 스스로 서킷을 기록하는
    함수용이다. 실패를 서킷에 반영해야 하는 단건 조회는 `_run_guarded`를 쓴다."""
    loop = asyncio.get_running_loop()
    async with _yfinance_sem:
        return await loop.run_in_executor(None, partial(func, *args))


async def _run_guarded(func, *args, fallback):
    if not yahoo_circuit.is_available():
        return fallback
    result = await run_yf_bounded(func, *args)
    if result:
        yahoo_circuit.record_success()
    else:
        yahoo_circuit.record_failure()
    return result or fallback


async def fetch_usdkrw() -> float:
    """USD/KRW 환율. 실패·서킷 열림이면 0.0."""
    rate: float = await _run_guarded(_sync_usdkrw, fallback=0.0)
    return rate


async def fetch_yahoo_batch(items: list[tuple[str, str]]) -> dict[str, float]:
    """여러 종목 현재가 {ticker: price}. 실패·서킷 열림이면 빈 dict."""
    if not items:
        return {}
    prices: dict[str, float] = await _run_guarded(_sync_yahoo_batch, items, fallback={})
    return prices


async def fetch_yahoo_daily_changes(items: list[tuple[str, str]]) -> dict[str, float]:
    """여러 종목 전일 대비 등락률(%) {ticker: pct}. 실패·서킷 열림이면 빈 dict."""
    if not items:
        return {}
    changes: dict[str, float] = await _run_guarded(_sync_yahoo_daily_changes, items, fallback={})
    return changes


async def fetch_yahoo_returns_batch(items: list[tuple[str, str]], years: int) -> dict[tuple[str, str], dict]:
    """여러 종목의 기간 수익률 {(ticker, market): {...}}. 실패·서킷 열림이면 빈 dict."""
    if not items:
        return {}
    returns: dict[tuple[str, str], dict] = await _run_guarded(_sync_calc_returns_batch, items, years, fallback={})
    return returns


_MIN_YEARS_TO_ANNUALIZE = 1.0


def _cagr_from_prices(start_price: float, end_price: float, start_date, end_date) -> dict | None:
    """시작/종료 시점 가격으로 누적수익률·CAGR을 계산한다. 공통 계산 로직(yfinance/pykrx 공용).

    이력이 1년이 안 되면 연환산하지 않는다(`cagr_pct=None`) — 석 달 10%가 연 46%로 부풀어 추천·가중 평균을 왜곡한다.
    """
    if start_price <= 0:
        return None

    actual_years = (end_date - start_date).days / 365.25
    if actual_years < 0.1:
        return None

    cumulative = (end_price / start_price - 1) * 100
    cagr = (
        round(((end_price / start_price) ** (1 / actual_years) - 1) * 100, 2)
        if actual_years >= _MIN_YEARS_TO_ANNUALIZE
        else None
    )
    return {
        "cumulative_return_pct": round(cumulative, 2),
        "cagr_pct": cagr,
        "actual_years": round(actual_years, 1),
    }


def _pykrx_calc_return(ticker: str, market: str, start: date, end: date) -> dict | None:
    """국내(KOSPI/KOSDAQ) 종목 전용 pykrx CAGR 폴백 — Yahoo가 실패했거나(클라우드 IP 차단 등)
    회로가 열려 있을 때 사용. 해외 종목은 대체 소스가 없어 항상 None."""
    if market.upper() not in DOMESTIC_MARKETS:
        return None

    series = sync_pykrx_close_series(ticker.zfill(6), start, end)
    if series is None or len(series) < 2:
        return None

    return _cagr_from_prices(float(series.iloc[0]), float(series.iloc[-1]), series.index[0], series.index[-1])


def _fx_rows_from_close(close: Any) -> list[tuple[str, float]]:
    """다운로드 결과의 환율 열 + 연준 공표 환율(`fx_official`). 둘 다 없으면 빈 목록."""
    try:
        col = close[USDKRW_SYMBOL].dropna()
        yahoo = [(d.strftime("%Y-%m-%d"), float(v)) for d, v in col.items()]
    except (KeyError, AttributeError):
        yahoo = []
    return merge_official_rows(yahoo)


def _sync_calc_returns_batch(items: list[tuple[str, str]], years: int = 10) -> dict[tuple[str, str], dict]:
    """여러 종목의 N년 수익률을 한 번의 yfinance batch download로 계산한다. {(ticker, market): {...}}

    `_sync_yahoo_batch`(현재가)와 동일한 패턴 — 종목별 개별 `yf.Ticker().history()` 호출 대신
    한 번의 `yf.download()`로 묶어 조회 속도를 높이고 Yahoo 요청 수를 줄인다.
    미국 상장 종목은 시작·종료일 환율로 바꾼 **원화 수익률**이다 — 국내 종목과 한 표·한 평균에 들어간다(plans/217).
    환율이 없으면 달러 값을 섞지 않고 결과에서 뺀다.
    """

    if not items:
        return {}

    end = today_kst()
    try:
        start = end.replace(year=end.year - years)
    except ValueError:
        start = end.replace(year=end.year - years, day=28)

    # 같은 종목이 시장 코드만 달리(토스 US·KIS NASDAQ) 함께 올 수 있어 항목별로 돌려준다
    sym_by_item = {(t, m): to_yf_symbol(t, m) for t, m in items}
    symbols = list(dict.fromkeys(sym_by_item.values()))
    if any(is_usd_symbol(s) for s in symbols):
        symbols.append(USDKRW_SYMBOL)

    result: dict[tuple[str, str], dict] = {}
    for attempt in range(3):
        try:
            data = yf_download(
                symbols,
                start=start.isoformat(),
                end=end.isoformat(),
                auto_adjust=True,
                progress=False,
                threads=False,
            )
            close = data.get("Close")
            if close is None or (hasattr(close, "empty") and close.empty):
                if attempt < 2:
                    time.sleep(1)
                    continue
                return result

            fx_rows = _fx_rows_from_close(close)
            for key, sym in sym_by_item.items():
                try:
                    col = close[sym].dropna()
                    if len(col) < 2:
                        continue
                    start_price, end_price = float(col.iloc[0]), float(col.iloc[-1])
                    if is_usd_symbol(sym):
                        if not fx_rows:
                            logger.warning("historical_return_fx_missing", sym=sym)
                            continue
                        start_fx, end_fx = rates_on(fx_rows, [d.strftime("%Y-%m-%d") for d in col.index[[0, -1]]])
                        start_price, end_price = start_price * start_fx, end_price * end_fx
                    r = _cagr_from_prices(start_price, end_price, col.index[0], col.index[-1])
                    if r:
                        result[key] = r
                except (KeyError, IndexError, ValueError) as e:
                    logger.debug("historical_return_batch_parse_skip", sym=sym, error=str(e))
            return result
        except Exception as e:
            logger.warning("historical_return_batch_failed", attempt=attempt + 1, error=str(e))
            if attempt < 2:
                time.sleep(1)
    return result


def _sync_pykrx_returns_batch(items: list[tuple[str, str]], years: int = 10) -> dict[tuple[str, str], dict]:
    """국내 종목 목록의 N년 수익률을 pykrx로 종목별 조회한다. {(ticker, market): {...}}

    pykrx는 진짜 배치 API가 없어 종목별 순차 호출이다 — `market_data_fetcher.fetch_yf_close_series`의 폴백과
    동일한 전제. Yahoo가 실패했거나(circuit open 포함) 국내 종목만 대상으로 한다.
    """

    if not items:
        return {}

    end = today_kst()
    try:
        start = end.replace(year=end.year - years)
    except ValueError:
        start = end.replace(year=end.year - years, day=28)

    result: dict[tuple[str, str], dict] = {}
    for ticker, market in items:
        r = _pykrx_calc_return(ticker, market, start, end)
        if r:
            result[(ticker, market)] = r
    return result
