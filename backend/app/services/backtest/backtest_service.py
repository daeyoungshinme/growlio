"""백테스팅 서비스.

Buy & Hold 전략으로 가상 포트폴리오의 과거 수익률을 시뮬레이션한다.
- yfinance 히스토리컬 가격 사용
- 벤치마크: S&P500 (SPY)
- 전부 **원화 기준** — 미국 종목·SPY는 그날 환율을 곱한다. 목표의 현금 몫은 수익 0으로 남기고 부동산은 뺀다
- 현재 보유 비중 그대로: 최신 AssetSnapshot positions 비중(합산 제외 계좌 제외)을 시작일부터 보유했다고 가정.
  예수금은 비교하는 목표에 현금 항목이 있을 때만 현금 몫으로 넣는다 — 한쪽만 현금을 들면 비교가 안 된다

순수 계산 함수는 backtest_metrics.py 참고.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.constants import POSITION_STOCK_ASSET_TYPES, is_non_tradable, is_real_estate
from app.core.database import release_read_connection
from app.enums import AssetType
from app.models.asset import AssetAccount, AssetSnapshot, Position
from app.models.portfolio import Portfolio
from app.schemas.backtest import (
    BacktestResult,
    BacktestRunRequest,
    LateListedSymbol,
    PortfolioMetrics,
    SeriesData,
)
from app.services.backtest.backtest_metrics import (
    compute_portfolio_series,
    convert_prices_to_krw,
    late_listed_symbols,
    reference_dates,
)
from app.services.market_data.fx_official import ensure_official_fx
from app.services.market_data.krw_series import USDKRW_SYMBOL, is_usd_symbol
from app.services.market_data.price_sync_sources import sync_pykrx_close_series, yf_symbol_to_krx_ticker
from app.services.market_data.yahoo_price import run_yf_bounded, yf_download
from app.services.market_data.yahoo_price import to_yf_symbol as _to_yf_symbol
from app.utils.circuit_breaker import yahoo_circuit

logger = structlog.get_logger()

REAL_PORTFOLIO_SERIES_NAME = "현재 보유 비중 그대로"


# ── yfinance 히스토리컬 다운로드 (동기) ──────────────────────


def _sync_download_history(
    symbols: list[str],
    start: date,
    end: date,
    reinvest_dividends: bool = True,
    approximated: set[str] | None = None,
) -> dict[str, list[tuple[str, float]]]:
    """symbol → [(date_str, price), ...] 반환. 동기 함수.

    Yahoo가 실패/차단된 국내(.KS/.KQ) 심볼은 pykrx로 보완한다
    (배당 재투자 조정은 미반영 — Yahoo 완전 차단 시의 근사치). `approximated`를 넘기면
    pykrx로 채운 심볼을 담는다(배당 재투자를 요청했을 때만 — 끈 요청은 원래 종가 기준이다).
    """
    import pandas as pd

    if not symbols:
        return {}

    result: dict[str, list[tuple[str, float]]] = {}

    if yahoo_circuit.is_available():
        try:
            raw = yf_download(
                symbols,
                start=start.isoformat(),
                end=end.isoformat(),
                auto_adjust=reinvest_dividends,
                progress=False,
                threads=False,
            )
        except Exception as e:
            logger.warning("yfinance_download_failed", symbols=symbols, error=str(e))
            yahoo_circuit.record_failure()
            raw = None

        close = None
        if raw is not None:
            close = raw.get("Close") if isinstance(raw.columns, pd.MultiIndex) else raw
            if close is None or close.empty:
                yahoo_circuit.record_failure()
                close = None
            else:
                yahoo_circuit.record_success()
                if not isinstance(close, pd.DataFrame):
                    close = close.to_frame(name=symbols[0])

        if close is not None:
            for sym in symbols:
                if sym not in close.columns:
                    continue
                series = close[sym].dropna()
                if series.empty:
                    continue
                result[sym] = [(idx.strftime("%Y-%m-%d"), float(val)) for idx, val in series.items() if val > 0]

    for sym in symbols:
        if sym in result:
            continue
        rows = _pykrx_rows(sym, start, end)
        if not rows:
            continue
        result[sym] = rows
        if approximated is not None and reinvest_dividends:
            approximated.add(sym)

    return result


def _pykrx_rows(sym: str, start: date, end: date) -> list[tuple[str, float]]:
    """국내 심볼의 pykrx 종가(배당 미조정). 국내가 아니거나 못 받으면 빈 목록."""
    ticker = yf_symbol_to_krx_ticker(sym)
    if ticker is None:
        return []
    series = sync_pykrx_close_series(ticker, start, end)
    if series is None:
        return []
    return [(idx.strftime("%Y-%m-%d"), float(val)) for idx, val in series.items() if val > 0]


# ── 실제 보유 포트폴리오 holdings 조회 ──────────────────────────


async def _get_real_portfolio_holdings(
    user_id: uuid.UUID,
    db: AsyncSession,
    asset_types: list[str] | None = None,
    include_cash: bool = False,
) -> list[dict] | None:
    """최신 AssetSnapshot의 positions로부터 실제 보유 종목 비중을 계산.

    반환: [{ticker, market, weight}, ...]. `include_cash`면 예수금·현금성 계좌 잔액을 `CASH` 항목으로 넣는다
    (진단과 같은 기준 — 총액에서 종목 평가액과 부동산 계좌를 뺀 나머지).
    스냅샷이 없거나 포지션이 비어 있으면 None 반환.
    """
    latest_sub = (
        select(
            AssetSnapshot.account_id,
            func.max(AssetSnapshot.snapshot_date).label("max_date"),
        )
        .join(AssetAccount, AssetSnapshot.account_id == AssetAccount.id)
        .where(
            AssetSnapshot.user_id == user_id,
            AssetAccount.is_active == True,
            AssetAccount.include_in_total == True,
            *([AssetAccount.asset_type.in_(asset_types)] if asset_types else []),
        )
        .group_by(AssetSnapshot.account_id)
        .subquery()
    )

    snap_rows = await db.execute(
        select(AssetSnapshot.id).join(
            latest_sub,
            (AssetSnapshot.account_id == latest_sub.c.account_id)
            & (AssetSnapshot.snapshot_date == latest_sub.c.max_date),
        )
    )
    snap_ids = [row[0] for row in snap_rows.all()]

    if not snap_ids:
        return None

    pos_rows = await db.execute(select(Position).where(Position.snapshot_id.in_(snap_ids)))
    all_positions = pos_rows.scalars().all()

    if not all_positions:
        return None

    ticker_map: dict[tuple[str, str], float] = {}
    for p in all_positions:
        ticker = p.ticker
        market = p.market
        if not ticker or not market:
            continue
        if is_non_tradable(ticker, market):
            continue
        value_krw = float(p.value_krw or 0) or (float(p.current_price or 0) * float(p.qty or 0))
        if value_krw and value_krw > 0:
            key = (ticker, market)
            ticker_map[key] = ticker_map.get(key, 0.0) + value_krw

    if not ticker_map:
        return None

    if include_cash:
        total_amount = await db.scalar(
            select(func.sum(AssetSnapshot.amount_krw))
            .join(AssetAccount, AssetSnapshot.account_id == AssetAccount.id)
            .where(AssetSnapshot.id.in_(snap_ids), AssetAccount.asset_type != AssetType.REAL_ESTATE)
        )
        cash_krw = float(total_amount or 0) - sum(ticker_map.values())
        if cash_krw > 0:
            ticker_map[("CASH", "KRW")] = cash_krw

    total_krw = sum(ticker_map.values())
    if total_krw <= 0:
        return None

    return [
        {"ticker": ticker, "market": market, "weight": round(value / total_krw * 100, 4)}
        for (ticker, market), value in ticker_map.items()
    ]


# ── 메인 백테스팅 실행 ─────────────────────────────────────


async def _download_price_data(
    portfolios: list[Portfolio],
    req: BacktestRunRequest,
    real_holdings: list[dict] | None,
    approximated: set[str] | None = None,
) -> dict[str, list[tuple[str, float]]]:
    """모든 포트폴리오 심볼과 실제 보유 종목의 가격 데이터를 yfinance로 다운로드한다."""
    all_symbols: list[str] = []
    for p in portfolios:
        for h in p.items:
            if is_non_tradable(h.ticker, h.market):
                continue
            sym = _to_yf_symbol(h.ticker, h.market)
            if sym not in all_symbols:
                all_symbols.append(sym)
    if req.include_spy and "SPY" not in all_symbols:
        all_symbols.append("SPY")

    if real_holdings:
        for rh in real_holdings:
            if is_non_tradable(rh["ticker"], rh["market"]):
                continue
            sym = _to_yf_symbol(rh["ticker"], rh["market"])
            if sym not in all_symbols:
                all_symbols.append(sym)

    if any(is_usd_symbol(sym) for sym in all_symbols):
        all_symbols.append(USDKRW_SYMBOL)

    return await run_yf_bounded(
        _sync_download_history, all_symbols, req.start_date, req.end_date, req.reinvest_dividends, approximated
    )


def _build_date_axis(price_data: dict[str, list[tuple[str, float]]], req: BacktestRunRequest) -> list[str]:
    """공통 날짜 축. 가격을 하나도 못 받았으면 평일 달력으로 채운다."""
    if dates := reference_dates(price_data):
        return dates

    cur = req.start_date
    calendar: list[str] = []
    while cur <= req.end_date:
        if cur.weekday() < 5:
            calendar.append(cur.isoformat())
        cur += timedelta(days=1)
    return calendar


def _is_cash_item(ticker: str, market: str) -> bool:
    return is_non_tradable(ticker, market) and not is_real_estate(ticker, market)


def _targets_cash(portfolios: list[Portfolio]) -> bool:
    return any(_is_cash_item(h.ticker, h.market) and float(h.weight) > 0 for p in portfolios for h in p.items)


def _simulate(
    name: str, items: list[dict], price_data: dict[str, list[tuple[str, float]]], dates: list[str]
) -> tuple[SeriesData, PortfolioMetrics]:
    """현금 항목은 수익 0인 몫으로 떼고, 부동산은 뺀 나머지 종목으로 시리즈를 만든다."""
    investable = [h for h in items if not is_non_tradable(h["ticker"], h["market"])]
    cash_weight = sum(h["weight"] for h in items if _is_cash_item(h["ticker"], h["market"]))
    return compute_portfolio_series(name, investable, price_data, dates, cash_weight)


def _compute_performance_metrics(
    portfolios: list[Portfolio],
    price_data: dict[str, list[tuple[str, float]]],
    dates: list[str],
    req: BacktestRunRequest,
    real_holdings: list[dict] | None,
) -> tuple[list[SeriesData], list[PortfolioMetrics]]:
    """포트폴리오별 시리즈·메트릭, SPY 벤치마크, 현재 보유 비중 시리즈를 계산한다."""
    all_series: list[SeriesData] = []
    all_metrics: list[PortfolioMetrics] = []

    # 각 포트폴리오 시리즈
    for p in portfolios:
        items = [{"ticker": h.ticker, "market": h.market, "weight": float(h.weight)} for h in p.items]
        s, m = _simulate(p.name, items, price_data, dates)
        all_series.append(s)
        all_metrics.append(m)

    # S&P500 시리즈
    if req.include_spy and "SPY" in price_data:
        spy = [{"ticker": "SPY", "market": "NYSE", "weight": 100.0}]
        spy_series, spy_metrics = compute_portfolio_series("S&P 500", spy, price_data, dates)
        all_series.append(spy_series)
        all_metrics.append(spy_metrics)

    # 현재 보유 비중 그대로 — 최신 스냅샷 positions 비중을 시작일부터 들고 있었다고 가정
    if req.include_real_portfolio and real_holdings:
        s, m = _simulate(REAL_PORTFOLIO_SERIES_NAME, real_holdings, price_data, dates)
        all_series.append(s)
        all_metrics.append(m)

    return all_series, all_metrics


async def run_backtest(
    user_id: uuid.UUID,
    req: BacktestRunRequest,
    db: AsyncSession,
) -> BacktestResult:
    # 1. 포트폴리오 설정 로드
    port_rows = await db.execute(
        select(Portfolio)
        .options(selectinload(Portfolio.items))
        .where(
            Portfolio.user_id == user_id,
            Portfolio.id.in_(req.portfolio_ids),
        )
    )
    portfolios: list[Portfolio] = list(port_rows.scalars().all())

    # 2. 현재 보유 종목 비중 조회
    real_asset_types: list[str] | None = None
    if portfolios and all(p.base_type == "STOCK_ONLY" for p in portfolios):
        real_asset_types = sorted(POSITION_STOCK_ASSET_TYPES)

    real_holdings: list[dict] | None = None
    if req.include_real_portfolio:
        real_holdings = await _get_real_portfolio_holdings(
            user_id, db, asset_types=real_asset_types, include_cash=_targets_cash(portfolios)
        )

    # 3. yfinance 히스토리컬 일괄 다운로드(수 초~수십 초) — 그동안 커넥션을 쥐지 않는다
    approximated: set[str] = set()
    await release_read_connection(db)
    await ensure_official_fx()
    price_data, fx_start = convert_prices_to_krw(
        await _download_price_data(portfolios, req, real_holdings, approximated)
    )

    # 4. 공통 날짜 축 구성
    dates = _build_date_axis(price_data, req)

    if not dates:
        return BacktestResult(dates=[], series=[], metrics=[])

    # 5–7. 시리즈 및 성능 메트릭 계산
    all_series, all_metrics = _compute_performance_metrics(portfolios, price_data, dates, req, real_holdings)

    holdings = _all_investable_holdings(portfolios, real_holdings if req.include_real_portfolio else None)
    return BacktestResult(
        dates=dates,
        series=all_series,
        metrics=all_metrics,
        fx_start_date=fx_start,
        excluded_items=sorted({h.name for p in portfolios for h in p.items if is_real_estate(h.ticker, h.market)}),
        **_data_quality_notes(holdings, price_data, dates, approximated),
    )


def _all_investable_holdings(portfolios: list[Portfolio], real_holdings: list[dict] | None) -> list[dict]:
    holdings = [
        {"ticker": h.ticker, "market": h.market}
        for p in portfolios
        for h in p.items
        if not is_non_tradable(h.ticker, h.market)
    ]
    holdings.extend(
        {"ticker": h["ticker"], "market": h["market"]}
        for h in real_holdings or []
        if not is_non_tradable(h["ticker"], h["market"])
    )
    return holdings


def _data_quality_notes(
    holdings: list[dict],
    price_data: dict[str, list[tuple[str, float]]],
    dates: list[str],
    approximated: set[str],
) -> dict:
    """화면 안내용 — 중간 상장·가격 없음·pykrx 근사 종목(티커 기준, 중복 제거)."""
    seen: set[str] = set()
    unique: list[dict] = []
    for h in holdings:
        if h["ticker"] not in seen:
            seen.add(h["ticker"])
            unique.append(h)

    missing: list[str] = []
    approx: list[str] = []
    for h in unique:
        sym = _to_yf_symbol(h["ticker"], h["market"])
        if not price_data.get(sym):
            missing.append(h["ticker"])
        elif sym in approximated:
            approx.append(h["ticker"])
    late = [
        LateListedSymbol(symbol=ticker, first_date=first)
        for ticker, first in late_listed_symbols(unique, price_data, dates)
    ]
    return {"late_listed": late, "missing_symbols": missing, "approximated_symbols": approx}
