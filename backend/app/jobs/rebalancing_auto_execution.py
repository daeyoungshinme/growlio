"""리밸런싱 AUTO 플랜 생성 전용 Job — 5분 간격, 사용자 지정 시각에 계획을 생성한다.

실제 주문 실행은 여기서 하지 않는다 — 매수는 rebalancing_plan_buy_execution.py(1분 간격)가
대기시간 경과 후 실행하고, 매도는 사용자가 이메일 링크로 승인해야 실행된다.
"""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache_store import get_cache_store
from app.core.database import AsyncSessionLocal
from app.core.job_runner import report_handled_failure
from app.models.alert import RebalancingAlert
from app.services.alerts.calculator import already_fired_today, is_auto_schedule_day
from app.services.rebalancing._alert_queries import alert_with_recipient_stmt
from app.services.rebalancing.order_builder import (
    is_market_signal_blocking_auto_mode,
    tactical_regime_for_gate,
)
from app.services.rebalancing.plan_generation import is_dca_amount_mode
from app.services.rebalancing.plan_service import (
    DailyValueCapBlocked,
    MarketSignalGateBlocked,
    PlanGenerationInProgress,
    SnapshotTooStale,
    SyncRequiredAfterExecution,
    TaxGateBlocked,
    UsdRateUnavailable,
    build_pending_plan_for_alert,
    get_alert_ids_with_pending_plan,
    notify_daily_value_cap_blocked,
    notify_market_signal_gate_blocked,
    notify_plan_generated,
    notify_stale_snapshot_blocked,
    notify_tax_gate_blocked,
)
from app.services.scheduler_health_service import portfolio_market_groups
from app.utils.cache_keys import (
    TTL_JOB_LOCK_REBALANCING_AUTO,
    TTL_REBALANCING_AUTO_CLAIM,
    rebalancing_auto_claim_key,
)
from app.utils.durable_state import claim_durable, delete_durable, get_durable
from app.utils.inproc_lock import inproc_lock
from app.utils.kst import today_kst
from app.utils.market_hours import (
    is_alert_execution_time,
    is_auto_execution_due,
    is_korean_market_open,
    is_us_market_open,
)
from app.utils.metrics import alert_trigger_count

logger = structlog.get_logger()


async def run_rebalancing_auto_execution() -> None:
    """5분 간격 실행 — AUTO 모드 알림의 지정 시각에 리밸런싱 대기 플랜을 생성한다.

    국내(KRX)/해외(NYSE) 중 한 시장이라도 열려 있으면 모든 AUTO 알림을, 둘 다 닫혀 있으면 정액 적립만 본다.
    정액 적립은 닫힌 시장 몫의 leg가 다음 개장까지 기다리므로 장 밖에 만들어도 된다. 예전에는 둘 다 닫히면 끝내서,
    실행일(KRX 거래일)이 미국 휴장일이고 시각이 국내 마감 뒤면 그달 적립이 알림도 없이 빠졌다(plans/169 A).
    알림별 시각 매칭은 `is_alert_execution_time()`이, leg 단위 시장 개장 여부는 매수
    실행(execute_due_buy_legs)·매도 만료(expire_due_sell_legs) 시점에 각각 판단한다.
    """
    dca_only = not (is_korean_market_open() or is_us_market_open())
    cache = await get_cache_store()
    async with inproc_lock(cache, "rebalancing_auto_execution_lock", ttl=TTL_JOB_LOCK_REBALANCING_AUTO) as acquired:
        if not acquired:
            logger.info("rebalancing_auto_execution_skipped_lock_held")
            return
        await _run_auto_execution(dca_only=dca_only)


async def _load_auto_alert_rows(db: AsyncSession, alert_ids: list[uuid.UUID] | None = None) -> list:
    stmt = alert_with_recipient_stmt().where(
        RebalancingAlert.is_active == True,
        RebalancingAlert.mode == "AUTO",
    )
    if alert_ids is not None:
        stmt = stmt.where(RebalancingAlert.id.in_(alert_ids))
    return list((await db.execute(stmt)).all())


def _is_due_dca(alert: RebalancingAlert) -> bool:
    """오늘이 실행일이고 지정 시각이 된, 아직 안 돈 정액 적립 알림인지 — 장 밖 tick의 사전 필터."""
    return (
        alert.auto_execution_time is not None
        and is_dca_amount_mode(alert)
        and is_auto_execution_due(alert.auto_execution_time)
        and is_auto_schedule_day(alert)
        and not already_fired_today(alert)
    )


async def _load_rows(db: AsyncSession, dca_only: bool, alert_ids: list[uuid.UUID] | None = None) -> list:
    rows = await _load_auto_alert_rows(db, alert_ids)
    return [row for row in rows if _is_due_dca(row[0])] if dca_only else rows


async def _run_auto_execution(*, dca_only: bool = False) -> None:
    from app.services.market_signal.market_signal_service import get_confirmed_composite_level

    cache = await get_cache_store()

    async with AsyncSessionLocal() as db:
        rows = await _load_rows(db, dca_only)
        if dca_only and not rows:
            return  # 장 밖 tick은 대부분 여기서 끝난다 — 시장 신호를 조회하지 않는다
        # confirmed level(hysteresis 적용)은 durable_state 조회가 필요해 db 세션 안에서 구한다.
        composite_level, data_freshness = await get_confirmed_composite_level(cache, db)

        pending_alert_ids = await get_alert_ids_with_pending_plan([alert.id for alert, *_ in rows], db)
        alert_ids = [row[0].id for row in rows]

        triggered_count = 0
        index = 0
        while index < len(rows):
            alert_id = alert_ids[index]
            try:
                if await _process_one_alert(rows[index], db, cache, composite_level, data_freshness, pending_alert_ids):
                    triggered_count += 1
                index += 1
            except Exception as e:
                # 알림 하나의 실패(내부 commit 실패·알림 발송 오류)가 같은 세션의 남은 알림 전부를
                # PendingRollbackError로 막지 않게 격리한다 — alert_check와 같은 패턴(rollback 후 남은 row 재조회).
                report_handled_failure("rebalancing_auto_item_failed", e, alert_id=str(alert_id))
                await db.rollback()
                remaining_ids = alert_ids[index + 1 :]
                rows = await _load_rows(db, dca_only, remaining_ids) if remaining_ids else []
                alert_ids = [row[0].id for row in rows]
                index = 0

        if triggered_count:
            alert_trigger_count.labels(alert_type="rebalancing_auto").inc(triggered_count)
            logger.info("rebalancing_auto_plan_generated", count=triggered_count)


def _any_portfolio_market_open(portfolio) -> bool:
    """포트폴리오 항목(지수 그룹 멤버 포함)의 시장 중 지금 열린 시장이 있는지."""
    groups = portfolio_market_groups(portfolio)
    return ("KR" in groups and is_korean_market_open()) or ("US" in groups and is_us_market_open())


async def _notify_generation_blocked(generated, alert, portfolio, email, fcm_token, db: AsyncSession) -> None:
    """게이트 차단을 사용자에게 알린다. 드리프트 없음·락 경합(수동 실행과 겹친 드문 경우)·미동기화는 조용히 넘어간다."""
    if isinstance(generated, TaxGateBlocked):
        await notify_tax_gate_blocked(alert, portfolio, generated, email, fcm_token, db)
    elif isinstance(generated, DailyValueCapBlocked):
        await notify_daily_value_cap_blocked(alert, portfolio, generated, email, fcm_token, db)
    elif isinstance(generated, SnapshotTooStale):
        await notify_stale_snapshot_blocked(alert, portfolio, generated, email, fcm_token, db)


async def _process_one_alert(
    row,
    db: AsyncSession,
    cache,
    composite_level: str,
    data_freshness: str,
    pending_alert_ids: set[uuid.UUID],
) -> bool:
    """AUTO 알림 1건 — 플랜을 생성해 알렸으면 True."""
    alert, portfolio, user_email, notification_email, fcm_token = row
    auto_execution_time = getattr(alert, "auto_execution_time", None)
    # 정기 적립(정액, 매수만)은 지정 시각에 서버가 잠들어 있었어도 그날 안에 늦게 실행한다(plans/163 A1).
    # 매도가 섞이는 일반 AUTO 리밸런싱은 지금처럼 ±4분 창만.
    dca = auto_execution_time is not None and is_dca_amount_mode(alert)
    in_window = is_alert_execution_time(auto_execution_time)
    late = dca and not in_window and is_auto_execution_due(auto_execution_time)
    if not (in_window or late):
        return False
    if already_fired_today(alert):
        return False
    # 실행 시각이 없는 알림은 장중 매 tick이 대상이라, 플랜 없이 끝난 평가도 그날 한 번으로 친다 —
    # 드리프트 없음·게이트 차단이면 claim을 남겨 같은 날 전체 분석을 5분마다 반복하지 않는다(plans/78 D1).
    # 정기 적립도 늦은 창이 하루 종일이라 같은 규칙 — 게이트 차단 알림이 5분마다 반복되지 않게 한다.
    once_per_day = auto_execution_time is None or dca
    # 시각 미지정 알림은 그날 첫 tick에 평가된다 — 다른 시장 시간(00:00 KST 미국장)에 국내 플랜을 만들면 leg가 만료되고
    # 당일 재생성도 막혀 적립이 통째로 빠진다. 이 포트폴리오의 시장이 열릴 때까지 평가를 미룬다(claim도 남기지 않음).
    # 정기 적립(정액)은 시각 창 안이든 늦은 실행이든 시장 조건이 없다 — 닫힌 시장 몫의 leg는 다음 개장까지 기한을
    # 미룬다(plan_generation, plans/165 A).
    if auto_execution_time is None and not _any_portfolio_market_open(portfolio):
        return False
    claim_key = rebalancing_auto_claim_key(alert.id, today_kst().isoformat())
    if once_per_day and await get_durable(db, claim_key) is not None:
        return False
    # 스케줄 준수 — BOTH는 매일 드리프트 체크, DRIFT_ONLY/SCHEDULE_ONLY는 스케줄일에만(NOTIFY 경로
    # alert_check._should_skip_by_schedule와 동일 규칙). 도입 시점부터 이 체크가 빠져 있어 "매월 25일"
    # 정기 적립식 자동매수(임계값 0.5%)가 사실상 매 거래일 실행될 수 있었다(2026-09-26 수정).
    trigger_condition = getattr(alert, "trigger_condition", None) or "DRIFT_ONLY"
    if trigger_condition != "BOTH" and not is_auto_schedule_day(alert):
        return False

    email = notification_email or user_email

    # 시장 신호 게이트 — 계획 생성 시점에 확인한다. 매수 실행 직전(1분 간격 job)에도
    # 재확인한다(rebalancing_plan_buy_execution.py) — 대기시간 동안 상황이 바뀔 수 있어서다.
    market_mode = getattr(alert, "market_condition_mode", "DISABLED")
    tactical_regime = await tactical_regime_for_gate(alert, db)
    if is_market_signal_blocking_auto_mode(market_mode, composite_level, data_freshness, tactical_regime):
        logger.info(
            "rebalancing_auto_skipped_market_signal",
            alert_id=str(alert.id),
            composite_level=composite_level,
            data_freshness=data_freshness,
        )
        blocked_by_signal = MarketSignalGateBlocked(
            composite_level=composite_level,
            market_condition_mode=market_mode,
            data_freshness=data_freshness,
            tactical_regime=tactical_regime,
        )
        await notify_market_signal_gate_blocked(alert, portfolio, blocked_by_signal, email, fcm_token, db)
        if once_per_day:
            await claim_durable(db, claim_key, TTL_REBALANCING_AUTO_CLAIM)
        return False

    # 이미 대기 중인 플랜이 있으면(취소/승인 대기) 중복 생성하지 않는다.
    if alert.id in pending_alert_ids:
        return False

    # 메모리의 last_triggered_at·pending 확인은 같은 프로세스 안에서만 유효하다 — 배포가 겹친 다른 인스턴스와
    # 같은 tick에 둘 다 통과할 수 있어 DB에서 원자적으로 선점한다. 플랜을 만든 경우(실행 시각이 없는 알림은
    # 플랜 없이 평가를 마친 경우도)에만 claim을 남긴다.
    if not await claim_durable(db, claim_key, TTL_REBALANCING_AUTO_CLAIM):
        logger.info("rebalancing_auto_claim_held", alert_id=str(alert.id))
        return False

    try:
        generated = await build_pending_plan_for_alert(
            alert, portfolio, db, composite_level, cache=cache, enforce_snapshot_max_age=True
        )
    except Exception:
        # 생성 중 실패 — 다음 tick에 재시도할 수 있게 claim을 푼다. 플랜이 commit된 뒤의 실패라면
        # last_triggered_at이 같은 트랜잭션으로 저장돼 already_fired_today가 막는다.
        await db.rollback()
        await delete_durable(db, claim_key)
        raise

    if not isinstance(generated, tuple):
        # 게이트 차단·생성할 주문 없음 — 지정 시각 알림은 다음 tick(±4분 창)에 다시 평가하고, 시각 없는 알림은
        # 그날 평가를 마친 것으로 claim을 유지한다. 수동 실행과의 락 경합은 평가가 아니므로 항상 푼다.
        # 미동기화·동기화 오래됨도 평가를 마친 게 아니다 — 동기화 후 같은 날 다시 평가할 수 있게 claim을 남기지 않는다.
        # 정기 적립은 지정일 하루만 대상이라 남기면 안내를 보고 동기화해도 그달 회차가 빠진다(안내는 하루 1회 dedup)
        if not once_per_day or isinstance(
            generated, PlanGenerationInProgress | UsdRateUnavailable | SyncRequiredAfterExecution | SnapshotTooStale
        ):
            await delete_durable(db, claim_key)
        await _notify_generation_blocked(generated, alert, portfolio, email, fcm_token, db)
        return False

    plan_obj, buy_tokens, sell_tokens = generated
    await notify_plan_generated(
        plan_obj, alert, portfolio, buy_tokens, sell_tokens, email, fcm_token, composite_level, db
    )
    # 항목마다 커밋한다 — 다음 알림이 실패해 rollback되면 이번 알림의 이력·상태까지 사라진다
    await db.commit()
    return True
