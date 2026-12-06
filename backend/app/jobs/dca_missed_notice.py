"""정기 적립 자동매수 빠짐 알림 Job — 08~21시 매시 20·50분 (plans/163 A2).

정기 적립(정액·매수만)은 지정 시각에 서버가 잠들어 있었어도 그날 장중에 늦게 실행된다(`rebalancing_auto_execution`).
그래도 그날 장이 끝날 때까지 서버가 멈춰 있었으면 그 달 적립이 빠진다. 홈 `AUTOMATION_PAUSED`는 앱을 열어야 보이므로,
최근 며칠 안에 빠진 날을 알림 하나로 알린다.

- 판정: `scheduler_health_service.missed_auto_run_days` — 잡과 같은 tick 조건(늦은 창 포함)을 다시 세운다.
- 중복 방지: 알림·날짜별 `claim_durable`로 **발송 전에** 선점한다. Render와 GitHub Actions 백업(`jobs/cli.py`)이 같은
  날 함께 돌 수 있어서다. 두 채널 모두 실패하면 선점을 풀어 다음 실행이 다시 시도한다.
- 처음 배포했을 때 일주일 전 빠짐까지 한꺼번에 보내지 않도록 최근 `RECENT_DAYS`일만 본다.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import AsyncSessionLocal, release_read_connection
from app.core.job_runner import report_job_failure
from app.jobs._job_helpers import run_alert_job, within_kst_hours
from app.models.alert import RebalancingAlert
from app.models.portfolio import Portfolio
from app.models.user import User, UserSettings
from app.services.alerts._dispatch import commit_after_send, dispatch_dual_channel_alert
from app.services.notifications.email_service import send_dca_missed_email
from app.services.rebalancing.plan_generation import is_dca_amount_mode
from app.services.scheduler_health_service import (
    get_scheduler_health,
    missed_auto_run_days,
    portfolio_market_groups,
)
from app.utils.cache_keys import CacheStoreType
from app.utils.durable_state import claim_durable, delete_durable
from app.utils.kst import today_kst

logger = structlog.get_logger()

ALERT_TYPE = "DCA_MISSED"
RECENT_DAYS = 3
NOTICE_HOURS = (8, 21)
_DEDUP_TTL = 40 * 24 * 3600
_WEEKDAY_LABELS = "월화수목금토일"


def dedup_key(alert_id: uuid.UUID, day: date) -> str:
    return f"dca_missed:{alert_id}:{day.isoformat()}"


def day_label(d: date) -> str:
    return f"{d.month}월 {d.day}일({_WEEKDAY_LABELS[d.weekday()]})"


async def run_dca_missed_notice() -> None:
    """08~21시 매시 20·50분 KST — 서버 중단으로 빠진 정기 적립 자동매수를 알린다."""
    if not within_kst_hours(*NOTICE_HOURS):
        return
    await run_alert_job(_run, "dca_missed_notice_job", needs_cache=True)


async def _run(db: AsyncSession, _cache: CacheStoreType) -> None:
    health = await get_scheduler_health(db)
    if not health.outages:
        return
    rows = (
        await db.execute(
            select(RebalancingAlert, Portfolio, User.email, UserSettings.notification_email, UserSettings.fcm_token)
            .join(Portfolio, Portfolio.id == RebalancingAlert.portfolio_id)
            .join(User, User.id == RebalancingAlert.user_id)
            .outerjoin(UserSettings, UserSettings.user_id == RebalancingAlert.user_id)
            .where(
                RebalancingAlert.is_active == True,
                RebalancingAlert.mode == "AUTO",
                User.is_active == True,
            )
            .options(selectinload(Portfolio.items))
        )
    ).all()
    now = datetime.now(UTC)
    window_start = now - timedelta(days=health.window_days)
    oldest = today_kst() - timedelta(days=RECENT_DAYS)
    targets: list[tuple[RebalancingAlert, Portfolio, str, str | None, date]] = []
    for alert, portfolio, email, notification_email, fcm_token in rows:
        if not is_dca_amount_mode(alert):
            continue
        groups = portfolio_market_groups(portfolio)
        for day in missed_auto_run_days(alert, groups, health.outages, now, window_start):
            if day >= oldest:
                targets.append((alert, portfolio, notification_email or email, fcm_token, day))
    # 발송은 항목별 세션 — 바깥 세션이 발송 루프 내내 커넥션을 쥐지 않게 한다(plans/159 D1)
    await release_read_connection(db)
    for alert, portfolio, to_email, fcm_token, day in targets:
        try:
            async with AsyncSessionLocal() as item_db:
                await _notify(item_db, alert, portfolio, to_email, fcm_token, day)
        except Exception as e:
            report_job_failure("dca_missed_notice_alert_failed", e, alert_id=str(alert.id))


async def _notify(
    db: AsyncSession,
    alert: RebalancingAlert,
    portfolio: Portfolio,
    to_email: str,
    fcm_token: str | None,
    day: date,
) -> None:
    key = dedup_key(alert.id, day)
    if not await claim_durable(db, key, _DEDUP_TTL):
        return
    label = day_label(day)
    sent = False
    try:
        sent = await dispatch_dual_channel_alert(
            db,
            alert.user_id,
            event_prefix="dca_missed",
            alert_type=ALERT_TYPE,
            history_message=f"[{portfolio.name}] {label} 정기 적립 자동매수가 서버 중단으로 실행되지 않았어요",
            send_email=lambda: send_dca_missed_email(to_email, portfolio.name, label),
            push_title="정기 적립 자동매수가 빠졌어요",
            push_body=f"{label} {portfolio.name} — 서버 중단으로 실행되지 않았어요. 리밸런싱에서 지금 실행할 수 있어요",
            push_type=ALERT_TYPE,
            fcm_token=fcm_token,
            push_data={"portfolio_id": str(portfolio.id)},
            commit=False,
        )
    finally:
        if not sent:
            await db.rollback()
            await delete_durable(db, key)
    if sent:
        await commit_after_send(db, "dca_missed_history_commit_failed", alert_id=str(alert.id))
        logger.info("dca_missed_notified", alert_id=str(alert.id), day=day.isoformat())
