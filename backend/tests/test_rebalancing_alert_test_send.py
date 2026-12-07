"""리밸런싱 알림 즉시 테스트 발송(`alert_test.send_test_rebalancing_alert`) — plans/195."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.rebalancing.alert_test import send_test_rebalancing_alert

_MOD = "app.services.rebalancing.alert_test"


def _db(row):
    db = MagicMock()
    result = MagicMock()
    result.first.return_value = row
    db.execute = AsyncMock(return_value=result)
    db.commit = AsyncMock()
    return db


def _row(notification_email=None):
    alert = SimpleNamespace(threshold_pct=5, relative_threshold_pct=None, schedule_type="WEEKLY")
    portfolio = SimpleNamespace(id=uuid.uuid4(), name="연금")
    return (alert, portfolio, "user@example.com", notification_email, "fcm-token")


def _patches(*, overview_exc=None, email=None, drifting=("A",)):
    analysis = SimpleNamespace(items=["A", "B"], ticker_account_map={"A": ["acc"]})
    return {
        "load": patch(f"{_MOD}.load_alert_overview", AsyncMock(side_effect=overview_exc, return_value={})),
        "analyze": patch(f"{_MOD}.analyze_alert_overview", return_value=analysis),
        "filter": patch(f"{_MOD}.filter_drifting_items", return_value=list(drifting)),
        "preview": patch(f"{_MOD}.build_alert_order_preview", return_value=[]),
        "history": patch(f"{_MOD}.save_alert_history", AsyncMock()),
        "report": patch(f"{_MOD}.report_handled_failure"),
        "email": patch(
            "app.services.notifications.email_service.send_rebalancing_alert",
            email or AsyncMock(return_value=True),
        ),
        "push": patch("app.services.alerts._dispatch.send_push_safely", AsyncMock(return_value=True)),
    }


async def _run(db, **kw):
    ps = _patches(**kw)
    mocks = {k: p.start() for k, p in ps.items()}
    try:
        result = await send_test_rebalancing_alert(uuid.uuid4(), uuid.uuid4(), db)
    finally:
        for p in ps.values():
            p.stop()
    return result, mocks


async def test_missing_alert_raises():
    with pytest.raises(ValueError, match="알림 설정을 찾을 수 없습니다"):
        await send_test_rebalancing_alert(uuid.uuid4(), uuid.uuid4(), _db(None))


async def test_sends_to_notification_email_and_push_with_drift_count():
    db = _db(_row(notification_email="alerts@example.com"))
    result, m = await _run(db)
    assert result == {"email_sent": True, "push_sent": True}
    kwargs = m["email"].call_args.kwargs
    assert kwargs["to_email"] == "alerts@example.com"
    assert kwargs["is_test"] is True
    assert kwargs["items_to_show"] == ["A", "B"]
    assert kwargs["drifting_count"] == 1
    assert "1개 종목이 ±5.0% 이상 이탈" in m["push"].call_args.kwargs["body"]
    m["history"].assert_awaited_once()
    db.commit.assert_awaited_once()
    m["report"].assert_not_called()


async def test_analysis_failure_is_reported_and_still_sends():
    """분석이 실패해도 빈 목록으로 발송하되 Sentry에 보고한다 — 예전엔 로그만 남아 몰랐다."""
    result, m = await _run(_db(_row()), overview_exc=RuntimeError("price down"))
    assert m["report"].call_args.args[0] == "test_rebalancing_alert_analysis_failed"
    assert m["email"].call_args.kwargs["items_to_show"] == []
    assert m["email"].call_args.kwargs["to_email"] == "user@example.com"
    assert "현재 이탈 없음" in m["push"].call_args.kwargs["body"]
    assert result["email_sent"] is True


async def test_email_failure_is_reported_and_push_still_sent():
    result, m = await _run(_db(_row()), email=AsyncMock(side_effect=RuntimeError("resend down")))
    assert result == {"email_sent": False, "push_sent": True}
    assert m["report"].call_args.args[0] == "test_rebalancing_alert_email_failed"
    m["push"].assert_awaited_once()
