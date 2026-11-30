"""리밸런싱 알림 저장 시 `auto_enabled_at` 기록(plans/161 B).

홈 "자동 실행 빠짐"은 이 시각부터 날짜를 센다 — AUTO가 새로 시작될 때만 다시 찍고, 무관한 필드 변경엔 유지한다.
"""

import uuid
from datetime import UTC, datetime

import pytest

from app.api.v1.rebalancing_alerts import _apply_alert_fields
from app.models.alert import RebalancingAlert
from app.schemas.rebalancing import RebalancingAlertCreate

_OLD = datetime(2026, 1, 1, tzinfo=UTC)


def _body(**overrides) -> RebalancingAlertCreate:
    return RebalancingAlertCreate(portfolio_id=uuid.uuid4(), **overrides)


def _saved(**overrides) -> RebalancingAlert:
    """이미 저장된 AUTO 알림 — 본문 기본값과 같은 실행 조건."""
    alert = RebalancingAlert(user_id=uuid.uuid4(), portfolio_id=uuid.uuid4(), alert_scope="AGGREGATE")
    _apply_alert_fields(alert, _body(mode="AUTO"))
    alert.auto_enabled_at = _OLD
    for key, value in overrides.items():
        setattr(alert, key, value)
    return alert


def test_new_auto_alert_records_start():
    alert = RebalancingAlert(user_id=uuid.uuid4(), portfolio_id=uuid.uuid4(), alert_scope="AGGREGATE")
    _apply_alert_fields(alert, _body(mode="AUTO"))
    assert alert.auto_enabled_at is not None


def test_notify_alert_does_not_record_start():
    alert = RebalancingAlert(user_id=uuid.uuid4(), portfolio_id=uuid.uuid4(), alert_scope="AGGREGATE")
    _apply_alert_fields(alert, _body(mode="NOTIFY"))
    assert alert.auto_enabled_at is None


@pytest.mark.parametrize(
    ("saved", "body"),
    [
        ({"mode": "NOTIFY"}, {}),  # NOTIFY → AUTO
        ({"is_active": False}, {}),  # 꺼진 알림 다시 켬
        ({}, {"auto_execution_time": "10:00"}),  # 실행 시각 변경
        ({}, {"trigger_condition": "BOTH"}),
        ({}, {"schedule_type": "MONTHLY", "schedule_day_of_month": 5}),
    ],
)
def test_restart_resets_start(saved, body):
    alert = _saved(**saved)
    _apply_alert_fields(alert, _body(mode="AUTO", **body))
    assert alert.auto_enabled_at is not None
    assert alert.auto_enabled_at > _OLD


def test_unrelated_change_keeps_start():
    alert = _saved()
    _apply_alert_fields(alert, _body(mode="AUTO", threshold_pct=7.0, buy_wait_minutes=30))
    assert alert.auto_enabled_at == _OLD
