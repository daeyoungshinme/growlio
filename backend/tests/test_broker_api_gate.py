"""운영 서버의 키움 API 차단(plans/173 A) — 동기화·주문·승인·취소·잔고·키 확인을 막고 AUTO leg는 로컬 서버에 맡긴다.

운영(Render)은 키움에 IP를 등록할 수 없어(8050) `KIWOOM_SYNC_ENABLED=false`다. 같은 DB를 쓰는 로컬 PC 서버가
키움을 맡는데, 운영이 AUTO leg를 먼저 집으면 FAILED·실패 알림이 나가 결과가 서버 경쟁에 달렸다.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.exceptions import ConflictError
from app.services.accounts import broker_api_gate as gate
from app.services.rebalancing import plan_execution as svc_exec
from tests.api_helpers import make_mock_db, make_user, setup_app


@pytest.fixture
def paused(monkeypatch):
    monkeypatch.setattr(settings, "kiwoom_sync_enabled", False)


def _leg(**overrides) -> SimpleNamespace:
    values = {
        "id": uuid.uuid4(),
        "plan_id": uuid.uuid4(),
        "status": "PENDING",
        "token_consumed_at": None,
        "market": "US",
        "fx_retry_until": None,
        "side": "BUY",
        "items": [],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class TestGate:
    @pytest.mark.asyncio
    async def test_allowed_server_never_queries(self):
        db = MagicMock()
        db.scalar = AsyncMock()
        assert await gate.any_broker_api_paused(db, uuid.uuid4(), [uuid.uuid4()]) is False
        db.scalar.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_paused_server_counts_users_kiwoom_accounts(self, paused):
        db = MagicMock()
        db.scalar = AsyncMock(return_value=1)
        account_id = uuid.uuid4()

        assert await gate.any_broker_api_paused(db, uuid.uuid4(), [str(account_id), None, "not-a-uuid"]) is True
        sql = str(db.scalar.await_args.args[0])
        assert "user_id" in sql
        assert "data_source" in sql

    @pytest.mark.asyncio
    async def test_no_valid_ids_skips_query(self, paused):
        db = MagicMock()
        db.scalar = AsyncMock()
        assert await gate.any_broker_api_paused(db, uuid.uuid4(), [None, "bad"]) is False
        db.scalar.assert_not_awaited()

    def test_ensure_raises_only_for_paused_source(self, paused):
        gate.ensure_broker_api_available(SimpleNamespace(data_source="KIS_API"))
        with pytest.raises(ConflictError, match="로컬 PC"):
            gate.ensure_broker_api_available(SimpleNamespace(data_source="KIWOOM_API"))


class TestLegPausedCheck:
    @pytest.mark.asyncio
    async def test_collects_plan_and_item_accounts(self, paused):
        item_account = str(uuid.uuid4())
        leg = _leg(items=[SimpleNamespace(account_id=item_account)])
        plan = SimpleNamespace(account_id=uuid.uuid4(), user_id=uuid.uuid4())
        db = MagicMock()
        db.refresh = AsyncMock()
        check = AsyncMock(return_value=True)

        with patch.object(gate, "any_broker_api_paused", new=check):
            assert await svc_exec._leg_broker_api_paused(leg, plan, db) is True

        assert check.await_args.args[1] == plan.user_id
        assert list(check.await_args.args[2]) == [plan.account_id, item_account]

    @pytest.mark.asyncio
    async def test_allowed_server_skips_refresh(self):
        db = MagicMock()
        db.refresh = AsyncMock()
        assert await svc_exec._leg_broker_api_paused(_leg(), SimpleNamespace(), db) is False
        db.refresh.assert_not_awaited()


class TestDueBuyLegLeftToLocalServer:
    @pytest.mark.asyncio
    async def test_paused_leg_stays_pending_without_claim(self):
        leg = _leg()
        db = MagicMock()
        db.commit = AsyncMock()
        db.rollback = AsyncMock()
        db.get = AsyncMock(return_value=SimpleNamespace(id=leg.plan_id, user_id=uuid.uuid4(), alert_id=None))
        execute = AsyncMock()

        with (
            patch.object(svc_exec, "_lock_leg", new=AsyncMock(return_value=leg)),
            patch("app.utils.market_hours.is_us_market_open", return_value=True),
            patch.object(svc_exec, "_leg_broker_api_paused", new=AsyncMock(return_value=True)),
            patch.object(svc_exec, "_execute_leg", new=execute),
        ):
            processed = await svc_exec._run_due_buy_leg(leg.id, datetime.now(tz=UTC), "GREEN", "FRESH", db, None)

        assert processed is False
        assert leg.status == "PENDING"
        assert leg.token_consumed_at is None
        execute.assert_not_awaited()
        db.rollback.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_paused_leg_still_expires_with_local_notice(self):
        leg = _leg(market="KR")
        plan = SimpleNamespace(id=leg.plan_id, user_id=uuid.uuid4())
        db = MagicMock()
        db.commit = AsyncMock()
        db.get = AsyncMock(return_value=plan)
        notify = AsyncMock()

        with (
            patch.object(svc_exec, "_lock_leg", new=AsyncMock(return_value=leg)),
            patch("app.utils.market_hours.is_korean_market_open", return_value=False),
            patch.object(svc_exec, "save_alert_history", new=AsyncMock()),
            patch.object(svc_exec, "_leg_broker_api_paused", new=AsyncMock(return_value=True)),
            patch.object(svc_exec, "_notify_buy_leg_expired", new=notify),
        ):
            processed = await svc_exec._run_due_buy_leg(leg.id, datetime.now(tz=UTC), "GREEN", "FRESH", db, None)

        assert processed is True
        assert leg.status == "EXPIRED"
        notify.assert_awaited_once_with(plan, "KR", db, local_only=True)


class TestApproveBlockedBeforeClaim:
    @pytest.mark.asyncio
    async def test_paused_approval_does_not_consume_leg(self, paused):
        leg = _leg(side="SELL")
        db = MagicMock()
        db.get = AsyncMock(return_value=SimpleNamespace(id=leg.plan_id))
        claim = AsyncMock()

        with (
            patch.object(svc_exec, "_leg_broker_api_paused", new=AsyncMock(return_value=True)),
            patch.object(svc_exec, "_lock_and_claim", new=claim),
            pytest.raises(ConflictError, match="로컬 PC"),
        ):
            await svc_exec.approve_sell_leg(leg, db, None, "EMAIL")

        claim.assert_not_awaited()
        assert leg.token_consumed_at is None


class TestFxWaitRecheckSkipsPaused:
    @pytest.mark.asyncio
    async def test_paused_leg_is_not_queried(self):
        from app.services.rebalancing import plan_fx_wait

        leg = _leg(status="WAITING_FX")
        plan = SimpleNamespace(id=leg.plan_id, user_id=uuid.uuid4(), alert_id=None)
        db = MagicMock()
        db.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[(leg.id,)])))
        db.get = AsyncMock(side_effect=[leg, plan])
        shortfall = AsyncMock()
        lock = AsyncMock()

        with (
            patch("app.utils.market_hours.is_us_market_open", return_value=True),
            patch.object(svc_exec, "_fx_wait_past_deadline", return_value=False),
            patch.object(svc_exec, "_leg_broker_api_paused", new=AsyncMock(return_value=True)),
            patch.object(svc_exec, "_usd_shortfall_for_leg", new=shortfall),
            patch.object(svc_exec, "_lock_leg", new=lock),
        ):
            processed = await plan_fx_wait.recheck_fx_waiting_legs(db, None)

        assert processed == 0
        shortfall.assert_not_awaited()
        lock.assert_not_awaited()


class TestManualExecutionAllOrNothing:
    @pytest.mark.asyncio
    async def test_one_paused_account_blocks_every_order(self, paused):
        from app.schemas.rebalancing import ExecutionOrderItem
        from app.services.rebalancing import execution_service

        orders = [
            ExecutionOrderItem(ticker="005930", name="A", market="KOSPI", side="BUY", quantity=1, account_id=str(a))
            for a in (uuid.uuid4(), uuid.uuid4())
        ]
        group = AsyncMock()

        with (
            patch.object(execution_service, "any_broker_api_paused", new=AsyncMock(return_value=True)),
            patch.object(execution_service, "_execute_account_group", new=group),
            pytest.raises(ConflictError, match="로컬 PC"),
        ):
            await execution_service.execute_rebalancing(uuid.uuid4(), None, orders, MagicMock(), None)

        group.assert_not_awaited()


class TestCancelAndBalanceBlocked:
    @pytest.mark.asyncio
    async def test_cancel_token_not_issued(self, paused):
        from app.services.rebalancing import order_cancel_service

        getter = AsyncMock()
        account = SimpleNamespace(id=uuid.uuid4(), asset_type="STOCK_KIWOOM", data_source="KIWOOM_API")
        with (
            patch.object(order_cancel_service, "kiwoom_get_access_token", new=getter),
            pytest.raises(ConflictError),
        ):
            await order_cancel_service._get_broker_token(
                SimpleNamespace(is_mock=False), account, uuid.uuid4(), MagicMock(), None
            )
        getter.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_live_balance_not_fetched(self, paused):
        from app.services.rebalancing import broker_balance_service

        account = SimpleNamespace(id=uuid.uuid4(), asset_type="STOCK_KIWOOM", data_source="KIWOOM_API")
        with (
            patch.object(broker_balance_service, "KiwoomProvider") as provider,
            pytest.raises(ConflictError, match="조회"),
        ):
            await broker_balance_service.fetch_broker_balance(account, None)
        provider.assert_not_called()


class TestVerifyKiwoomBlocked:
    def test_returns_409_without_calling_kiwoom(self, paused, override_settings):
        app = setup_app(make_user(), make_mock_db())
        service = AsyncMock()
        with (
            patch("app.api.v1.assets._verify_kiwoom_credentials_service", new=service),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(
                "/api/v1/assets/verify-kiwoom-credentials",
                json={"kiwoom_app_key": "k", "kiwoom_app_secret": "s", "is_mock": False},
            )

        assert resp.status_code == 409
        assert "로컬 PC" in resp.json()["detail"]
        service.assert_not_awaited()
