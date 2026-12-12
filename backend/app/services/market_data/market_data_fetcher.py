"""거시 시장 지표 조회 유틸.

**이 모듈의 책임:** VIX·장단기 금리차·공포탐욕 지수 등 매크로 지표 및 팩터·리스크 분석용
배치 수익률 데이터 수집 (factor_service, portfolio_optimizer, risk_service 공용).
개별 종목 가격·수익률 조회는 yahoo_price.py가 담당한다.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from typing import TYPE_CHECKING

import structlog

from app.services.market_data.price_sync_sources import sync_pykrx_close_series, yf_symbol_to_krx_ticker
from app.services.market_data.yahoo_price import yf_download
from app.utils.circuit_breaker import yahoo_circuit

if TYPE_CHECKING:
    import pandas as pd

logger = structlog.get_logger()


def fetch_yf_close_series(
    symbols: list[str],
    start: date,
    end: date,
) -> dict[str, pd.Series]:
    """지정 기간의 종목별 종가 Series를 반환한다.

    모멘텀 계산(factor_service)·위험 지표·원화 주간 수익률(krw_series)에서 사용.
    Yahoo가 실패/차단된 국내(.KS/.KQ) 심볼은 pykrx로 보완한다.

    `threads=False` 유지 — executor에서 여러 개가 동시에 돌 때 `yf.download`가 호출마다 스레드풀을 더 만들면
    스레드가 곱해져 프로세스가 죽는다.
    """
    import pandas as pd

    if not symbols:
        return {}

    result: dict[str, pd.Series] = {}

    if yahoo_circuit.is_available():
        try:
            raw = yf_download(
                symbols,
                start=start.isoformat(),
                end=end.isoformat(),
                auto_adjust=True,
                progress=False,
                threads=False,
            )
        except Exception as e:
            logger.warning("yf_close_series_failed", symbols=symbols[:5], error=str(e))
            yahoo_circuit.record_failure()
            raw = None

        if raw is not None and not raw.empty:
            yahoo_circuit.record_success()
            close: pd.DataFrame | None
            if isinstance(raw.columns, pd.MultiIndex):
                close = raw.get("Close")
            else:
                close = raw if isinstance(raw, pd.DataFrame) else raw.to_frame(name=symbols[0])

            if close is not None:
                for sym in symbols:
                    if sym in close.columns:
                        series = close[sym].dropna()
                        if not series.empty:
                            result[sym] = series
        elif raw is not None:
            yahoo_circuit.record_failure()

    missing = [sym for sym in symbols if sym not in result]
    for sym in missing:
        ticker = yf_symbol_to_krx_ticker(sym)
        if ticker is None:
            continue
        series = sync_pykrx_close_series(ticker, start, end)
        if series is not None:
            result[sym] = series
    return result


def fetch_yf_info(
    symbols: list[str],
    max_workers: int = 5,
) -> dict[str, dict]:
    """ThreadPoolExecutor로 yfinance .info를 병렬 조회한다.

    factor_service P/E·P/B·시가총액 수집에서 사용.
    """
    import yfinance as yf

    if not symbols or not yahoo_circuit.is_available():
        return {}

    def _fetch_one(sym: str) -> tuple[str, dict]:
        try:
            return sym, yf.Ticker(sym).info or {}
        except Exception as e:
            logger.warning("yf_info_fetch_one_failed", symbol=sym, error=str(e))
            return sym, {}

    info_map: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_fetch_one, sym): sym for sym in symbols}
        for future in as_completed(futures):
            try:
                sym, info = future.result()
                info_map[sym] = info
            except Exception as e:
                logger.warning("yf_info_fetch_failed", error=str(e))

    if any(info_map.values()):
        yahoo_circuit.record_success()
    else:
        yahoo_circuit.record_failure()
    return info_map
