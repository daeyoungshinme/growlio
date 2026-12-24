"""수신함 이력의 링크 재료(plans/264) — 리밸런싱 계획 이력도 푸시와 같은 화면을 열게 push_type·push_data를 저장."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.rebalancing import plan_execution
from app.services.rebalancing.alert_check import alert_push_data


def test_alert_push_data_matches_push_rule():
    pid = uuid.uuid4()
    assert alert_push_data(pid, 2, False) == {"type": "REBALANCING", "portfolio_id": str(pid)}
    assert alert_push_data(pid, 0, False) == {"type": "REBALANCING", "portfolio_id": str(pid)}  # 정기 보고
    assert alert_push_data(pid, 0, True) == {"type": "MARKET_SIGNAL"}  # 복합신호 단독


def test_plan_push_data():
    pid = uuid.uuid4()
    assert plan_execution._plan_push_data(SimpleNamespace(portfolio_id=pid)) == {"portfolio_id": str(pid)}
    assert plan_execution._plan_push_data(SimpleNamespace(portfolio_id=None)) is None
    assert plan_execution._plan_push_data(None) is None


@pytest.mark.asyncio
async def test_fx_wait_expiry_history_links_to_plan():
    """환전 대기 만료 이력 — 예전엔 push_type 없이 REBALANCING만 남아 수신함이 진단 탭을 열었다."""
    pid = uuid.uuid4()
    plan = SimpleNamespace(user_id=uuid.uuid4(), portfolio_id=pid)
    leg = SimpleNamespace(plan_id=uuid.uuid4(), status="WAITING_FX", error_message=None)
    db = MagicMock()
    db.commit = AsyncMock()
    with (
        patch.object(plan_execution, "save_alert_history", new=AsyncMock()) as save,
        patch.object(plan_execution, "_decide_leg"),
        patch("app.services.rebalancing.plan_notifications.notify_dca_fx_wait_expired", new=AsyncMock()),
    ):
        await plan_execution._expire_fx_waiting_leg(leg, plan, db)
    kwargs = save.await_args.kwargs
    assert kwargs["push_type"] == "REBALANCING_PLAN_EXPIRED"
    assert kwargs["push_data"] == {"portfolio_id": str(pid)}
