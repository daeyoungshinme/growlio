"""AUTO 리밸런싱 대기 플랜 생성 — 드리프트 분석 → 게이트 판정 → BUY/SELL leg 생성.

계획 생성은 rebalancing/order_builder.py의 build_rebalancing_orders/refresh_live_prices를 재사용한다.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.alert import RebalancingAlert
from app.models.portfolio import Portfolio
from app.models.rebalancing_plan import RebalancingPlan, RebalancingPlanItem, RebalancingPlanLeg
from app.services.rebalancing.drift_rule import alert_relative_threshold, shrink_to_band
from app.services.rebalancing.group_expansion import expand_group_items
from app.services.rebalancing.order_builder import (
    _flatten_account_tax_types,
    build_rebalancing_orders,
    clamp_orders_to_max_value,
    drop_orders_below_min_value,
    is_daily_value_cap_blocking_auto_mode,
    market_group,
    refresh_live_prices,
    split_orders_by_market,
)
from app.services.rebalancing.plan_gates import (
    DailyValueCapBlocked,
    PlanGenerationInProgress,
    SnapshotTooStale,
    SyncRequiredAfterExecution,
    TaxGateBlocked,
    UsdRateUnavailable,
    _check_snapshot_freshness,
    _check_tax_gate,
)
from app.services.rebalancing.service import filter_drifting_items
from app.services.scheduler_health_service import in_nightly_rest
from app.utils.currency import get_live_or_cached_usd_krw
from app.utils.kst import kst_day_start, today_kst

logger = structlog.get_logger()

OPEN_LEG_STATUSES: tuple[str, ...] = ("PENDING", "WAITING_FX", "APPROVED")
"""아직 끝나지 않은 leg 상태 — 환전 대기(WAITING_FX, plans/120)도 곧 매수될 수 있어 대기 중으로 센다
(중복 플랜 생성 방지·하루 합산 한도)."""

_DCA_OPEN_WAIT_MAX = timedelta(minutes=60)
"""다음 개장으로 미룬 정액 leg가 개장 뒤 더 기다리는 상한 — 겨울 미국장(23:30)에 120분을 더하면 서버 휴식에 걸린다."""


def _generate_token() -> tuple[str, str]:
    """(원문 토큰, SHA-256 해시) 반환 — DB에는 해시만 저장한다."""
    raw = secrets.token_urlsafe(32)
    hashed = hashlib.sha256(raw.encode()).hexdigest()
    return raw, hashed


def _coerce_overseas_market_orders_to_limit(orders: list, alert_id: str | None = None) -> list:
    """AUTO 플랜의 해외 MARKET 주문을 LIMIT으로 강제 변환한다.

    `place_overseas_order()`는 실계좌 시장가 주문이 거래소별로 코드가 상이해 mock 모드
    밖에서는 불안정하다(app/kis/order.py의 docstring 경고 참고). AUTO는 무인 실행이라 이
    리스크를 감수할 수 없으므로 최근 참고가(reference_price)를 지정가로 강제한다 — 참고가가
    없으면(가격 조회 실패 등) 안전하게 건너뛴다. 사람이 직접 확인 후 실행하는 원클릭 실행
    경로(`build_rebalancing_orders`의 다른 호출부)는 이 보정 대상이 아니다.
    """
    coerced: list = []
    for order in orders:
        if market_group(order.market) != "US" or order.order_type != "MARKET":
            coerced.append(order)
            continue
        if not order.reference_price or order.reference_price <= 0:
            logger.warning(
                "rebalancing_auto_overseas_market_order_skipped",
                alert_id=alert_id,
                ticker=order.ticker,
                reason="no_reference_price",
            )
            continue
        coerced.append(order.model_copy(update={"order_type": "LIMIT", "limit_price": order.reference_price}))
    return coerced


def _build_plan_leg(
    plan: RebalancingPlan,
    side: str,
    market: str,
    orders: list,
    deadline_at: datetime,
) -> tuple[RebalancingPlanLeg, str]:
    """지정된 side/market 주문 그룹으로 leg를 생성하고 (leg, 원문 토큰)을 반환한다."""
    raw, hashed = _generate_token()
    leg = RebalancingPlanLeg(
        plan=plan,
        side=side,
        market=market,
        status="PENDING",
        deadline_at=deadline_at,
        action_token_hash=hashed,
    )
    leg.items = [_order_to_item(o) for o in orders]
    return leg, raw


def _order_to_item(order) -> RebalancingPlanItem:
    return RebalancingPlanItem(
        ticker=order.ticker,
        name=order.name,
        market=order.market,
        quantity=order.quantity,
        account_id=order.account_id,
        order_type=order.order_type,
        limit_price=order.limit_price,
        reference_price=order.reference_price,
    )


async def has_pending_plan_for_alert(alert_id: uuid.UUID, db: AsyncSession) -> bool:
    """이 알림에 대해 아직 PENDING 상태인 leg가 있는지 확인한다 (중복 플랜 생성 방지)."""
    result = await db.execute(
        select(RebalancingPlanLeg.id)
        .join(RebalancingPlan, RebalancingPlan.id == RebalancingPlanLeg.plan_id)
        .where(RebalancingPlan.alert_id == alert_id, RebalancingPlanLeg.status.in_(OPEN_LEG_STATUSES))
        .limit(1)
    )
    return result.first() is not None


async def sum_today_auto_plan_value_krw(user_id: uuid.UUID, db: AsyncSession) -> float:
    """오늘(KST) 이 유저의 AUTO 대기 플랜 중 자금이 이동했거나 이동할 leg의 총 거래대금(KRW)을 합산한다.

    PENDING(대기중, 곧 실행될 수 있음)/EXECUTED(이미 실행됨) leg만 포함 — CANCELED/REJECTED/
    EXPIRED/FAILED는 자금이 이동하지 않(았)으므로 하루 합산 상한 계산에서 제외한다.
    """
    today_start_utc = kst_day_start(today_kst()).astimezone(UTC)

    total = await db.scalar(
        select(func.coalesce(func.sum(RebalancingPlanItem.quantity * RebalancingPlanItem.reference_price), 0))
        .select_from(RebalancingPlanItem)
        .join(RebalancingPlanLeg, RebalancingPlanLeg.id == RebalancingPlanItem.leg_id)
        .join(RebalancingPlan, RebalancingPlan.id == RebalancingPlanLeg.plan_id)
        .where(
            RebalancingPlan.user_id == user_id,
            RebalancingPlan.created_at >= today_start_utc,
            RebalancingPlanLeg.status.in_([*OPEN_LEG_STATUSES, "EXECUTED"]),
        )
    )
    return float(total or 0)


async def get_alert_ids_with_pending_plan(alert_ids: list[uuid.UUID], db: AsyncSession) -> set[uuid.UUID]:
    """여러 알림 중 PENDING 상태 leg가 있는 알림 id 집합을 한 번의 쿼리로 조회한다.

    `has_pending_plan_for_alert()`를 alert마다 개별 호출하면 AUTO 알림 수만큼 DB
    round-trip이 발생하는 N+1이 되므로(rebalancing_auto_execution.py 루프 전용),
    루프 시작 전 한 번에 조회해 멤버십 체크로 대체한다.
    """
    if not alert_ids:
        return set()
    result = await db.execute(
        select(RebalancingPlan.alert_id)
        .join(RebalancingPlanLeg, RebalancingPlanLeg.plan_id == RebalancingPlan.id)
        .where(RebalancingPlan.alert_id.in_(alert_ids), RebalancingPlanLeg.status.in_(OPEN_LEG_STATUSES))
        .distinct()
    )
    return {alert_id for alert_id in result.scalars().all() if alert_id is not None}


def _build_plan_orders(
    alert: RebalancingAlert,
    drifting: list,
    ticker_account_map: dict[str, list] | None,
    strategy: str,
    order_type: Literal["MARKET", "LIMIT"],
    account_id: uuid.UUID | None,
) -> list:
    """드리프트 항목 → 실제로 플랜에 담길 주문(전략·건당 한도·해외 지정가 강제 반영)."""
    orders = build_rebalancing_orders(
        drifting, ticker_account_map or {}, strategy, order_type, str(account_id), alert_id=str(alert.id)
    )
    orders = clamp_orders_to_max_value(orders, settings.auto_rebalancing_max_order_value_krw)
    if not is_dca_amount_mode(alert):
        # 정액 적립은 금액을 목표 비중대로 나눠 사는 것 — 최소 거래액으로 지우면 작은 비중 종목이 매달 빠지고,
        # 전부 지워지면 알림 없이 "주문 없음"으로 끝난다(plans/146 A5)
        orders = drop_orders_below_min_value(orders, alert.min_trade_krw, alert_id=str(alert.id))
    return _coerce_overseas_market_orders_to_limit(orders, alert_id=str(alert.id))


def _orders_value_krw(orders: list) -> float:
    """주문 거래대금 합(수량 × 원화 참조가) — `sum_today_auto_plan_value_krw`와 같은 기준."""
    return sum(o.quantity * o.reference_price for o in orders if o.reference_price)


async def generate_pending_plan_for_alert(
    alert: RebalancingAlert,
    portfolio: Portfolio,
    drifting: list,
    db: AsyncSession,
    ticker_account_map: dict[str, list] | None,
    composite_level: str,
    strategy_override: str | None = None,
    order_type_override: Literal["MARKET", "LIMIT"] | None = None,
    account_id_override: uuid.UUID | None = None,
    orders: list | None = None,
) -> tuple[RebalancingPlan | None, list[tuple[str, str]], list[tuple[str, str]]]:
    """드리프트 항목으로부터 BUY/SELL leg를 가진 대기 플랜을 생성한다 (실행하지 않음).

    `*_override` 파라미터는 저장된 `alert` 설정 대신 사용할 값 — 화면에서 저장하지 않고
    바로 테스트할 때 쓰인다. `alert`의 설정 필드는 mutate하지 않는다
    (플랜을 만들면 `last_triggered_at`만 같은 트랜잭션으로 기록).

    국내(KR)/해외(US) 주문이 섞여 있으면 side당 최대 2개(KR/US) leg로 분리한다 — 두 시장은
    개장시간이 달라 하나의 leg로 묶으면 마감/실행 시각을 leg 단위로만 판단할 수 없다.

    반환: (plan, buy_tokens, sell_tokens). 각 tokens는 [(market, raw_token), ...] 형태로
    비어있는 side는 빈 리스트. 실행할 주문이 전혀 없으면 (None, [], []).
    """
    from app.utils.market_hours import (
        is_korean_market_open,
        is_us_market_open,
        korean_market_close_datetime,
        next_korean_market_open,
        next_us_market_open,
        us_market_close_datetime,
    )

    strategy = strategy_override or alert.strategy
    order_type = order_type_override or cast(Literal["MARKET", "LIMIT"], alert.order_type)
    account_id = account_id_override or alert.account_id

    if orders is None:
        orders = _build_plan_orders(alert, drifting, ticker_account_map, strategy, order_type, account_id)
    if not orders:
        return None, [], []

    buy_kr, buy_us = split_orders_by_market([o for o in orders if o.side == "BUY"])
    sell_kr, sell_us = split_orders_by_market([o for o in orders if o.side == "SELL"])

    now = datetime.now(tz=UTC)
    plan = RebalancingPlan(
        user_id=alert.user_id,
        portfolio_id=portfolio.id,
        alert_id=alert.id,
        account_id=account_id,
        strategy=strategy,
        order_type=order_type,
        composite_level_at_plan=composite_level,
    )
    db.add(plan)

    buy_tokens: list[tuple[str, str]] = []
    sell_tokens: list[tuple[str, str]] = []

    buy_wait = timedelta(minutes=alert.buy_wait_minutes)
    buy_deadline = now + buy_wait
    # 시장별 (열림, 오늘 마감, 다음 개장) — 정액 적립 leg 기한 연기용
    market_clock = {
        "KR": (is_korean_market_open, korean_market_close_datetime, next_korean_market_open),
        "US": (is_us_market_open, us_market_close_datetime, next_us_market_open),
    }
    dca = is_dca_amount_mode(alert)
    for mkt, group in (("KR", buy_kr), ("US", buy_us)):
        if not group:
            continue
        leg_deadline = buy_deadline
        # 정액 적립(plans/120)은 그 시장이 닫혀 있거나 대기 중 마감되면 다음 개장까지 기다린다 — 그대로 두면 실행
        # 시점에 장이 닫혀 곧바로 만료되고 그날 재실행도 막혀 그 달 적립이 빠진다(US plans/120, KR plans/165).
        # 기한이 서버 휴식(01:00~)에 걸려도 같다 — 깨어났을 땐 미국장이 닫혀 있다(plans/170 A)
        if dca:
            is_open, close_at, next_open = market_clock[mkt]
            if not is_open() or buy_deadline > close_at().astimezone(UTC) or in_nightly_rest(buy_deadline):
                leg_deadline = next_open().astimezone(UTC) + min(buy_wait, _DCA_OPEN_WAIT_MAX)
        leg, token = _build_plan_leg(plan, "BUY", mkt, group, leg_deadline)
        db.add(leg)
        db.add_all(leg.items)
        buy_tokens.append((mkt, token))

    sell_deadlines = {
        "KR": korean_market_close_datetime().astimezone(UTC),
        "US": us_market_close_datetime().astimezone(UTC),
    }
    for mkt, group in (("KR", sell_kr), ("US", sell_us)):
        if not group:
            continue
        leg, token = _build_plan_leg(plan, "SELL", mkt, group, sell_deadlines[mkt])
        db.add(leg)
        db.add_all(leg.items)
        sell_tokens.append((mkt, token))

    # "오늘 이미 실행" 표시를 플랜과 같은 트랜잭션으로 저장한다 — commit 뒤에 메모리만 바꾸면 그 사이 크래시나
    # 루프 내 다른 알림의 실패(rollback)로 표시가 사라져 같은 날 플랜이 또 생성될 수 있다(plans/61 C1)
    alert.last_triggered_at = now
    await db.commit()
    # attribute_names=["legs"]로 명시 refresh해 실제 DB에 반영된 leg/item 수를 다시 조회한다 —
    # buy_items/sell_items(생성 의도)와 persisted_*_items(실제 저장치)가 다르면 저장 누락을 의미한다.
    await db.refresh(plan, attribute_names=["legs"])
    persisted_buy = sum(len(leg.items) for leg in plan.legs if leg.side == "BUY")
    persisted_sell = sum(len(leg.items) for leg in plan.legs if leg.side == "SELL")
    logger.info(
        "rebalancing_plan_generated",
        plan_id=str(plan.id),
        alert_id=str(alert.id),
        buy_items=len(buy_kr) + len(buy_us),
        sell_items=len(sell_kr) + len(sell_us),
        buy_legs=[mkt for mkt, _ in buy_tokens],
        sell_legs=[mkt for mkt, _ in sell_tokens],
        persisted_buy_items=persisted_buy,
        persisted_sell_items=persisted_sell,
    )
    return plan, buy_tokens, sell_tokens


async def _drifting_items_for_alert(
    alert: RebalancingAlert,
    portfolio: Portfolio,
    db: AsyncSession,
    buy_account_id: uuid.UUID | None,
    cache: Any,
) -> tuple[Any, Any, list] | None:
    """분석 → 드리프트 필터 → 지수 그룹 펼침 → 라이브 시세 갱신. 드리프트가 없으면 None.

    반환: (analysis, overview, drifting) — drifting은 analysis.items(그룹 members 포함)와 같은 객체를 가리킨다.
    """
    from app.services.rebalancing.alert_scope import analyze_alert_overview, load_alert_overview

    overview = await load_alert_overview(alert, portfolio, db, cache)
    analysis = analyze_alert_overview(portfolio, overview)

    # SCHEDULE_ONLY("스케줄일에 무조건")는 임계값과 무관하게 목표 비중 대비 차이가 있는 종목을 전부
    # 대상으로 한다 — 정기 적립식 자동매수가 스케줄일에 쌓인 예수금을 목표 비중대로 매수하는 동작.
    # (호출 시점이 스케줄일인지는 AUTO 잡이 is_auto_schedule_day로 이미 걸렀다)
    schedule_only = alert.trigger_condition == "SCHEDULE_ONLY"
    threshold = 0.0 if schedule_only else float(alert.threshold_pct)
    relative_threshold = None if schedule_only else alert_relative_threshold(alert)
    drifting = filter_drifting_items(analysis.items, threshold, relative_threshold)

    if not drifting:
        logger.info("rebalancing_plan_no_drift", alert_id=str(alert.id))
        return None

    # 허용 범위 경계까지만(plans/145 B3) — 그룹 펼침·시세 갱신이 목표 금액에서 수량을 다시 계산하므로 그 전에 줄인다
    if alert.trade_to_band and not schedule_only:
        for item in drifting:
            shrink_to_band(item, threshold, relative_threshold)

    # 지수 그룹 행(plans/74)은 매수 계좌의 세제유형에 맞춰 종목 단위 멤버 행으로 펼친다(ISA·연금이면 국내 대체 종목).
    # 펼친 멤버 행은 analysis.items 그룹 행의 members와 같은 객체라 아래 시세 갱신이 세금영향 미리보기에도 반영된다
    buy_tax_type = _flatten_account_tax_types(analysis.ticker_account_map).get(str(buy_account_id), "GENERAL")
    drifting = expand_group_items(drifting, buy_tax_type)

    # 게이트 판정(세금영향·하루합산한도) 이전에 라이브 시세로 갱신 — 두 게이트 모두 drifting으로 계산한다.
    await refresh_live_prices(drifting, alert.user_id, db, cache)
    return analysis, overview, drifting


def is_dca_amount_mode(alert: RebalancingAlert) -> bool:
    """정기 적립 정액 모드(plans/120) — 금액이 있고 적립식 자동매수 프리셋(월간·스케줄일·AUTO·매수만)일 때.

    판정을 프리셋 전체로 맞춘다 — 스키마 검증·사전 부족 판정(`_fixed_dca_alerts`)과 어긋나면 옛 행에서
    한쪽만 정액으로 다룬다(plans/122 B6).
    """
    from app.services.dca_cash_shortfall_service import DCA_AUTO_BUY_PRESET

    amount = getattr(alert, "dca_amount_krw", None)
    if not amount or float(amount) <= 0:
        return False
    return all(getattr(alert, field, None) == value for field, value in DCA_AUTO_BUY_PRESET.items())


async def _dca_items_for_alert(
    alert: RebalancingAlert,
    portfolio: Portfolio,
    db: AsyncSession,
    buy_account_id: uuid.UUID | None,
    cache: Any,
) -> tuple[Any, Any, list] | None:
    """정액 모드 — 금액을 목표 비중대로 나눈 매수 행. 살 게 없으면 None.

    반환 모양은 `_drifting_items_for_alert`와 같다(analysis, overview, items). items는 분석 행의 사본이다.
    매수만이라 세금 게이트는 건너뛴다(호출부 `sells_allowed`).
    """
    return await dca_items_for_amount(alert, portfolio, db, buy_account_id, cache, float(alert.dca_amount_krw or 0))


async def dca_items_for_amount(
    alert: RebalancingAlert,
    portfolio: Portfolio,
    db: AsyncSession,
    buy_account_id: uuid.UUID | None,
    cache: Any,
    amount_krw: float,
) -> tuple[Any, Any, list] | None:
    """`amount_krw`를 이 알림의 계좌 범위·분할 규칙(목표 비중/GAP_FIRST)대로 종목별 매수 행으로 나눈다.

    정액 적립(`_dca_items_for_alert`)이 쓴다.
    """
    from app.services.rebalancing.alert_scope import analyze_alert_overview, load_alert_overview
    from app.services.rebalancing.dca_allocation import allocate_dca_amount, dca_buy_rows, dca_row_current_values

    overview = await load_alert_overview(alert, portfolio, db, cache)
    analysis = analyze_alert_overview(portfolio, overview)
    buy_tax_type = _flatten_account_tax_types(analysis.ticker_account_map).get(str(buy_account_id), "GENERAL")
    rows = dca_buy_rows(analysis.items, buy_tax_type)
    if not rows:
        logger.info("dca_plan_no_buy_rows", alert_id=str(alert.id))
        return None
    # refresh_live_prices는 시세와 함께 shares_to_trade를 목표금액 기준으로 다시 계산한다 — 분할은 반드시 그 뒤에
    await refresh_live_prices([item for item, _ in rows], alert.user_id, db, cache)
    # 부족분 우선(plans/145 B2)은 현재 평가액 기준이라 시세 갱신 전 분석값을 쓴다(목표 비중 분할과 같은 시점의 비중)
    current_values = (
        dca_row_current_values(analysis.items, buy_tax_type) if alert.dca_allocation_mode == "GAP_FIRST" else None
    )
    allocation = allocate_dca_amount(rows, amount_krw, current_values)
    logger.info(
        "dca_plan_allocated",
        alert_id=str(alert.id),
        amount_krw=amount_krw,
        allocation_mode=alert.dca_allocation_mode,
        spent_krw=allocation.spent_krw,
        items=len(allocation.items),
        unaffordable=allocation.unaffordable,
    )
    if not allocation.items:
        return None
    return analysis, overview, allocation.items


async def _check_daily_value_cap(
    alert: RebalancingAlert, orders: list, db: AsyncSession
) -> DailyValueCapBlocked | None:
    """하루 합산 거래한도 게이트 — 상한이 있고 오늘 누적 + 이번 주문이 넘으면 DailyValueCapBlocked."""
    from app.models.user import UserSettings

    daily_cap_krw = await db.scalar(
        select(UserSettings.auto_rebalancing_daily_value_cap_krw).where(UserSettings.user_id == alert.user_id)
    )
    if daily_cap_krw is None:
        return None
    # 실제로 나갈 주문 기준 — 드리프트 diff 합은 현금·부동산 항목과 BUY_ONLY가 건너뛸 매도까지 더해
    # 오늘 누적액(주문 수량 × 참조가)과 기준이 달랐고 약 2배로 과대 집계됐다(plans/62 A5)
    attempted_value_krw = _orders_value_krw(orders)
    today_total_krw = await sum_today_auto_plan_value_krw(alert.user_id, db)
    if not is_daily_value_cap_blocking_auto_mode(today_total_krw, attempted_value_krw, float(daily_cap_krw)):
        return None
    logger.info(
        "rebalancing_plan_blocked_daily_value_cap",
        alert_id=str(alert.id),
        today_total_krw=today_total_krw,
        attempted_value_krw=attempted_value_krw,
        cap_krw=float(daily_cap_krw),
    )
    return DailyValueCapBlocked(
        today_total_krw=today_total_krw,
        attempted_value_krw=attempted_value_krw,
        cap_krw=float(daily_cap_krw),
    )


def _portfolio_has_overseas(portfolio: Portfolio) -> bool:
    """포트폴리오 항목(지수 그룹 멤버 포함)에 해외 시장이 있는지."""
    return any(
        market_group(market) == "US"
        for item in portfolio.items
        for market in (item.market, *(member.market for member in item.members))
    )


async def build_pending_plan_for_alert(
    alert: RebalancingAlert,
    portfolio: Portfolio,
    db: AsyncSession,
    composite_level: str,
    strategy_override: str | None = None,
    order_type_override: Literal["MARKET", "LIMIT"] | None = None,
    account_id_override: uuid.UUID | None = None,
    cache: Any = None,
    enforce_snapshot_max_age: bool = False,
) -> (
    tuple[RebalancingPlan, list[tuple[str, str]], list[tuple[str, str]]]
    | None
    | TaxGateBlocked
    | DailyValueCapBlocked
    | PlanGenerationInProgress
    | UsdRateUnavailable
    | SyncRequiredAfterExecution
    | SnapshotTooStale
):
    """알림 설정 기준으로 드리프트 분석 후 대기 플랜을 생성한다.

    AUTO 스케줄러 job과 수동 "지금 테스트 실행" 모두 이 함수로 플랜을 생성해 두 경로가
    동일한 계획 생성 로직(및 이메일 발송 파이프라인)을 공유하도록 한다.
    반환: (plan, buy_tokens, sell_tokens) | None(드리프트 없음) | TaxGateBlocked(세금영향 게이트 차단)
    | DailyValueCapBlocked(하루 합산 거래한도 게이트 차단) | PlanGenerationInProgress(동시 요청 락 획득 실패)
    | SyncRequiredAfterExecution(접수 주문이 스냅샷에 미반영)
    | SnapshotTooStale(`enforce_snapshot_max_age`일 때만, 무인 실행용).
    buy_tokens/sell_tokens는 [(market, raw_token), ...] — KR/US leg가 각각 있으면 최대 2개.
    """
    # 드리프트 수량은 환율로 계산된다 — 캐시가 비면(재시작 직후) 고정 fallback이 실환율처럼 쓰여 해외 매수 수량이
    # 틀어지므로, 분석 전에 실환율을 채워 두고 그래도 없으면 생성하지 않는다(다음 tick·사용자 재시도)
    if _portfolio_has_overseas(portfolio) and not (await get_live_or_cached_usd_krw(cache))[1]:
        logger.warning("rebalancing_plan_generation_usd_rate_unavailable", alert_id=str(alert.id))
        return UsdRateUnavailable()

    buy_account_id = account_id_override or alert.account_id
    if stale := await _check_snapshot_freshness(
        alert, portfolio, buy_account_id, db, enforce_max_age=enforce_snapshot_max_age
    ):
        logger.info("rebalancing_plan_blocked_snapshot", alert_id=str(alert.id), reason=type(stale).__name__)
        return stale

    if is_dca_amount_mode(alert):
        prepared = await _dca_items_for_alert(alert, portfolio, db, buy_account_id, cache)
    else:
        prepared = await _drifting_items_for_alert(alert, portfolio, db, buy_account_id, cache)
    if prepared is None:
        return None
    analysis, overview, drifting = prepared

    strategy = strategy_override or alert.strategy
    # 정액 적립은 매수 행만 만든다 — 매도가 없는 플랜은 세금 게이트 대상이 아니다
    sells_allowed = strategy != "BUY_ONLY" and not is_dca_amount_mode(alert)
    if blocked := _check_tax_gate(alert, overview, drifting, sells_allowed=sells_allowed):
        return blocked

    from app.core.cache_store import get_cache_store
    from app.utils.inproc_lock import inproc_lock

    # 하루 합산 거래한도 체크(조회→비교→플랜생성)는 AUTO 잡과 수동 "지금 실행"이 거의 동시에
    # 호출될 수 있어 유저 단위 락으로 직렬화한다 — 락 없이는 두 호출이 같은 "오늘 누적액"을
    # 읽고 둘 다 통과해 한도를 최대 2배 초과할 수 있다.
    lock_cache = cache or await get_cache_store()
    async with inproc_lock(lock_cache, f"rebalancing_plan_gen:{alert.user_id}", ttl=60) as acquired:
        if not acquired:
            logger.info("rebalancing_plan_generation_lock_busy", alert_id=str(alert.id))
            return PlanGenerationInProgress()

        # 호출자의 pending 확인은 락 밖이다 — 앞선 요청이 방금 커밋한 플랜을 여기서 걸러야 매수가 두 번 나가지 않는다
        if await has_pending_plan_for_alert(alert.id, db):
            logger.info("rebalancing_plan_generation_already_pending", alert_id=str(alert.id))
            return PlanGenerationInProgress()

        order_type = order_type_override or cast(Literal["MARKET", "LIMIT"], alert.order_type)
        orders = _build_plan_orders(alert, drifting, analysis.ticker_account_map, strategy, order_type, buy_account_id)

        if cap_blocked := await _check_daily_value_cap(alert, orders, db):
            return cap_blocked

        plan, buy_tokens, sell_tokens = await generate_pending_plan_for_alert(
            alert,
            portfolio,
            drifting,
            db,
            analysis.ticker_account_map,
            composite_level,
            strategy_override=strategy_override,
            order_type_override=order_type_override,
            account_id_override=account_id_override,
            orders=orders,
        )

    if plan is None:
        return None

    return plan, buy_tokens, sell_tokens
