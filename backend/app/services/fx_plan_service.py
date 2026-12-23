"""달러 환전 계획 — 환율의 1년 통계적 위치와 해외 적립에 필요한 달러로 분할 환전 구간을 제안한다(plans/96).

- 위치·범위는 예측이 아니라 과거 1년 종가 분포와 변동성으로 계산한 참고치다.
- 현재값은 앱 전역 실시간 캐시(`get_live_or_cached_usd_krw`)를 쓰고, Yahoo 1년 일봉은 통계 계산에만 쓴다.
  실값이 없으면(콜드스타트+Yahoo 장애) 설정 fallback 대신 1년 일봉 마지막 종가로 대체한다 —
  고정 fallback(1300원)이면 "1년 최저" 판정과 그 아래 목표 환율이 나온다(plans/97 A2).
- 계획 자체는 저장하지 않는다. 구간 목표 환율 알림은 `fx_plan_alerts.sync_fx_plan_alerts`가 FX_PLAN 출처로
  맞춘다(plans/121) —
  발동 메일·푸시에 구간 금액이 실리고, 다시 등록하면 옛 목표 알림이 교체된다.
- 판정(plans/253): 1·3·5년 가중 백분위 + 20일선 급등락으로 GOOD/PARTIAL/WAIT를 내고 "지금" 구간 비중도 이것을
  따른다. 대기 매수·7일 안 정액 적립의 달러 부족분은 단계와 별개로 "지금" 환전할 몫이다. 거시(달러인덱스·한미
  금리차)는 근거 목록의 참고 줄일 뿐 단계를 바꾸지 않는다.
"""

from __future__ import annotations

import asyncio
import math
import time
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Literal

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.constants import (
    AUTO_EXECUTABLE_ASSET_TYPES,
    BROKER_API_ASSET_TYPES,
    CASH_EQUIVALENT_MARKET,
    DOMESTIC_MARKETS,
    POSITION_STOCK_ASSET_TYPES,
    uses_krw_overseas_order,
)
from app.core.database import release_read_connection
from app.core.timing import elapsed_ms
from app.exceptions import NotFoundError
from app.models.alert import RebalancingAlert
from app.models.asset import AssetAccount
from app.models.fx_extra_need import FxExtraNeed
from app.models.portfolio import Portfolio
from app.models.rebalancing_plan import RebalancingPlan, RebalancingPlanLeg
from app.models.user import UserSettings
from app.services.accounts._account_queries import active_accounts_stmt
from app.services.dca_cash_shortfall_service import (
    DCA_AUTO_BUY_PRESET,
    buy_market,
    fixed_amount_needs,
    upcoming_run_date,
)
from app.services.market_data.fx_official import ensure_official_fx, merge_official_rows
from app.utils.cache_keys import (
    TTL_FX_MACRO,
    TTL_FX_MACRO_DEGRADED,
    TTL_USD_KRW_HISTORY,
    CacheStoreType,
    fx_macro_key,
    get_cached_json,
    set_cached_json,
    usd_krw_history_key,
)
from app.utils.currency import get_live_or_cached_usd_krw
from app.utils.kst import today_kst

logger = structlog.get_logger()

_FX_SYMBOL = "USDKRW=X"
_MIN_OBSERVATIONS = 60
_TRADING_DAYS_PER_MONTH = 21
_TARGET_RATE_STEP = 10
_TARGET_SIGMA_MULTIPLIERS = (0.5, 1.0)

FxZone = Literal["CHEAP", "NEUTRAL", "EXPENSIVE"]
# 환전 판정(plans/253) — GOOD = 지금 환전 괜찮음, PARTIAL = 나눠서 일부만, WAIT = 급하지 않으면 기다려 보기
FxVerdictLevel = Literal["GOOD", "PARTIAL", "WAIT"]
_LEVELS: tuple[FxVerdictLevel, ...] = ("GOOD", "PARTIAL", "WAIT")
_ZONE_LEVEL: dict[FxZone, FxVerdictLevel] = {"CHEAP": "GOOD", "NEUTRAL": "PARTIAL", "EXPENSIVE": "WAIT"}
_NOW_SHARE_BY_LEVEL: dict[FxVerdictLevel, float] = {"GOOD": 0.5, "PARTIAL": 0.34, "WAIT": 0.2}
# 위치 가중치 — 1년만 보면 몇 년째 높은 환율도 "중간"이 된다. 장기 값이 없으면 남은 가중치로 다시 나눈다
_PERCENTILE_WEIGHTS = (0.4, 0.3, 0.3)  # 1년·3년·5년
_LONG_WINDOW_YEARS = (3, 5)
# 장기 창의 시작 근처(이 일수 안)부터 기록이 있어야 그 창의 백분위를 낸다 — 짧은 기록을 "5년"이라 부르지 않게
_LONG_WINDOW_START_SLACK_DAYS = 45
_LONG_MIN_OBS_PER_YEAR = 200
# 20일선에서 1개월 σ만큼 벗어나면 급등·급락으로 보고 판정을 한 단계 옮긴다
_MOMENTUM_Z = 1.0
_DCA_URGENT_DAYS = 7  # 정액 적립 실행일이 이 안이면 그 회차 달러 부족분을 "지금" 환전으로 본다
_OFFICIAL_FX_WAIT_SECONDS = 4.0  # 공표 환율 첫 로드를 기다리는 한도 — 넘으면 이번엔 1년만으로 판정(로드는 계속)
_MACRO_WAIT_SECONDS = 3.0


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


def _zone(percentile: float) -> FxZone:
    if percentile < 33:
        return "CHEAP"
    if percentile > 67:
        return "EXPENSIVE"
    return "NEUTRAL"


def compute_fx_position(closes: list[float], live_rate: float) -> FxPosition | None:
    """1년 종가와 현재 환율로 위치(백분위)·이동평균 이격도·1개월 ±1σ 범위를 계산한다. 관측치 부족이면 None."""
    closes = [c for c in closes if c > 0 and math.isfinite(c)]
    if len(closes) < _MIN_OBSERVATIONS or live_rate <= 0:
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
        zone=_zone(percentile),
        momentum_z=round(momentum_z, 2),
        level=verdict_level(percentile, None, None, momentum_z),
    )


def weighted_percentile(p1y: float, p3y: float | None, p5y: float | None) -> float:
    """1년·3년·5년 백분위의 가중 평균 — 없는 장기 값은 빼고 남은 가중치로 다시 나눈다."""
    pairs = [(p, w) for p, w in zip((p1y, p3y, p5y), _PERCENTILE_WEIGHTS, strict=True) if p is not None]
    return sum(p * w for p, w in pairs) / sum(w for _, w in pairs)


def verdict_level(p1y: float, p3y: float | None, p5y: float | None, momentum_z: float) -> FxVerdictLevel:
    """가중 백분위로 33/67 경계를 나누고, 급등(z ≥ 1)이면 기다리는 쪽, 급락(z ≤ −1)이면 환전 쪽으로 한 단계."""
    index = _LEVELS.index(_ZONE_LEVEL[_zone(weighted_percentile(p1y, p3y, p5y))])
    if momentum_z >= _MOMENTUM_Z:
        index = min(index + 1, len(_LEVELS) - 1)
    elif momentum_z <= -_MOMENTUM_Z:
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

    level = position.level or _ZONE_LEVEL[position.zone]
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


def _sync_usd_krw_closes() -> list[float]:
    from app.services.market_data.market_data_fetcher import fetch_yf_close_series

    end = today_kst()
    series = fetch_yf_close_series([_FX_SYMBOL], end - timedelta(days=365), end).get(_FX_SYMBOL)
    if series is None:
        return []
    return [float(v) for v in series.tolist()]


async def fetch_usd_krw_closes(cache: CacheStoreType) -> list[float] | None:
    """USD/KRW 1년 일봉 종가(6h 캐시). 관측치가 부족하면 캐시하지 않고 None."""
    key = usd_krw_history_key()
    cached = await get_cached_json(cache, key)
    if isinstance(cached, list) and cached:
        return [float(v) for v in cached]

    from app.services.market_data.yahoo_price import run_yf_bounded

    try:
        closes = await run_yf_bounded(_sync_usd_krw_closes)
    except Exception as e:
        logger.warning("usd_krw_history_fetch_failed", error=str(e))
        return None
    if len(closes) < _MIN_OBSERVATIONS:
        logger.warning("usd_krw_history_insufficient", observations=len(closes))
        return None
    await set_cached_json(cache, key, closes, TTL_USD_KRW_HISTORY)
    return closes


def overseas_weight_pct(portfolio: Portfolio) -> float:
    """포트폴리오 목표 비중 중 실제로 해외 종목을 사는 비중(%). ISA·연금의 국내 대체 매수는 해외에서 뺀다."""
    total = 0.0
    for item in portfolio.items:
        market = (buy_market(item, portfolio.tax_type) or "").upper()
        if market not in DOMESTIC_MARKETS and market != CASH_EQUIVALENT_MARKET:
            total += float(item.weight or 0)
    return total


async def _pick_portfolio(
    db: AsyncSession, user_id: uuid.UUID, portfolio_id: uuid.UUID | None
) -> tuple[Portfolio | None, list[Portfolio]]:
    """(선택된 포트폴리오, 해외 비중이 있는 후보 목록). 순서: 지정 → 적립 자동매수 → 해외 비중 있는 첫 포트폴리오."""
    portfolios = (
        (
            await db.execute(
                select(Portfolio)
                .where(Portfolio.user_id == user_id)
                .options(selectinload(Portfolio.items), selectinload(Portfolio.linked_accounts))
                .order_by(Portfolio.sort_order, Portfolio.created_at)
            )
        )
        .scalars()
        .all()
    )
    candidates = [p for p in portfolios if overseas_weight_pct(p) > 0]

    if portfolio_id is not None:
        return next((p for p in portfolios if p.id == portfolio_id), None), candidates

    dca_portfolio_id = await db.scalar(
        select(RebalancingAlert.portfolio_id)
        .where(
            RebalancingAlert.user_id == user_id,
            RebalancingAlert.is_active == True,
            *(getattr(RebalancingAlert, field) == value for field, value in DCA_AUTO_BUY_PRESET.items()),
        )
        .limit(1)
    )
    picked = next((p for p in candidates if p.id == dca_portfolio_id), None)
    return picked or (candidates[0] if candidates else None), candidates


async def _fixed_dca_alerts(
    db: AsyncSession, user_id: uuid.UUID, portfolio: Portfolio
) -> list[tuple[RebalancingAlert, AssetAccount]]:
    """이 포트폴리오의 활성 정액 적립 자동매수 알림(plans/120 `dca_amount_krw`)과 실행 계좌."""
    rows = (
        await db.execute(
            select(RebalancingAlert, AssetAccount)
            .join(AssetAccount, AssetAccount.id == RebalancingAlert.account_id)
            .where(
                RebalancingAlert.user_id == user_id,
                RebalancingAlert.portfolio_id == portfolio.id,
                RebalancingAlert.is_active == True,
                RebalancingAlert.dca_amount_krw.is_not(None),
                *(getattr(RebalancingAlert, field) == value for field, value in DCA_AUTO_BUY_PRESET.items()),
                AssetAccount.is_active == True,
            )
        )
    ).all()
    return [(alert, account) for alert, account in rows if float(alert.dca_amount_krw or 0) > 0]


HeldUsdSource = Literal["SYNCED", "MANUAL"]


@dataclass(frozen=True)
class HeldUsdAccount:
    account: AssetAccount
    usd: float
    source: HeldUsdSource
    synced_at: datetime | None = None  # 브로커 계좌의 마지막 동기화 시각(수기는 None)
    reserved_usd: float = 0.0  # 추가 환전 항목이 이 계좌에 둔 달러 — `usd`는 이미 이만큼 뺀 값이다


async def _held_usd(db: AsyncSession, user_id: uuid.UUID) -> list[HeldUsdAccount]:
    """활성 증권 계좌 전체(수기 포함)의 계좌별 달러 예수금 — 계좌관리에 저장된 `deposit_usd` 그대로.

    증권사 실시간 조회는 하지 않는다(plans/127) — 카드를 열 때마다 토큰 + 해외잔고(최대 3거래소)를 기다렸다.
    환전 직후 반영은 카드의 "달러 예수금 새로 받기"(계좌 동기화)로 한다. 실제 재매수 판정(WAITING_FX)은
    `usd_buying_power`가 실행 직전에 따로 실시간으로 확인한다.
    """
    stmt = active_accounts_stmt(user_id).where(AssetAccount.asset_type.in_(POSITION_STOCK_ASSET_TYPES))
    accounts = (await db.execute(stmt)).scalars().all()
    reserved = await reserved_usd_by_account(db, user_id)
    held = [
        # 기준 시각은 달러가 실제로 확정된 시각 — 해외 조회 실패로 옛 달러를 유지한 동기화는 시각을 갱신하지 않는다
        HeldUsdAccount(account, float(account.deposit_usd or 0), "SYNCED", account.deposit_usd_synced_at)
        if account.asset_type in BROKER_API_ASSET_TYPES
        else HeldUsdAccount(account, float(account.deposit_usd or 0), "MANUAL")
        for account in accounts
    ]
    return [_minus_reserved(h, reserved.get(h.account.id, 0.0)) for h in held]


async def reserved_usd_by_account(db: AsyncSession, user_id: uuid.UUID) -> dict[uuid.UUID, float]:
    """추가 환전 항목(plans/123)이 증권 계좌에 둔 달러 — 계좌별 `exchanged_usd` 합.

    필요일이 지난 항목은 여행에 쓴 것으로 보고 세지 않는다(남은 달러는 다시 적립용으로 센다).
    """
    rows = (
        await db.execute(
            select(FxExtraNeed.reserved_account_id, func.sum(FxExtraNeed.exchanged_usd))
            .where(
                FxExtraNeed.user_id == user_id,
                FxExtraNeed.reserved_account_id.is_not(None),
                FxExtraNeed.due_date >= today_kst(),
            )
            .group_by(FxExtraNeed.reserved_account_id)
        )
    ).all()
    return {account_id: float(total or 0) for account_id, total in rows if account_id is not None}


def _minus_reserved(held: HeldUsdAccount, reserved: float) -> HeldUsdAccount:
    """여행 등으로 둔 달러를 적립용 보유 달러에서 뺀다(계좌별 0 하한)."""
    if reserved <= 0:
        return held
    return replace(held, usd=max(0.0, held.usd - reserved), reserved_usd=round(reserved, 2))


def _held_synced_at(held: list[HeldUsdAccount]) -> datetime | None:
    """달러가 있는 브로커 계좌 중 가장 오래된 동기화 시각 — 보유 달러가 언제 기준인지."""
    times = [h.synced_at for h in held if h.source == "SYNCED" and h.usd + h.reserved_usd > 0 and h.synced_at]
    return min(times) if times else None


async def _waiting_fx_required_usd(
    db: AsyncSession, user_id: uuid.UUID, portfolio: Portfolio
) -> list[tuple[uuid.UUID | None, float]]:
    """이 포트폴리오에서 환전을 기다리는(WAITING_FX, plans/120) 적립 해외 매수 leg들의 실행 계좌별 필요 달러.

    키움 원화주문 계좌의 leg는 뺀다 — 그 계좌는 달러 부족분을 원화로 결제하므로 아직 대기 중이면 원화까지 모자란
    것이고, 풀 방법은 달러 환전이 아니라 원화 입금이다(plans/129 A2).
    """
    rows = (
        await db.execute(
            select(
                RebalancingPlan.account_id,
                AssetAccount.asset_type,
                AssetAccount.krw_overseas_order,
                func.coalesce(func.sum(RebalancingPlanLeg.required_usd), 0),
            )
            .join(RebalancingPlan, RebalancingPlan.id == RebalancingPlanLeg.plan_id)
            .outerjoin(AssetAccount, AssetAccount.id == RebalancingPlan.account_id)
            .where(
                RebalancingPlan.user_id == user_id,
                RebalancingPlan.portfolio_id == portfolio.id,
                RebalancingPlanLeg.status == "WAITING_FX",
            )
            .group_by(RebalancingPlan.account_id, AssetAccount.asset_type, AssetAccount.krw_overseas_order)
        )
    ).all()
    return [
        (account_id, float(usd or 0))
        for account_id, asset_type, krw_order, usd in rows
        if not uses_krw_overseas_order(SimpleNamespace(asset_type=asset_type, krw_overseas_order=krw_order))
    ]


def _waiting_fx_shortfall(waiting: list[tuple[uuid.UUID | None, float]], held: list[HeldUsdAccount]) -> float:
    """환전 대기 매수를 진행하려면 지금 더 필요한 달러 — leg의 **실행 계좌** 달러로만 상쇄한다.

    재매수 판정(`usd_buying_power`)은 그 계좌의 달러만 본다. 다른 계좌(다른 증권사·수기 계좌)에 달러가 있어도
    그 leg는 진행되지 않으므로, 합쳐서 상쇄하면 "지금" 구간이 사라진 채 leg가 만료된다(plans/128 C2).
    계좌를 모르는 옛 플랜(account_id 없음)만 주문 실행 계좌 달러 합으로 상쇄한다.
    """
    executable = {h.account.id: h.usd for h in held if h.account.asset_type in AUTO_EXECUTABLE_ASSET_TYPES}
    total_executable = sum(executable.values())
    return sum(
        max(0.0, need - (executable.get(account_id, 0.0) if account_id is not None else total_executable))
        for account_id, need in waiting
    )


@dataclass(frozen=True)
class FxRateContext:
    rate: float
    rate_is_live: bool
    position: FxPosition | None
    # 실시간·캐시 환율도 1년 종가도 없으면 rate는 설정 fallback(1300)이다 — 그 값으로 달러를 원화로 계산하면
    # 실제 수치처럼 보인다(plans/99 A6)
    has_rate: bool


async def _load_official_fx() -> None:
    """연준 공표 환율(장기 백분위용)을 받아 두되 오래 기다리지 않는다 — 넘으면 로드는 뒤에서 계속되고 이번 응답은
    1년 기준으로 판정한다. `ensure_official_fx`는 예외를 올리지 않고 하루 한 번만 실제로 부른다."""
    task = asyncio.ensure_future(ensure_official_fx())
    await asyncio.wait({task}, timeout=_OFFICIAL_FX_WAIT_SECONDS)


async def load_fx_rate_context(cache: CacheStoreType) -> FxRateContext:
    """현재 환율(실시간·캐시, 없으면 1년 일봉 마지막 종가)과 위치(1년 + 장기 백분위·판정 단계).
    적립 계획·추가 환전(plans/123)이 함께 쓴다 — 두 화면의 "지금" 비중이 같은 판정을 따른다."""
    # 셋은 독립이다 — 캐시 미스면 각각 외부를 기다리므로 함께 기다린다(plans/124 C)
    (live_rate, rate_is_live), closes, _ = await asyncio.gather(
        get_live_or_cached_usd_krw(cache), fetch_usd_krw_closes(cache), _load_official_fx()
    )
    if not rate_is_live and closes:
        live_rate = closes[-1]
    position = compute_fx_position(closes, live_rate) if closes else None
    if position is not None:
        position = with_long_percentiles(position, merge_official_rows([]), today_kst())
    return FxRateContext(live_rate, rate_is_live, position, has_rate=rate_is_live or bool(closes))


# ── 판정(plans/253) ───────────────────────────────────────────


@dataclass(frozen=True)
class FxMacro:
    """거시 참고값 — 판정 점수에 쓰지 않고 근거 목록에 "참고"로만 보인다(환율 방향 예측력이 약하다)."""

    dollar_index_deviation_pct: float | None = None  # 달러인덱스(DTWEXBGS) 20일선 대비(%)
    us_kr_rate_gap_pp: float | None = None  # 미국 − 한국 3개월 금리(%p)


async def load_fx_macro(cache: CacheStoreType) -> FxMacro:
    """달러인덱스 이격도·한미 단기 금리차(전역 캐시). 각자 실패하면 그 값만 None."""
    cached = await get_cached_json(cache, fx_macro_key())
    if isinstance(cached, dict):
        return FxMacro(**cached)

    from app.services.market_signal.market_signal_indicators import (
        fetch_dollar_index_signal,
        fetch_us_kr_short_rate_gap,
    )

    dollar, gap = await asyncio.gather(
        fetch_dollar_index_signal(), fetch_us_kr_short_rate_gap(), return_exceptions=True
    )
    macro = FxMacro(
        dollar_index_deviation_pct=dollar["deviation_pct"] if isinstance(dollar, dict) else None,
        us_kr_rate_gap_pp=gap["gap_pp"] if isinstance(gap, dict) else None,
    )
    complete = macro.dollar_index_deviation_pct is not None and macro.us_kr_rate_gap_pp is not None
    await set_cached_json(cache, fx_macro_key(), asdict(macro), TTL_FX_MACRO if complete else TTL_FX_MACRO_DEGRADED)
    return macro


FxReasonTone = Literal["GOOD", "NEUTRAL", "BAD"]  # GOOD = 지금 환전에 유리한 근거


@dataclass(frozen=True)
class FxVerdictReason:
    kind: Literal["POSITION", "MOMENTUM", "URGENT", "MACRO"]
    text: str
    tone: FxReasonTone


@dataclass(frozen=True)
class FxVerdict:
    level: FxVerdictLevel
    reasons: list[FxVerdictReason]
    urgent_usd: float = 0.0  # 위치와 상관없이 지금 환전할 달러(대기 매수·임박 적립 부족분)
    urgent_reason: str | None = None


_ZONE_WORD: dict[FxZone, str] = {"CHEAP": "낮은 편", "NEUTRAL": "중간", "EXPENSIVE": "높은 편"}
_ZONE_TONE: dict[FxZone, FxReasonTone] = {"CHEAP": "GOOD", "NEUTRAL": "NEUTRAL", "EXPENSIVE": "BAD"}


def _percentile_label(pct: float) -> str:
    """높은 쪽을 "하위 83%"로 쓰면 낮다는 뜻으로 읽힌다 — 절반을 넘으면 "상위"로 센다(프론트 `percentileLabel`)."""
    rounded = round(pct)
    return f"상위 {max(1, 100 - rounded)}%" if rounded > 50 else f"하위 {rounded}%"


def _position_reasons(position: FxPosition) -> list[FxVerdictReason]:
    reasons = []
    windows = (("1년", position.percentile_1y), ("3년", position.percentile_3y), ("5년", position.percentile_5y))
    for label, pct in windows:
        if pct is None:
            continue
        zone = _zone(pct)
        reasons.append(
            FxVerdictReason("POSITION", f"{label} 중 {_ZONE_WORD[zone]} ({_percentile_label(pct)})", _ZONE_TONE[zone])
        )
    if position.percentile_5y is not None:
        short, long = _zone(position.percentile_1y), _zone(position.percentile_5y)
        if short != long:
            reasons.append(
                FxVerdictReason(
                    "POSITION",
                    f"1년 기준은 {_ZONE_WORD[short]}이지만 5년 기준은 {_ZONE_WORD[long]}이라 둘을 함께 봤어요",
                    _ZONE_TONE[long],
                )
            )
    return reasons


def _momentum_reason(position: FxPosition) -> FxVerdictReason | None:
    dev = position.deviation_ma20_pct
    if position.momentum_z >= _MOMENTUM_Z:
        return FxVerdictReason(
            "MOMENTUM", f"최근 빠르게 올랐어요 (20일 평균보다 {dev:+.1f}%) — 한 단계 신중하게 봤어요", "BAD"
        )
    if position.momentum_z <= -_MOMENTUM_Z:
        return FxVerdictReason(
            "MOMENTUM", f"최근 빠르게 내렸어요 (20일 평균보다 {dev:+.1f}%) — 한 단계 적극적으로 봤어요", "GOOD"
        )
    return None


def _macro_reasons(macro: FxMacro | None) -> list[FxVerdictReason]:
    if macro is None:
        return []
    reasons = []
    dev = macro.dollar_index_deviation_pct
    if dev is not None:
        trend = "강세" if dev > 1 else "약세" if dev < -1 else "평소 수준"
        reasons.append(
            FxVerdictReason("MACRO", f"참고: 달러인덱스가 20일 평균보다 {dev:+.1f}% — 달러 {trend}", "NEUTRAL")
        )
    gap = macro.us_kr_rate_gap_pp
    if gap is not None:
        side = "높아요" if gap > 0 else "낮아요"
        text = (
            "참고: 한미 단기 금리가 비슷해요"
            if abs(gap) < 0.05
            else f"참고: 미국 단기 금리가 한국보다 {abs(gap):.1f}%p {side}"
        )
        reasons.append(FxVerdictReason("MACRO", text, "NEUTRAL"))
    return reasons


def compute_fx_verdict(
    position: FxPosition,
    urgent_usd: float = 0.0,
    urgent_reason: str | None = None,
    macro: FxMacro | None = None,
) -> FxVerdict:
    """판정 한 줄의 단계와 근거 목록. 단계는 `position.level`(위치 + 급등락) 그대로 — 급함은 단계를 바꾸지 않고
    "필요한 만큼은 지금"으로 따로 보인다. 거시 참고는 단계에 쓰지 않는다."""
    reasons = _position_reasons(position)
    momentum = _momentum_reason(position)
    if momentum:
        reasons.append(momentum)
    urgent = round(max(urgent_usd, 0.0), 2)
    if urgent > 0 and urgent_reason:
        reasons.insert(0, FxVerdictReason("URGENT", urgent_reason, "NEUTRAL"))
    reasons.extend(_macro_reasons(macro))
    return FxVerdict(
        level=position.level or _ZONE_LEVEL[position.zone],
        reasons=reasons,
        urgent_usd=urgent,
        urgent_reason=urgent_reason if urgent > 0 else None,
    )


def _upcoming_dca_usd(
    fixed: list[tuple[RebalancingAlert, AssetAccount]], portfolio: Portfolio, live_rate: float, today: date
) -> tuple[float, int | None]:
    """(실행일이 `_DCA_URGENT_DAYS` 안인 정액 적립 1회분 해외 몫 달러 합, 가장 가까운 실행일까지 일수).
    원화주문 계좌는 증권사가 원화로 결제하므로 뺀다."""
    total = 0.0
    nearest: int | None = None
    for alert, account in fixed:
        if uses_krw_overseas_order(account):
            continue
        run = upcoming_run_date(alert, today)
        if run is None or (run - today).days > _DCA_URGENT_DAYS:
            continue
        usd = fixed_amount_needs(float(alert.dca_amount_krw or 0), account, portfolio, live_rate)[1]
        if usd <= 0:
            continue
        total += usd
        days = (run - today).days
        nearest = days if nearest is None else min(nearest, days)
    return total, nearest


def _urgent_reason(waiting_usd: float, dca_short_usd: float, dca_days: int | None) -> str | None:
    parts = []
    if waiting_usd > 0:
        parts.append(f"환전을 기다리는 적립 매수에 ${waiting_usd:,.0f}")
    if dca_short_usd > 0 and dca_days is not None:
        when = "오늘" if dca_days == 0 else f"{dca_days}일 뒤"
        parts.append(f"{when} 적립에 ${dca_short_usd:,.0f} 부족")
    return " · ".join(parts) or None


async def get_fx_plan(
    db: AsyncSession,
    cache: CacheStoreType,
    user_id: uuid.UUID,
    portfolio_id: uuid.UUID | None,
    months: int,
) -> dict[str, Any]:
    started = time.perf_counter()
    # 환율(캐시 미스면 Yahoo)은 DB 읽기와 독립이다 — 먼저 출발시켜 두고 필요한 시점에 기다린다(plans/127)
    rate_task = asyncio.create_task(load_fx_rate_context(cache))
    # 거시 참고값(FRED)도 독립 — 함께 출발시키고 환율을 받은 뒤 잠깐만 더 기다린다(못 받으면 그 줄만 빠진다)
    macro_task = asyncio.create_task(load_fx_macro(cache))
    try:
        result = await _build_fx_plan(db, user_id, portfolio_id, months, rate_task)
        # 조기 반환한 상태(NO_PORTFOLIO 등)도 환율 위치·판정은 보여 준다
        await release_read_connection(db)
        ctx = await rate_task
        macro: FxMacro | None = None
        if ctx.position is not None:
            await asyncio.wait({macro_task}, timeout=_MACRO_WAIT_SECONDS)
            if macro_task.done() and not macro_task.cancelled() and macro_task.exception() is None:
                macro = macro_task.result()
            elif macro_task.done() and not macro_task.cancelled():
                logger.warning("fx_macro_failed", error=type(macro_task.exception()).__name__)
    finally:
        for task in (rate_task, macro_task):
            if not task.done():
                task.cancel()
    urgent_usd = result.pop("_urgent_usd", 0.0)
    urgent_reason = result.pop("_urgent_reason", None)
    verdict = compute_fx_verdict(ctx.position, urgent_usd, urgent_reason, macro) if ctx.position else None
    result.update(
        position=asdict(ctx.position) if ctx.position else None,
        rate_is_live=ctx.rate_is_live,
        verdict=asdict(verdict) if verdict else None,
    )
    logger.info(
        "fx_plan_timing",
        status=result["status"],
        accounts=result.pop("_accounts", 0),
        ms=elapsed_ms(started),
    )
    return result


async def _build_fx_plan(
    db: AsyncSession,
    user_id: uuid.UUID,
    portfolio_id: uuid.UUID | None,
    months: int,
    rate_task: asyncio.Task[FxRateContext],
) -> dict[str, Any]:
    """계획 본문. `position`·`rate_is_live`는 호출부가 채운다. 환율은 DB 읽기를 모두 마친 뒤에 기다린다."""
    portfolio, candidates = await _pick_portfolio(db, user_id, portfolio_id)
    if portfolio_id is not None and portfolio is None:
        raise NotFoundError(detail="포트폴리오를 찾을 수 없습니다")

    result: dict[str, Any] = {
        "position": None,
        "rate_is_live": True,
        "status": "OK",
        "portfolio_id": portfolio.id if portfolio else None,
        "portfolio_name": portfolio.name if portfolio else None,
        "portfolio_options": [{"id": p.id, "name": p.name} for p in candidates],
        "months": months,
        "overseas_weight_pct": 0.0,
        "monthly_deposit_krw": None,
        "monthly_need_usd": 0.0,
        "held_usd": 0.0,
        "need_usd": 0.0,
        "tranches": [],
        # plans/121 B — 필요 달러 기준(정액 적립 / 월 적립액), 환전 대기 매수 부족분
        "deposit_source": None,
        "held_usd_synced_at": None,  # 보유 달러 기준 시각(plans/127 — 계좌 동기화 값)
        "held_usd_accounts": [],
        "waiting_fx_usd": 0.0,
        "krw_order_accounts": [],  # 원화주문 계좌라 필요 달러에서 뺀 정액 적립 실행 계좌 이름
        "reserved_usd": 0.0,  # 추가 환전 항목이 증권 계좌에 둔 달러 — 보유 달러에서 뺐다(plans/123 후속)
    }
    if portfolio is None:
        result["status"] = "NO_PORTFOLIO"
        return result

    overseas_pct = overseas_weight_pct(portfolio)
    result["overseas_weight_pct"] = round(overseas_pct, 2)
    if overseas_pct <= 0:
        result["status"] = "NO_OVERSEAS"
        return result

    # 정액 적립 알림이 있으면 실제 매수 금액의 해외 몫이 기준이다 — 사용자 월 적립액은 계좌·포트폴리오 구분이 없다
    fixed = await _fixed_dca_alerts(db, user_id, portfolio)
    monthly_deposit: float | None = None
    if fixed:
        monthly_deposit = sum(float(alert.dca_amount_krw or 0) for alert, _ in fixed)
    else:
        raw = await db.scalar(select(UserSettings.monthly_deposit_amount).where(UserSettings.user_id == user_id))
        monthly_deposit = float(raw) if raw else None
    if not monthly_deposit or monthly_deposit <= 0:
        result["status"] = "NO_DEPOSIT_GOAL"
        return result

    held = await _held_usd(db, user_id)
    waiting_required = await _waiting_fx_required_usd(db, user_id, portfolio)
    # DB 읽기는 여기까지 — 환율을 기다리는 동안 커넥션을 쥐지 않는다
    await release_read_connection(db)
    ctx = await rate_task
    if not ctx.has_rate:
        result["status"] = "NO_RATE"
        return result
    live_rate = ctx.rate

    # 상쇄에 쓰는 보유 달러 — 정액 원화주문 계좌의 달러는 그 계좌 자신의 해외 매수가 먼저 쓰므로 뺀다(plans/132 A1)
    pool = held
    if fixed:
        # 키움 원화주문 계좌는 증권사가 원화로 결제(자동 환전)하므로 미리 바꿀 달러가 아니다
        krw_order_names = sorted({account.name for _, account in fixed if uses_krw_overseas_order(account)})
        krw_order_ids = {account.id for _, account in fixed if uses_krw_overseas_order(account)}
        pool = [h for h in held if h.account.id not in krw_order_ids]
        result["krw_order_accounts"] = krw_order_names
        # ISA·연금 계좌는 해외 종목 대신 다른 종목을 사므로(`dca_allocation`) 계좌별로 해외 몫을 나눈다
        monthly_need_usd = sum(
            fixed_amount_needs(float(alert.dca_amount_krw or 0), account, portfolio, live_rate)[1]
            for alert, account in fixed
            if not uses_krw_overseas_order(account)
        )
        if monthly_need_usd <= 0:
            result.update(
                status="KRW_ORDER" if krw_order_names else "NO_OVERSEAS",
                deposit_source="DCA_AMOUNT",
                monthly_deposit_krw=monthly_deposit,
            )
            return result
    else:
        monthly_need_usd = monthly_deposit * overseas_pct / 100 / live_rate

    # 추가 환전 항목이 둔 달러는 이미 뺀 값이다(`_held_usd`) — WAITING_FX 상쇄도 여행 달러를 쓰지 않는다
    held_usd = sum(h.usd for h in pool)
    # 대기 중인 매수는 그 실행 계좌의 달러로 먼저 채운다 — 남는 부족분만 "지금" 환전해야 매수가 다시 진행된다
    waiting_fx_usd = _waiting_fx_shortfall(waiting_required, held)
    # 정액 적립 실행일이 가까운데 보유 달러가 그 회차 해외 몫보다 적으면 부족분도 지금 환전할 몫이다(plans/253)
    upcoming_usd, upcoming_days = _upcoming_dca_usd(fixed, portfolio, live_rate, today_kst()) if fixed else (0.0, None)
    dca_short_usd = max(0.0, upcoming_usd - held_usd)
    urgent_usd = waiting_fx_usd + dca_short_usd
    need_usd = max(0.0, monthly_need_usd * months - held_usd, urgent_usd)
    result.update(
        deposit_source="DCA_AMOUNT" if fixed else "MONTHLY_GOAL",
        monthly_deposit_krw=monthly_deposit,
        monthly_need_usd=round(monthly_need_usd, 2),
        held_usd=round(held_usd, 2),
        held_usd_synced_at=_held_synced_at(pool),
        held_usd_accounts=[
            {
                "account_id": h.account.id,
                "name": h.account.name,
                "usd": round(h.usd, 2),
                "source": h.source,
                "synced_at": h.synced_at,
                "reserved_usd": h.reserved_usd,
            }
            for h in sorted(pool, key=lambda h: h.usd, reverse=True)
            # 다 빼서 0이 된 계좌도 보여 준다 — 왜 보유 달러가 0인지 알 수 있게
            if h.usd > 0 or h.reserved_usd > 0
        ],
        reserved_usd=round(sum(h.reserved_usd for h in pool), 2),
        waiting_fx_usd=round(waiting_fx_usd, 2),
        need_usd=round(need_usd, 2),
        tranches=[asdict(t) for t in compute_fx_plan(ctx.position, need_usd, live_rate, urgent_usd)],
        status="OK" if need_usd > 0 else "SUFFICIENT",
        _accounts=len(held),
        _urgent_usd=round(urgent_usd, 2),
        _urgent_reason=_urgent_reason(waiting_fx_usd, dca_short_usd, upcoming_days),
    )
    return result
