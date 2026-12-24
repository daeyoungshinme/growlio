"""알림 수신함(plans/261 D) — 링크 재료 저장, 새 알림 판정, 확인 처리."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.models.alert import AlertHistory
from app.services.alerts import alert_inbox_service as inbox
from app.services.alerts.alert_service import apply_alert_trigger, save_alert_history
from tests.api_helpers import make_mock_db, make_user, setup_app


def _row(created_at: datetime, **over):
    fields = {
        "id": uuid.uuid4(),
        "alert_type": "REBALANCING",
        "message": "m",
        "created_at": created_at,
        "push_type": None,
        "push_data": None,
    }
    return SimpleNamespace(**{**fields, **over})


class TestSaveLinkMaterial:
    async def test_save_keeps_push_type_and_data(self):
        db = make_mock_db()
        await save_alert_history(
            db, uuid.uuid4(), "DCA_MISSED", "빠진 적립", push_type="DCA_MISSED", push_data={"portfolio_id": "p1"}
        )
        row = db.add.call_args.args[0]
        assert isinstance(row, AlertHistory)
        assert row.push_type == "DCA_MISSED"
        assert row.push_data == {"portfolio_id": "p1"}

    async def test_empty_push_data_is_null(self):
        db = make_mock_db()
        await save_alert_history(db, uuid.uuid4(), "REBALANCING", "m", push_data={})
        assert db.add.call_args.args[0].push_data is None

    async def test_trigger_splits_type_out_of_push_data(self):
        """환율·주가 알림은 푸시 data에 type이 함께 있다 — type은 push_type으로, 나머지만 push_data로."""
        db = make_mock_db()
        alert = SimpleNamespace(user_id=uuid.uuid4(), trigger_count=0, max_trigger_count=3, is_active=True)
        await apply_alert_trigger(db, alert, "EXCHANGE_RATE", "m", {"type": "FX_PLAN", "need_id": "n1"})
        row = db.add.call_args.args[0]
        assert (row.push_type, row.push_data) == ("FX_PLAN", {"need_id": "n1"})

    async def test_dispatch_saves_push_type_and_data(self):
        from app.services.alerts._dispatch import dispatch_dual_channel_alert

        db = make_mock_db()
        with patch("app.services.alerts._dispatch.send_push_safely", AsyncMock(return_value=True)):
            sent = await dispatch_dual_channel_alert(
                db,
                uuid.uuid4(),
                event_prefix="x",
                alert_type="DCA_MISSED",
                history_message="m",
                send_email=AsyncMock(return_value=False),
                push_title="t",
                push_body="b",
                push_type="DCA_MISSED",
                fcm_token="tok",
                push_data={"portfolio_id": "p1"},
            )
        assert sent
        row = db.add.call_args.args[0]
        assert (row.push_type, row.push_data) == ("DCA_MISSED", {"portfolio_id": "p1"})


class TestUnread:
    async def test_rows_after_seen_at_are_unread(self):
        seen = datetime(2026, 12, 20, tzinfo=UTC)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=seen)
        db.execute.return_value.scalars.return_value.all.return_value = [
            _row(seen + timedelta(hours=1)),
            _row(seen - timedelta(hours=1)),
        ]
        items = await inbox.list_inbox(uuid.uuid4(), db)
        assert [i["unread"] for i in items] == [True, False]

    async def test_never_seen_counts_only_recent_days(self):
        """확인 기록이 없으면 최근 7일만 새 알림 — 옛 이력 전체에 점이 뜨지 않게."""
        now = datetime.now(UTC)
        db = make_mock_db()
        db.execute.return_value.scalars.return_value.all.return_value = [
            _row(now - timedelta(days=1)),
            _row(now - timedelta(days=inbox.UNSEEN_DEFAULT_DAYS + 1)),
        ]
        items = await inbox.list_inbox(uuid.uuid4(), db)
        assert [i["unread"] for i in items] == [True, False]

    async def test_count_is_capped_subquery(self):
        db = make_mock_db()
        db.scalar = AsyncMock(side_effect=[None, 7])
        assert await inbox.count_unread(uuid.uuid4(), db) == 7
        stmt = str(db.scalar.await_args_list[1].args[0])
        assert "count" in stmt.lower()
        assert "LIMIT" in stmt.upper()


class TestMarkSeen:
    async def test_mark_seen_sets_now_and_is_idempotent(self):
        settings = SimpleNamespace(alerts_seen_at=None)
        db = make_mock_db()
        with patch.object(inbox, "get_or_create_settings", AsyncMock(return_value=settings)):
            first = await inbox.mark_seen(uuid.uuid4(), db)
            second = await inbox.mark_seen(uuid.uuid4(), db)
        assert first is not None
        assert second >= first
        assert db.commit.await_count == 2

    async def test_mark_seen_never_moves_back(self):
        future = datetime.now(UTC) + timedelta(hours=1)
        settings = SimpleNamespace(alerts_seen_at=future)
        with patch.object(inbox, "get_or_create_settings", AsyncMock(return_value=settings)):
            assert await inbox.mark_seen(uuid.uuid4(), make_mock_db()) == future


class TestInboxApi:
    def test_history_has_inbox_fields(self, override_settings):
        db = make_mock_db()
        db.execute.return_value.scalars.return_value.all.return_value = [
            _row(datetime.now(UTC), push_type="DCA_MISSED", push_data={"portfolio_id": "p1"})
        ]
        app = setup_app(make_user(), db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/alerts/history")
        assert resp.status_code == 200
        item = resp.json()[0]
        assert item["push_type"] == "DCA_MISSED"
        assert item["push_data"] == {"portfolio_id": "p1"}
        assert item["unread"] is True

    def test_unread_count(self, override_settings):
        app = setup_app(make_user(), make_mock_db())
        with (
            patch("app.api.v1.alerts.count_unread", AsyncMock(return_value=3)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/alerts/unread-count")
        assert resp.status_code == 200
        assert resp.json() == {"count": 3}

    def test_seen(self, override_settings):
        seen = datetime(2026, 12, 24, 13, tzinfo=UTC)
        app = setup_app(make_user(), make_mock_db())
        with (
            patch("app.api.v1.alerts.mark_seen", AsyncMock(return_value=seen)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post("/api/v1/alerts/seen")
        assert resp.status_code == 200
        assert resp.json()["seen_at"].startswith("2026-12-24T13:00")
