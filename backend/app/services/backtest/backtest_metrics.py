"""백테스팅 순수 계산 함수.

I/O 없는 수학 로직만 포함 — 테스트 시 외부 의존성 불필요.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from app.schemas.backtest import PortfolioMetrics, SeriesData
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
) -> tuple[SeriesData, PortfolioMetrics]:
    """holdings의 Buy & Hold 수익률 시리즈 계산.

    종목별 몫(비중 × 100)은 그 종목의 첫 가격일까지 **현금(수익 0)**으로 두었다가 그날 가격으로 산다.
    예전엔 종목마다 첫 가격일을 기준가 1.0으로 잡고 가격이 있는 종목끼리 비중을 다시 나눠, 기간 중간에 상장한
    종목이 들어오는 날 이미 오른 종목의 몫이 줄어 가짜 낙폭이 생겼다(예: A +50% 뒤 B 상장 → 150에서 125, plans/212 C1).
    시작일 모든 종목에 가격이 있으면 결과는 예전과 같다. 가격을 하나도 못 받은 종목은 빼고 남은 비중으로 나눈다.
    """
    weight_map: dict[str, float] = {}
    for h in holdings:
        sym = _to_yf_symbol(h["ticker"], h["market"])
        weight_map[sym] = weight_map.get(sym, 0.0) + h["weight"] / 100.0

    price_by_sym: dict[str, dict[str, float]] = {
        sym: dict(price_data[sym]) for sym in weight_map if sym in price_data and price_data[sym]
    }
    priced_weight = sum(w for sym, w in weight_map.items() if sym in price_by_sym)
    if priced_weight <= 0:
        empty_vals: list[float] = [100.0] * len(dates)
        metrics = compute_metrics(name, empty_vals)
        return SeriesData(name=name, values=empty_vals), metrics

    # 종목별 처음 배정된 금액(합 100) — 사기 전엔 이 금액이 그대로 현금으로 남는다
    cash: dict[str, float] = {sym: weight_map[sym] / priced_weight * 100 for sym in price_by_sym}
    units: dict[str, float] = {}
    # 한쪽 시장만 쉬는 날(추석·미국 공휴일)에는 그 종목 가격이 없다 — 직전 가격을 이월한다(plans/116 A3)
    last_price: dict[str, float] = {}
    values: list[float] = []
    for d in dates:
        portfolio_val = 0.0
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
