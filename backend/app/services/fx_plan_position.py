"""환율 위치(1년·장기 백분위·급등락)와 분할 환전 구간 — 순수 계산(plans/96·253). 진입점은 `fx_plan_service`."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal

MIN_OBSERVATIONS = 60

_TRADING_DAYS_PER_MONTH = 21
_TARGET_RATE_STEP = 10
_TARGET_SIGMA_MULTIPLIERS = (0.5, 1.0)

FxZone = Literal["CHEAP", "NEUTRAL", "EXPENSIVE"]
# 환전 판정(plans/253) — GOOD = 지금 환전 괜찮음, PARTIAL = 나눠서 일부만, WAIT = 급하지 않으면 기다려 보기
FxVerdictLevel = Literal["GOOD", "PARTIAL", "WAIT"]
_LEVELS: tuple[FxVerdictLevel, ...] = ("GOOD", "PARTIAL", "WAIT")
ZONE_LEVEL: dict[FxZone, FxVerdictLevel] = {"CHEAP": "GOOD", "NEUTRAL": "PARTIAL", "EXPENSIVE": "WAIT"}
_NOW_SHARE_BY_LEVEL: dict[FxVerdictLevel, float] = {"GOOD": 0.5, "PARTIAL": 0.34, "WAIT": 0.2}
# 위치 가중치 — 1년만 보면 몇 년째 높은 환율도 "중간"이 된다. 장기 값이 없으면 남은 가중치로 다시 나눈다
_PERCENTILE_WEIGHTS = (0.4, 0.3, 0.3)  # 1년·3년·5년
_LONG_WINDOW_YEARS = (3, 5)
# 장기 창의 시작 근처(이 일수 안)부터 기록이 있어야 그 창의 백분위를 낸다 — 짧은 기록을 "5년"이라 부르지 않게
_LONG_WINDOW_START_SLACK_DAYS = 45
_LONG_MIN_OBS_PER_YEAR = 200
# 20일선에서 1개월 σ만큼 벗어나면 급등·급락으로 보고 판정을 한 단계 옮긴다
MOMENTUM_Z = 1.0


@dataclass(frozen=True)
class FxPosition:
    rate: float
    low_1y: float
    high_1y: float
    percentile_1y: float
    ma20: float
    ma60: float
    deviation_ma20_pct: float
    deviation_ma60_pct: float
    sigma_1m: float
    range_1m_low: float
    range_1m_high: float
    zone: FxZone  # 1년 백분위만으로 나눈 구간(배지용)
    percentile_3y: float | None = None  # 연준 공표 환율 기준 — 기록이 없으면 None
    percentile_5y: float | None = None
    momentum_z: float = 0.0  # (현재 − 20일선) / 1개월 σ
    level: FxVerdictLevel | None = None  # 판정(위치 + 급등락) — "지금" 구간 비중을 정한다. None이면 zone으로


@dataclass(frozen=True)
class FxTranche:
    label: str
    target_rate: float | None
    usd: float
    krw_estimate: float


def fx_zone(percentile: float) -> FxZone:
    if percentile < 33:
        return "CHEAP"
    if percentile > 67:
        return "EXPENSIVE"
    return "NEUTRAL"


def compute_fx_position(closes: list[float], live_rate: float) -> FxPosition | None:
    """1년 종가와 현재 환율로 위치(백분위)·이동평균 이격도·1개월 ±1σ 범위를 계산한다. 관측치 부족이면 None."""
    closes = [c for c in closes if c > 0 and math.isfinite(c)]
    if len(closes) < MIN_OBSERVATIONS or live_rate <= 0:
        return None

    percentile = sum(1 for c in closes if c < live_rate) / len(closes) * 100
    ma20 = sum(closes[-20:]) / 20
    ma60 = sum(closes[-60:]) / 60
    log_returns = [math.log(b / a) for a, b in zip(closes, closes[1:], strict=False)]
    mean = sum(log_returns) / len(log_returns)
    daily_sd = math.sqrt(sum((r - mean) ** 2 for r in log_returns) / (len(log_returns) - 1))
    sigma_1m = daily_sd * math.sqrt(_TRADING_DAYS_PER_MONTH) * live_rate
    momentum_z = (live_rate - ma20) / sigma_1m if sigma_1m > 0 else 0.0

    return FxPosition(
        rate=round(live_rate, 2),
        low_1y=round(min(closes), 2),
        high_1y=round(max(closes), 2),
        percentile_1y=round(percentile, 1),
        ma20=round(ma20, 2),
        ma60=round(ma60, 2),
        deviation_ma20_pct=round((live_rate - ma20) / ma20 * 100, 2),
        deviation_ma60_pct=round((live_rate - ma60) / ma60 * 100, 2),
        sigma_1m=round(sigma_1m, 2),
        range_1m_low=round(live_rate - sigma_1m, 2),
        range_1m_high=round(live_rate + sigma_1m, 2),
        zone=fx_zone(percentile),
        momentum_z=round(momentum_z, 2),
        level=verdict_level(percentile, None, None, momentum_z),
    )


def weighted_percentile(p1y: float, p3y: float | None, p5y: float | None) -> float:
    """1년·3년·5년 백분위의 가중 평균 — 없는 장기 값은 빼고 남은 가중치로 다시 나눈다."""
    pairs = [(p, w) for p, w in zip((p1y, p3y, p5y), _PERCENTILE_WEIGHTS, strict=True) if p is not None]
    return sum(p * w for p, w in pairs) / sum(w for _, w in pairs)


def verdict_level(p1y: float, p3y: float | None, p5y: float | None, momentum_z: float) -> FxVerdictLevel:
    """가중 백분위로 33/67 경계를 나누고, 급등(z ≥ 1)이면 기다리는 쪽, 급락(z ≤ −1)이면 환전 쪽으로 한 단계."""
    index = _LEVELS.index(ZONE_LEVEL[fx_zone(weighted_percentile(p1y, p3y, p5y))])
    if momentum_z >= MOMENTUM_Z:
        index = min(index + 1, len(_LEVELS) - 1)
    elif momentum_z <= -MOMENTUM_Z:
        index = max(index - 1, 0)
    return _LEVELS[index]


def compute_long_percentiles(rows: list[tuple[str, float]], live_rate: float, today: date) -> dict[int, float | None]:
    """{3: 3년 백분위, 5: 5년 백분위} — `rows`는 날짜순 [(YYYY-MM-DD, 환율)]. 기록이 창을 다 덮지 못하면 None."""
    result: dict[int, float | None] = {}
    for years in _LONG_WINDOW_YEARS:
        start = today - timedelta(days=365 * years)
        window = [r for d, r in rows if d >= start.isoformat() and r > 0 and math.isfinite(r)]
        first = next((d for d, _ in rows if d >= start.isoformat()), None)
        covered = first is not None and first <= (start + timedelta(days=_LONG_WINDOW_START_SLACK_DAYS)).isoformat()
        if live_rate <= 0 or not covered or len(window) < _LONG_MIN_OBS_PER_YEAR * years:
            result[years] = None
            continue
        result[years] = round(sum(1 for r in window if r < live_rate) / len(window) * 100, 1)
    return result


def with_long_percentiles(position: FxPosition, rows: list[tuple[str, float]], today: date) -> FxPosition:
    """장기 백분위를 붙이고 판정 단계를 다시 낸다. 기록이 없으면 1년 기준 판정 그대로."""
    long = compute_long_percentiles(rows, position.rate, today)
    p3y, p5y = long.get(3), long.get(5)
    if p3y is None and p5y is None:
        return position
    return replace(
        position,
        percentile_3y=p3y,
        percentile_5y=p5y,
        level=verdict_level(position.percentile_1y, p3y, p5y, position.momentum_z),
    )


def compute_fx_plan(
    position: FxPosition | None, need_usd: float, live_rate: float, urgent_usd: float = 0.0
) -> list[FxTranche]:
    """필요 달러를 "지금" + 목표 환율 2구간으로 나눈다. 위치를 모르면 전액을 적립일 환전 1구간으로 둔다.

    "지금" 비중은 판정 단계(`position.level`, plans/253)를 따른다 — GOOD 50% / PARTIAL 34% / WAIT 20%.
    `urgent_usd`: 지금 바로 환전해야 하는 금액(환전 대기 중인 적립 매수의 부족분 plans/121 B, 임박한 정액 적립의
    달러 부족분 plans/253) — "지금" 구간을 최소 이만큼으로 늘린다(필요 달러를 넘지 않게).
    """
    if need_usd <= 0:
        return []
    urgent = min(max(urgent_usd, 0.0), need_usd)
    if position is None:
        if urgent <= 0:
            return [FxTranche("적립일에 환전", None, round(need_usd, 2), round(need_usd * live_rate))]
        tranches = [FxTranche("지금", None, round(urgent, 2), round(urgent * live_rate))]
        rest = need_usd - urgent
        if rest > 0.005:
            tranches.append(FxTranche("적립일에 환전", None, round(rest, 2), round(rest * live_rate)))
        return tranches

    level = position.level or ZONE_LEVEL[position.zone]
    now_usd = max(need_usd * _NOW_SHARE_BY_LEVEL[level], urgent)
    rest_each = (need_usd - now_usd) / len(_TARGET_SIGMA_MULTIPLIERS)
    tranches = [FxTranche("지금", None, round(now_usd, 2), round(now_usd * live_rate))]
    if rest_each <= 0.005:
        return tranches
    # σ가 작으면 0.5σ·1σ 목표가 10원 내림 후 같아진다 — 같은 목표는 한 구간으로 합친다(plans/97 B1).
    # 목표는 현재 환율보다 최소 한 단계 아래(이미 닿은 값으로 알림을 걸지 않게).
    ceiling = math.ceil(live_rate / _TARGET_RATE_STEP) * _TARGET_RATE_STEP - _TARGET_RATE_STEP
    usd_by_target: dict[int, float] = {}
    for mult in _TARGET_SIGMA_MULTIPLIERS:
        target = math.floor((live_rate - position.sigma_1m * mult) / _TARGET_RATE_STEP) * _TARGET_RATE_STEP
        target = min(target, ceiling)
        usd_by_target[target] = usd_by_target.get(target, 0.0) + rest_each

    for target, usd in usd_by_target.items():
        tranches.append(FxTranche(f"{target:,.0f}원 이하", float(target), round(usd, 2), round(usd * target)))
    return tranches
