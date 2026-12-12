"""백테스팅 순수 계산 함수.

I/O 없는 수학 로직만 포함 — 테스트 시 외부 의존성 불필요.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Sequence

from app.exceptions import ServiceUnavailableError
from app.schemas.backtest import PortfolioMetrics, SeriesData
from app.services.market_data.fx_official import merge_official_rows
from app.services.market_data.krw_series import USDKRW_SYMBOL, is_usd_symbol
from app.services.market_data.yahoo_price import to_yf_symbol as _to_yf_symbol

_TRADING_DAYS_PER_YEAR = 252


def compute_metrics(
    name: str,
    values: list[float],
    risk_free_daily: Sequence[float] | None = None,
) -> PortfolioMetrics:
    """수익률 시리즈로 주요 지표(CAGR, MDD, Sharpe, Sortino) 계산.

    `risk_free_daily`(일별 무위험 수익률, `values[1:]`과 같은 길이)를 주면 샤프·소르티노를 초과수익으로 낸다.
    없으면 무위험 0 — 같은 화면에서 비교하는 시리즈끼리는 같은 기준을 넘겨야 한다.
    """
    if len(values) < 2:
        return PortfolioMetrics(
            name=name,
            total_return_pct=0,
            cagr_pct=0,
            mdd_pct=0,
            sharpe_ratio=0,
            volatility_pct=0,
            sortino_ratio=0,
        )

    total_return = (values[-1] / 100.0 - 1) * 100
    years = len(values) / _TRADING_DAYS_PER_YEAR
    cagr = ((values[-1] / 100.0) ** (1 / years) - 1) * 100 if years > 0 else 0

    peak = values[0]
    max_dd = 0.0
    for v in values:
        if v > peak:
            peak = v
        dd = (peak - v) / peak * 100 if peak > 0 else 0
        if dd > max_dd:
            max_dd = dd

    daily_rets = [(values[i] - values[i - 1]) / values[i - 1] for i in range(1, len(values))]
    if risk_free_daily is not None:
        if len(risk_free_daily) != len(daily_rets):
            raise ValueError("risk_free_daily 길이는 values보다 1 짧아야 합니다.")
        excess_rets = [r - rf for r, rf in zip(daily_rets, risk_free_daily, strict=True)]
    else:
        excess_rets = daily_rets
    n = len(daily_rets)
    if n < 2:
        return PortfolioMetrics(
            name=name,
            total_return_pct=round(total_return, 2),
            cagr_pct=round(cagr, 2),
            mdd_pct=round(max_dd, 2),
            sharpe_ratio=0,
            volatility_pct=0,
            sortino_ratio=0,
        )

    mean_r = sum(daily_rets) / n
    variance = sum((r - mean_r) ** 2 for r in daily_rets) / (n - 1)
    std_r = math.sqrt(variance) if variance > 0 else 0
    mean_excess = sum(excess_rets) / n
    ex_var = sum((r - mean_excess) ** 2 for r in excess_rets) / (n - 1)
    ex_std = math.sqrt(ex_var) if ex_var > 0 else 0

    sharpe = (mean_excess / ex_std * math.sqrt(_TRADING_DAYS_PER_YEAR)) if ex_std > 0 else 0
    volatility_pct = std_r * math.sqrt(_TRADING_DAYS_PER_YEAR) * 100

    downside_rets = [r for r in excess_rets if r < 0]
    if len(downside_rets) >= 2:
        ds_mean = sum(downside_rets) / len(downside_rets)
        ds_var = sum((r - ds_mean) ** 2 for r in downside_rets) / (len(downside_rets) - 1)
        ds_std = math.sqrt(ds_var) if ds_var > 0 else 0
        sortino = (mean_excess / ds_std * math.sqrt(_TRADING_DAYS_PER_YEAR)) if ds_std > 0 else 0
    else:
        sortino = 0.0

    return PortfolioMetrics(
        name=name,
        total_return_pct=round(total_return, 2),
        cagr_pct=round(cagr, 2),
        mdd_pct=round(max_dd, 2),
        sharpe_ratio=round(sharpe, 3),
        volatility_pct=round(volatility_pct, 2),
        sortino_ratio=round(sortino, 3),
    )


def compute_portfolio_series(
    name: str,
    holdings: list[dict],
    price_data: dict[str, list[tuple[str, float]]],
    dates: list[str],
    cash_weight: float = 0.0,
) -> tuple[SeriesData, PortfolioMetrics]:
    """holdings의 Buy & Hold 수익률 시리즈 계산.

    종목별 몫(비중 × 100)은 그 종목의 첫 가격일까지 **현금(수익 0)**으로 두었다가 그날 가격으로 산다.
    예전엔 종목마다 첫 가격일을 기준가 1.0으로 잡고 가격이 있는 종목끼리 비중을 다시 나눠, 기간 중간에 상장한
    종목이 들어오는 날 이미 오른 종목의 몫이 줄어 가짜 낙폭이 생겼다(예: A +50% 뒤 B 상장 → 150에서 125, plans/212 C1).
    시작일 모든 종목에 가격이 있으면 결과는 예전과 같다. 가격을 하나도 못 받은 종목은 빼고 남은 비중으로 나눈다.
    `cash_weight`(%)는 목표의 현금 몫 — 끝까지 수익 0으로 남긴다(빼고 나누면 현금 60% 목표가 주식 100%와 같아진다).
    """
    weight_map: dict[str, float] = {}
    for h in holdings:
        sym = _to_yf_symbol(h["ticker"], h["market"])
        weight_map[sym] = weight_map.get(sym, 0.0) + h["weight"] / 100.0

    price_by_sym: dict[str, dict[str, float]] = {
        sym: dict(price_data[sym]) for sym in weight_map if sym in price_data and price_data[sym]
    }
    cash_share = max(cash_weight, 0.0) / 100.0
    priced_weight = sum(w for sym, w in weight_map.items() if sym in price_by_sym)
    total_weight = priced_weight + cash_share
    if priced_weight <= 0:
        empty_vals: list[float] = [100.0] * len(dates)
        metrics = compute_metrics(name, empty_vals)
        return SeriesData(name=name, values=empty_vals), metrics

    # 종목별 처음 배정된 금액(합 100) — 사기 전엔 이 금액이 그대로 현금으로 남는다
    cash: dict[str, float] = {sym: weight_map[sym] / total_weight * 100 for sym in price_by_sym}
    units: dict[str, float] = {}
    # 한쪽 시장만 쉬는 날(추석·미국 공휴일)에는 그 종목 가격이 없다 — 직전 가격을 이월한다(plans/116 A3)
    last_price: dict[str, float] = {}
    values: list[float] = []
    for d in dates:
        portfolio_val = cash_share / total_weight * 100
        for sym, prices in price_by_sym.items():
            price_today = prices.get(d)
            if price_today and price_today > 0:
                last_price[sym] = price_today
                if sym not in units:
                    units[sym] = cash[sym] / price_today
            portfolio_val += units[sym] * last_price[sym] if sym in units else cash[sym]
        values.append(round(portfolio_val, 4))

    metrics = compute_metrics(name, values)
    return SeriesData(name=name, values=values), metrics


def convert_prices_to_krw(
    price_data: dict[str, list[tuple[str, float]]], grace_days: int = 7
) -> tuple[dict[str, list[tuple[str, float]]], str | None]:
    """달러 종목 종가에 그날(없으면 직전) 환율을 곱해 원화로 맞춘다 — 안 하면 국내 종목(원화)과 섞여 비교된다.

    환율은 연준 공표값(1990~) + 최근 며칠 Yahoo다(`fx_official`). 공표값을 못 받아 Yahoo(2003-12~)만 있으면 그보다 앞선
    구간은 원화로 못 바꾼다. 달러 종목만 잘라내면 그 종목이 늦게
    상장한 것처럼 현금으로 계산되므로 **전 종목을** 환율 시작일부터로 자른다. 시작 직후 며칠(`grace_days`)의 빈칸은
    휴장일 차이라 첫 환율을 쓴다.

    Returns: (환율을 뺀 원화 가격, 환율 때문에 기간을 잘랐으면 그 시작일)
    """
    from datetime import date as _date

    fx_rows = merge_official_rows(price_data.get(USDKRW_SYMBOL) or [])
    prices = {s: rows for s, rows in price_data.items() if s != USDKRW_SYMBOL}
    usd = {s for s in prices if is_usd_symbol(s) and prices[s]}
    if not usd:
        return prices, None
    if not fx_rows:
        raise ServiceUnavailableError("환율을 가져오지 못해 원화 기준으로 계산할 수 없어요. 잠시 후 다시 시도해주세요.")

    fx_start = fx_rows[0][0]
    earliest = min(prices[s][0][0] for s in usd)
    clipped = (_date.fromisoformat(fx_start) - _date.fromisoformat(earliest)).days > grace_days
    if clipped:
        prices = {s: [(d, p) for d, p in rows if d >= fx_start] for s, rows in prices.items()}

    fx_dates = [d for d, _ in fx_rows]
    for sym in usd:
        prices[sym] = [(d, p * fx_rows[max(bisect_right(fx_dates, d) - 1, 0)][1]) for d, p in prices[sym]]
    return prices, fx_start if clipped else None


def reference_dates(price_data: dict[str, list[tuple[str, float]]]) -> list[str]:
    """공통 날짜 축 — SPY의 거래일, 없으면 이력이 가장 긴 종목의 거래일.

    아무 종목이나 쓰면 신규 상장 종목이 걸렸을 때 전체 기간이 상장일 이후로 잘린다(plans/215 B3).
    """
    if price_data.get("SPY"):
        return [d for d, _ in price_data["SPY"]]
    longest = max(price_data.values(), key=len, default=[])
    return [d for d, _ in longest]


def late_listed_symbols(
    holdings: list[dict],
    price_data: dict[str, list[tuple[str, float]]],
    dates: list[str],
    grace_days: int = 7,
) -> list[tuple[str, str]]:
    """기간 중간에 가격이 시작된 종목 [(ticker, 첫 가격일)] — 그 전 구간은 현금으로 계산됐다고 알릴 때 쓴다.

    시작일 직후 며칠(`grace_days`)은 휴장일 차이라 빼고, 첫 가격일이 그보다 늦은 종목만 돌려준다.
    """
    if not dates:
        return []
    from datetime import date as _date

    start = _date.fromisoformat(dates[0])
    late: list[tuple[str, str]] = []
    for h in holdings:
        rows = price_data.get(_to_yf_symbol(h["ticker"], h["market"]))
        if not rows:
            continue
        first = min((d for d, p in rows if p > 0), default=None)
        if first and (_date.fromisoformat(first) - start).days > grace_days:
            late.append((h["ticker"], first))
    return late
