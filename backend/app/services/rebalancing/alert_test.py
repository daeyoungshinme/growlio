"""리밸런싱 자동화 알림 즉시 테스트 발송."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.job_runner import report_handled_failure
from app.models.alert import RebalancingAlert
from app.services.alerts.alert_service import save_alert_history
from app.services.rebalancing._alert_queries import alert_scope_filter, alert_with_recipient_stmt
from app.services.rebalancing.alert_scope import analyze_alert_overview, load_alert_overview
from app.services.rebalancing.drift_rule import alert_relative_threshold
from app.services.rebalancing.order_builder import build_alert_order_preview
from app.services.rebalancing.service import filter_drifting_items

__all__ = ["send_test_rebalancing_alert"]


async def send_test_rebalancing_alert(
    portfolio_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    account_id: uuid.UUID | None = None,
    cache: Any = None,
) -> dict[str, bool]:
    """리밸런싱 자동화 알림을 즉시 테스트 발송한다.

    스케줄/드리프트 조건 및 시장 신호 게이트를 무시하고 현재 포트폴리오 데이터로 발송.
    `account_id`는 portfolio.alert_scope == PER_ACCOUNT일 때 어느 계좌 전용 알림 행을
    테스트할지 지정한다(AGGREGATE면 무시하고 alert_scope == "AGGREGATE" 행을 조회).
    반환: {"email_sent": bool, "push_sent": bool}
    """
    from app.services.alerts._dispatch import send_push_safely
    from app.services.notifications.email_service import send_rebalancing_alert

    result = await db.execute(
        alert_with_recipient_stmt().where(
            RebalancingAlert.portfolio_id == portfolio_id,
            RebalancingAlert.user_id == user_id,
            alert_scope_filter(account_id),
        )
    )
    row = result.first()
    if not row:
        raise ValueError("알림 설정을 찾을 수 없습니다")

    alert, portfolio, user_email, notification_email, fcm_token = row
    email = notification_email or user_email
    threshold = float(alert.threshold_pct)

    items_to_show: list = []
    drifting: list = []
    ticker_account_map: dict[str, list] = {}
    try:
        overview = await load_alert_overview(alert, portfolio, db, cache)
        analysis = analyze_alert_overview(portfolio, overview)
        drifting = filter_drifting_items(analysis.items, threshold, alert_relative_threshold(alert))
        items_to_show = analysis.items
        ticker_account_map = analysis.ticker_account_map
    except Exception as exc:
        # logger.error만으로는 Sentry에 안 간다 — 빈 목록으로 발송되는 실패를 알 수 있게 보고한다(plans/195)
        report_handled_failure("test_rebalancing_alert_analysis_failed", exc, portfolio_id=str(portfolio_id))

    order_preview_items = build_alert_order_preview(alert, drifting, ticker_account_map)

    email_sent = False
    try:
        email_sent = await send_rebalancing_alert(
            to_email=email,
            portfolio_name=portfolio.name,
            threshold_pct=threshold,
            relative_threshold_pct=alert_relative_threshold(alert),
            items_to_show=items_to_show,
            drifting_count=len(drifting),
            is_scheduled_report=False,
            schedule_type=getattr(alert, "schedule_type", "DAILY"),
            is_test=True,
            order_preview_items=order_preview_items,
            portfolio_id=str(portfolio.id),
        )
    except Exception as exc:
        report_handled_failure("test_rebalancing_alert_email_failed", exc, portfolio_id=str(portfolio_id))

    drift_info = f"{len(drifting)}개 종목이 ±{threshold:.1f}% 이상 이탈" if drifting else "현재 이탈 없음"
    push_sent = await send_push_safely(
        user_id,
        title=f"[테스트] 리밸런싱 알림 — {portfolio.name}",
        body=f"테스트 알림입니다. {drift_info}.",
        fcm_token=fcm_token,
        data={"type": "REBALANCING", "portfolio_id": str(portfolio.id)},
        failure_event="test_rebalancing_alert_push_failed",
        portfolio_id=str(portfolio_id),
    )

    await save_alert_history(
        db,
        user_id,
        "REBALANCING",
        f"[테스트] 리밸런싱 알림: {portfolio.name}",
        push_type="REBALANCING",
        push_data={"portfolio_id": str(portfolio.id)},
    )
    await db.commit()

    return {"email_sent": email_sent, "push_sent": push_sent}
