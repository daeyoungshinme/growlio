"""alerts API 테스트 (GET/POST/DELETE /api/v1/alerts/...)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from tests.api_helpers import make_mock_db, make_user, setup_app


def _make_alert_orm(user_id):
    return SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        target_rate=1300.0,
        direction="BELOW",
        is_active=True,
        max_trigger_count=1,
        trigger_count=0,
        triggered_at=None,
        created_at=datetime.now(UTC),
    )


class TestExchangeRateAlerts:
    def test_list_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/alerts/exchange-rate")
        assert resp.status_code == 401

    def test_list_returns_200(self, override_settings):
        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/alerts/exchange-rate")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_create_exchange_rate_alert(self, override_settings):
        user = make_user()
        db = make_mock_db()

        alert_orm = _make_alert_orm(user.id)
        db.refresh = AsyncMock(side_effect=lambda obj: None)

        app = setup_app(user, db)
        payload = {"target_rate": 1300.0, "direction": "BELOW", "max_trigger_count": 1}

        from unittest.mock import patch

        with (
            TestClient(app, raise_server_exceptions=False) as client,
            patch("app.api.v1.exchange_rate_alerts.ExchangeRateAlert") as MockAlert,
            patch("app.api.v1.exchange_rate_alerts.count_user_alerts", AsyncMock(return_value=0)),
        ):
            instance = MagicMock()
            instance.id = alert_orm.id
            instance.user_id = user.id
            instance.target_rate = 1300.0
            instance.direction = "BELOW"
            instance.is_active = True
            instance.max_trigger_count = 1
            instance.trigger_count = 0
            instance.triggered_at = None
            instance.created_at = datetime.now(UTC)
            instance.source = "MANUAL"
            instance.planned_usd = None
            instance.portfolio_id = None
            instance.fx_need_id = None
            instance.fx_need_name = None
            MockAlert.return_value = instance
            resp = client.post("/api/v1/alerts/exchange-rate", json=payload)
        assert resp.status_code in (200, 201)

    def test_create_validates_target_rate(self, override_settings):
        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        payload = {"target_rate": -100.0, "direction": "BELOW"}
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post("/api/v1/alerts/exchange-rate", json=payload)
        assert resp.status_code == 422

    def test_delete_not_found(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/alerts/exchange-rate/{uuid.uuid4()}")
        assert resp.status_code == 404


class TestStockPriceAlerts:
    def test_list_stock_price_alerts(self, override_settings):
        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/alerts/stock-price")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_delete_stock_price_alert_not_found(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/alerts/stock-price/{uuid.uuid4()}")
        assert resp.status_code == 404


class TestAlertHistory:
    def test_list_alert_history_returns_200(self, override_settings):
        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/alerts/history")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_alert_type_filter_reaches_query(self, override_settings):
        """유형 필터(plans/212 D3) — 쿼리에 alert_type 조건이 붙는다."""
        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/alerts/history", params={"alert_type": "MONTHLY_REPORT"})
        assert resp.status_code == 200
        stmt = db.execute.await_args.args[0]
        assert "alert_history.alert_type" in str(stmt)

    def test_alert_type_too_long_is_422(self, override_settings):
        app = setup_app(make_user(), make_mock_db())
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/alerts/history", params={"alert_type": "X" * 41})
        assert resp.status_code == 422


class TestRebalancingAlerts:
    def test_list_rebalancing_alerts(self, override_settings):
        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/alerts/rebalancing")
        assert resp.status_code == 200

    def test_get_rebalancing_alert_not_found(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        portfolio_id = uuid.uuid4()
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get(f"/api/v1/alerts/rebalancing/{portfolio_id}")
        assert resp.status_code == 404


class TestExchangeRateAlertExtended:
    def test_reactivate_exchange_rate_alert_not_found(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(f"/api/v1/alerts/exchange-rate/{uuid.uuid4()}/reactivate")
        assert resp.status_code == 404

    def test_reactivate_exchange_rate_alert_success(self, override_settings):
        user = make_user()
        db = make_mock_db()
        alert_orm = SimpleNamespace(
            id=uuid.uuid4(),
            user_id=user.id,
            target_rate=1300.0,
            direction="BELOW",
            is_active=False,
            max_trigger_count=1,
            trigger_count=3,
            triggered_at=None,
            created_at=datetime.now(UTC),
        )
        db.scalar = AsyncMock(return_value=alert_orm)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(f"/api/v1/alerts/exchange-rate/{alert_orm.id}/reactivate")
        assert resp.status_code == 200
        assert alert_orm.is_active is True
        assert alert_orm.trigger_count == 0

    @pytest.mark.parametrize(("source", "cleared"), [("FX_PLAN", True), ("MANUAL", False)])
    def test_reactivate_fx_plan_alert_clears_triggered_at(self, override_settings, source, cleared):
        """발동한 계획 알림을 다시 켜면 미발동 계획 알림으로 — 계획 맞추기가 관리할 수 있게(plans/122 C7)."""
        user = make_user()
        db = make_mock_db()
        fired = datetime.now(UTC)
        alert_orm = SimpleNamespace(
            id=uuid.uuid4(),
            user_id=user.id,
            target_rate=1300.0,
            direction="BELOW",
            is_active=False,
            max_trigger_count=1,
            trigger_count=1,
            triggered_at=fired,
            created_at=datetime.now(UTC),
            source=source,
            planned_usd=100.0,
            portfolio_id=uuid.uuid4(),
        )
        db.scalar = AsyncMock(return_value=alert_orm)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(f"/api/v1/alerts/exchange-rate/{alert_orm.id}/reactivate")
        assert resp.status_code == 200
        assert (alert_orm.triggered_at is None) is cleared

    def test_delete_exchange_rate_alert_success(self, override_settings):
        user = make_user()
        db = make_mock_db()
        alert_orm = SimpleNamespace(
            id=uuid.uuid4(),
            user_id=user.id,
            target_rate=1300.0,
            direction="BELOW",
            is_active=True,
            max_trigger_count=1,
            trigger_count=0,
            triggered_at=None,
            created_at=datetime.now(UTC),
        )
        db.scalar = AsyncMock(return_value=alert_orm)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/alerts/exchange-rate/{alert_orm.id}")
        assert resp.status_code == 204


class TestRebalancingAlertExtended:
    def _make_rebalancing_alert_orm(self, user_id, portfolio_id):
        now = datetime.now(UTC)
        return SimpleNamespace(
            id=uuid.uuid4(),
            user_id=user_id,
            portfolio_id=portfolio_id,
            threshold_pct=5.0,
            schedule_type="DAILY",
            schedule_day_of_week=None,
            schedule_day_of_month=None,
            trigger_condition="DRIFT_ONLY",
            mode="NOTIFY",
            strategy="BUY_ONLY",
            account_id=None,
            order_type="MARKET",
            market_condition_mode="DISABLED",
            is_active=True,
            last_triggered_at=None,
            deposit_trigger_enabled=False,
            deposit_accounts=[],
            deposit_trigger_min_amount_krw=None,
            last_deposit_checked_at=None,
            auto_execution_time=None,
            notify_time="08:30",
            buy_wait_minutes=10,
            tax_impact_gate_mode="DISABLED",
            max_tax_impact_krw=None,
            # db.scalar가 포트폴리오 조회에도 이 객체를 돌려주는 테스트용 — 스코프 검사 통과
            alert_scope="AGGREGATE",
            created_at=now,
            updated_at=now,
        )

    def test_upsert_rebalancing_alert_portfolio_not_found(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        portfolio_id = uuid.uuid4()
        payload = {"portfolio_id": str(portfolio_id), "threshold_pct": 5.0}
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
        assert resp.status_code == 404

    def test_upsert_rebalancing_alert_create_new(self, override_settings):
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        portfolio_orm = SimpleNamespace(id=portfolio_id, user_id=user.id, name="테스트", alert_scope="AGGREGATE")
        now = datetime.now(UTC)
        # First scalar returns portfolio, second returns None (no existing alert)
        db.scalar = AsyncMock(side_effect=[portfolio_orm, None])

        def _refresh(obj):
            # Populate DB-generated fields on the new alert
            obj.id = uuid.uuid4()
            obj.is_active = True
            obj.last_triggered_at = None
            obj.deposit_accounts = []
            obj.created_at = now
            obj.updated_at = now

        db.refresh = AsyncMock(side_effect=_refresh)
        app = setup_app(user, db)
        payload = {"portfolio_id": str(portfolio_id), "threshold_pct": 5.0}
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
        assert resp.status_code in (200, 201)

    def test_upsert_rebalancing_alert_auto_mode_sets_aggregate_scope(self, override_settings):
        """회귀 테스트: AGGREGATE 포트폴리오에서 AUTO 모드로 저장해도 alert_scope는 AGGREGATE로

        저장되어야 한다. account_id(실행계좌)는 AUTO 모드면 NOT NULL이 되므로, 과거에는 이
        NOT NULL 여부로 스코프를 판별해 저장 직후 재조회(GET)가 항상 404를 내는 버그가 있었다.
        """
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        exec_account_id = uuid.uuid4()
        portfolio_orm = SimpleNamespace(id=portfolio_id, user_id=user.id, name="테스트", alert_scope="AGGREGATE")
        exec_account = SimpleNamespace(id=exec_account_id, user_id=user.id, asset_type="STOCK_KIS")
        now = datetime.now(UTC)
        # 1st scalar: portfolio, 2nd: AUTO 실행계좌 검증, 3rd: get_alert_by_portfolio(기존 알림 없음)
        db.scalar = AsyncMock(side_effect=[portfolio_orm, exec_account, None])

        created_alert = {}

        def _capture_add(obj):
            created_alert["obj"] = obj

        db.add = MagicMock(side_effect=_capture_add)

        def _refresh(obj):
            obj.id = uuid.uuid4()
            obj.is_active = True
            obj.last_triggered_at = None
            obj.deposit_accounts = []
            obj.created_at = now
            obj.updated_at = now

        db.refresh = AsyncMock(side_effect=_refresh)
        app = setup_app(user, db)
        payload = {
            "portfolio_id": str(portfolio_id),
            "threshold_pct": 5.0,
            "mode": "AUTO",
            "account_id": str(exec_account_id),
        }
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
        assert resp.status_code in (200, 201)
        assert created_alert["obj"].account_id == exec_account_id
        assert created_alert["obj"].alert_scope == "AGGREGATE"

    def test_upsert_rebalancing_alert_auto_mode_accepts_kiwoom_account(self, override_settings):
        """키움 연동 계좌도 AUTO 실행 계좌로 지정할 수 있어야 한다."""
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        exec_account_id = uuid.uuid4()
        portfolio_orm = SimpleNamespace(id=portfolio_id, user_id=user.id, name="테스트", alert_scope="AGGREGATE")
        exec_account = SimpleNamespace(id=exec_account_id, user_id=user.id, asset_type="STOCK_KIWOOM")
        now = datetime.now(UTC)
        db.scalar = AsyncMock(side_effect=[portfolio_orm, exec_account, None])

        created_alert = {}

        def _capture_add(obj):
            created_alert["obj"] = obj

        db.add = MagicMock(side_effect=_capture_add)

        def _refresh(obj):
            obj.id = uuid.uuid4()
            obj.is_active = True
            obj.last_triggered_at = None
            obj.deposit_accounts = []
            obj.created_at = now
            obj.updated_at = now

        db.refresh = AsyncMock(side_effect=_refresh)
        app = setup_app(user, db)
        payload = {
            "portfolio_id": str(portfolio_id),
            "threshold_pct": 5.0,
            "mode": "AUTO",
            "account_id": str(exec_account_id),
        }
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
        assert resp.status_code in (200, 201)
        assert created_alert["obj"].account_id == exec_account_id

    def test_upsert_rebalancing_alert_auto_to_notify_disables_auto_and_stays_gettable(self, override_settings):
        """회귀 테스트: AGGREGATE+AUTO 알림을 NOTIFY로 전환(자동 리밸런싱 해제)해도

        alert_scope는 AGGREGATE로 유지되고 account_id는 비워지며, 저장 직후 GET이 여전히
        200으로 정상 조회되어야 한다 (스코프 드리프트로 알림이 사라진 것처럼 보이는 회귀 방지 —
        as1의 잘못된 백필로 발견된 좀비 알림 버그와 같은 계열).
        """
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        portfolio_orm = SimpleNamespace(id=portfolio_id, user_id=user.id, name="테스트", alert_scope="AGGREGATE")
        alert_orm = self._make_rebalancing_alert_orm(user.id, portfolio_id)
        alert_orm.alert_scope = "AGGREGATE"
        alert_orm.mode = "AUTO"
        alert_orm.account_id = uuid.uuid4()

        # PUT: 1st scalar portfolio, 2nd get_alert_by_portfolio(기존 알림)
        # GET: 3rd scalar portfolio, 4th get_alert_by_portfolio(방금 수정된 알림)
        db.scalar = AsyncMock(side_effect=[portfolio_orm, alert_orm, portfolio_orm, alert_orm])
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        payload = {"portfolio_id": str(portfolio_id), "threshold_pct": 5.0, "mode": "NOTIFY"}
        with TestClient(app, raise_server_exceptions=False) as client:
            put_resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
            get_resp = client.get(f"/api/v1/alerts/rebalancing/{portfolio_id}")

        assert put_resp.status_code in (200, 201)
        assert alert_orm.mode == "NOTIFY"
        assert alert_orm.account_id is None
        assert alert_orm.alert_scope == "AGGREGATE"
        assert get_resp.status_code == 200
        assert get_resp.json()["mode"] == "NOTIFY"

    def test_upsert_rebalancing_alert_update_existing(self, override_settings):
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        portfolio_orm = SimpleNamespace(id=portfolio_id, user_id=user.id, name="테스트", alert_scope="AGGREGATE")
        alert_orm = self._make_rebalancing_alert_orm(user.id, portfolio_id)
        # First scalar returns portfolio, second returns existing alert
        db.scalar = AsyncMock(side_effect=[portfolio_orm, alert_orm])
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        payload = {"portfolio_id": str(portfolio_id), "threshold_pct": 10.0}
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
        assert resp.status_code in (200, 201)
        assert alert_orm.threshold_pct == 10.0

    def test_delete_rebalancing_alert_success(self, override_settings):
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        alert_orm = self._make_rebalancing_alert_orm(user.id, portfolio_id)
        db.scalar = AsyncMock(return_value=alert_orm)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/alerts/rebalancing/{portfolio_id}")
        assert resp.status_code == 204

    def test_delete_rebalancing_alert_not_found(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/alerts/rebalancing/{uuid.uuid4()}")
        assert resp.status_code == 404

    def test_rebalancing_alert_validator_invalid_threshold(self, override_settings):
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        portfolio_orm = SimpleNamespace(id=portfolio_id, user_id=user.id, name="테스트", alert_scope="AGGREGATE")
        db.scalar = AsyncMock(return_value=portfolio_orm)
        app = setup_app(user, db)
        payload = {"portfolio_id": str(portfolio_id), "threshold_pct": 99.0}
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
        assert resp.status_code == 422

    def test_rebalancing_alert_validator_invalid_dow(self, override_settings):
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        portfolio_orm = SimpleNamespace(id=portfolio_id, user_id=user.id, name="테스트", alert_scope="AGGREGATE")
        db.scalar = AsyncMock(return_value=portfolio_orm)
        app = setup_app(user, db)
        payload = {
            "portfolio_id": str(portfolio_id),
            "threshold_pct": 5.0,
            "schedule_type": "WEEKLY",
            "schedule_day_of_week": 9,
        }
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
        assert resp.status_code == 422

    def test_rebalancing_alert_tax_gate_enabled_without_max_rejected(self, override_settings):
        """세금영향 게이트를 켜면서 상한 금액을 비워두면 422 — '켜져 있는데 상한 없음'은 항상 설정 실수."""
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        portfolio_orm = SimpleNamespace(id=portfolio_id, user_id=user.id, name="테스트", alert_scope="AGGREGATE")
        db.scalar = AsyncMock(return_value=portfolio_orm)
        app = setup_app(user, db)
        payload = {
            "portfolio_id": str(portfolio_id),
            "threshold_pct": 5.0,
            "tax_impact_gate_mode": "ENABLED",
        }
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
        assert resp.status_code == 422
        assert "상한" in resp.json()["detail"]

    def test_rebalancing_alert_tax_gate_enabled_with_max_saved(self, override_settings):
        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        portfolio_orm = SimpleNamespace(id=portfolio_id, user_id=user.id, name="테스트", alert_scope="AGGREGATE")
        now = datetime.now(UTC)
        db.scalar = AsyncMock(side_effect=[portfolio_orm, None])

        def _refresh(obj):
            obj.id = uuid.uuid4()
            obj.is_active = True
            obj.last_triggered_at = None
            obj.deposit_accounts = []
            obj.created_at = now
            obj.updated_at = now

        db.refresh = AsyncMock(side_effect=_refresh)
        app = setup_app(user, db)
        payload = {
            "portfolio_id": str(portfolio_id),
            "threshold_pct": 5.0,
            "tax_impact_gate_mode": "ENABLED",
            "max_tax_impact_krw": 500000.0,
        }
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/alerts/rebalancing/{portfolio_id}", json=payload)
        assert resp.status_code in (200, 201)
        body = resp.json()
        assert body["tax_impact_gate_mode"] == "ENABLED"
        assert body["max_tax_impact_krw"] == 500000.0

    def test_test_rebalancing_alert_not_found(self, override_settings):
        """알림 미설정 시 404 반환."""
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(f"/api/v1/alerts/rebalancing/{uuid.uuid4()}/test")
        assert resp.status_code == 404

    def test_test_rebalancing_alert_email_and_push_success(self, override_settings):
        """이메일+FCM 모두 성공 시 200 반환."""
        from unittest.mock import AsyncMock as AM
        from unittest.mock import patch

        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        alert_orm = self._make_rebalancing_alert_orm(user.id, portfolio_id)
        db.scalar = AsyncMock(return_value=alert_orm)
        app = setup_app(user, db)

        with (
            patch(
                "app.services.rebalancing.alert_test.send_test_rebalancing_alert",
                new=AM(return_value={"email_sent": True, "push_sent": True}),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(f"/api/v1/alerts/rebalancing/{portfolio_id}/test")

        assert resp.status_code == 200
        data = resp.json()
        assert data["email_sent"] is True
        assert data["push_sent"] is True
        assert "✓" in data["message"]

    def test_test_rebalancing_alert_email_only(self, override_settings):
        """이메일만 성공(FCM 미설정) 시 적절한 message 반환."""
        from unittest.mock import AsyncMock as AM
        from unittest.mock import patch

        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        alert_orm = self._make_rebalancing_alert_orm(user.id, portfolio_id)
        db.scalar = AsyncMock(return_value=alert_orm)
        app = setup_app(user, db)

        with (
            patch(
                "app.services.rebalancing.alert_test.send_test_rebalancing_alert",
                new=AM(return_value={"email_sent": True, "push_sent": False}),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(f"/api/v1/alerts/rebalancing/{portfolio_id}/test")

        assert resp.status_code == 200
        data = resp.json()
        assert data["email_sent"] is True
        assert data["push_sent"] is False
        assert "FCM" in data["message"]

    def test_test_rebalancing_alert_no_channel(self, override_settings):
        """이메일+FCM 모두 실패해도 200 반환 (결과를 유저에게 알림)."""
        from unittest.mock import AsyncMock as AM
        from unittest.mock import patch

        user = make_user()
        db = make_mock_db()
        portfolio_id = uuid.uuid4()
        alert_orm = self._make_rebalancing_alert_orm(user.id, portfolio_id)
        db.scalar = AsyncMock(return_value=alert_orm)
        app = setup_app(user, db)

        with (
            patch(
                "app.services.rebalancing.alert_test.send_test_rebalancing_alert",
                new=AM(return_value={"email_sent": False, "push_sent": False}),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(f"/api/v1/alerts/rebalancing/{portfolio_id}/test")

        assert resp.status_code == 200
        data = resp.json()
        assert data["email_sent"] is False
        assert data["push_sent"] is False
        assert "없음" in data["message"] or "확인" in data["message"]


class TestStockPriceAlertExtended:
    def _make_stock_alert_orm(self, user_id):
        return SimpleNamespace(
            id=uuid.uuid4(),
            user_id=user_id,
            ticker="005930",
            market="KOSPI",
            name="삼성전자",
            target_price=75000.0,
            direction="ABOVE",
            is_active=True,
            max_trigger_count=1,
            trigger_count=0,
            triggered_at=None,
            created_at=datetime.now(UTC),
        )

    def test_create_stock_price_alert_success(self, override_settings):
        user = make_user()
        db = make_mock_db()
        alert_orm = self._make_stock_alert_orm(user.id)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        payload = {
            "ticker": "005930",
            "market": "KOSPI",
            "name": "삼성전자",
            "target_price": 75000.0,
            "direction": "ABOVE",
        }
        from unittest.mock import patch

        with (
            TestClient(app, raise_server_exceptions=False) as client,
            patch("app.api.v1.stock_price_alerts.StockPriceAlert") as MockAlert,
            patch("app.api.v1.stock_price_alerts.count_user_alerts", AsyncMock(return_value=0)),
        ):
            MockAlert.return_value = alert_orm
            resp = client.post("/api/v1/alerts/stock-price", json=payload)
        assert resp.status_code in (200, 201)

    def test_create_stock_price_alert_invalid_price(self, override_settings):
        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        payload = {
            "ticker": "005930",
            "market": "KOSPI",
            "name": "삼성전자",
            "target_price": -1.0,
            "direction": "ABOVE",
        }
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post("/api/v1/alerts/stock-price", json=payload)
        assert resp.status_code == 422

    def test_create_stock_price_alert_invalid_count(self, override_settings):
        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        payload = {
            "ticker": "005930",
            "market": "KOSPI",
            "name": "삼성전자",
            "target_price": 75000.0,
            "direction": "ABOVE",
            "max_trigger_count": 0,
        }
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post("/api/v1/alerts/stock-price", json=payload)
        assert resp.status_code == 422

    def test_reactivate_stock_price_alert_not_found(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(f"/api/v1/alerts/stock-price/{uuid.uuid4()}/reactivate")
        assert resp.status_code == 404

    def test_reactivate_stock_price_alert_success(self, override_settings):
        user = make_user()
        db = make_mock_db()
        alert_orm = self._make_stock_alert_orm(user.id)
        alert_orm.is_active = False
        alert_orm.trigger_count = 3
        db.scalar = AsyncMock(return_value=alert_orm)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(f"/api/v1/alerts/stock-price/{alert_orm.id}/reactivate")
        assert resp.status_code == 200
        assert alert_orm.is_active is True
        assert alert_orm.trigger_count == 0

    def test_delete_stock_price_alert_success(self, override_settings):
        user = make_user()
        db = make_mock_db()
        alert_orm = self._make_stock_alert_orm(user.id)
        db.scalar = AsyncMock(return_value=alert_orm)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/alerts/stock-price/{alert_orm.id}")
        assert resp.status_code == 204


class TestAlertPerUserLimit:
    """plans/109 E5 — 10분 잡의 조회 대상을 무한정 늘리지 못하게 한다."""

    def test_stock_price_alert_over_limit_returns_409(self, override_settings):
        from unittest.mock import patch

        from app.constants import MAX_STOCK_PRICE_ALERTS_PER_USER

        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        payload = {
            "ticker": "005930",
            "market": "KOSPI",
            "name": "삼성전자",
            "target_price": 75000.0,
            "direction": "ABOVE",
        }
        with (
            TestClient(app, raise_server_exceptions=False) as client,
            patch(
                "app.api.v1.stock_price_alerts.count_user_alerts",
                AsyncMock(return_value=MAX_STOCK_PRICE_ALERTS_PER_USER),
            ),
        ):
            resp = client.post("/api/v1/alerts/stock-price", json=payload)

        assert resp.status_code == 409
        db.commit.assert_not_awaited()
        app.dependency_overrides.clear()

    def test_exchange_rate_alert_over_limit_returns_409(self, override_settings):
        from unittest.mock import patch

        from app.constants import MAX_EXCHANGE_RATE_ALERTS_PER_USER

        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        with (
            TestClient(app, raise_server_exceptions=False) as client,
            patch(
                "app.api.v1.exchange_rate_alerts.count_user_alerts",
                AsyncMock(return_value=MAX_EXCHANGE_RATE_ALERTS_PER_USER),
            ),
        ):
            resp = client.post(
                "/api/v1/alerts/exchange-rate",
                json={"target_rate": 1300.0, "direction": "BELOW", "max_trigger_count": 1},
            )

        assert resp.status_code == 409
        db.commit.assert_not_awaited()
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_count_user_alerts_locks_user_row_before_counting():
    """plans/129 B3 — 동시 생성 두 건이 같은 개수를 보고 상한을 넘지 않게 사용자 행을 먼저 잠근다."""
    import uuid as _uuid
    from unittest.mock import AsyncMock as _AsyncMock
    from unittest.mock import MagicMock as _MagicMock

    from app.api.v1._alert_crud import count_user_alerts
    from app.models.alert import ExchangeRateAlert

    calls: list[str] = []
    db = _MagicMock()
    db.execute = _AsyncMock(side_effect=lambda stmt: calls.append(f"lock:{stmt}"))
    db.scalar = _AsyncMock(side_effect=lambda stmt: calls.append("count") or 3)
    assert await count_user_alerts(db, ExchangeRateAlert, _uuid.uuid4()) == 3
    assert calls[0].startswith("lock:")
    assert "FOR UPDATE" in calls[0]
    assert calls[1] == "count"


async def test_quota_lock_does_not_block_fk_inserts():
    """plans/132 B2 — FOR UPDATE는 users를 참조하는 INSERT(FOR KEY SHARE)까지 막아 교착을 만든다. NO KEY UPDATE로."""
    import uuid as _uuid
    from unittest.mock import AsyncMock as _AsyncMock
    from unittest.mock import MagicMock as _MagicMock

    from sqlalchemy.dialects import postgresql

    from app.utils.quota_lock import lock_user_for_quota

    db = _MagicMock()
    db.execute = _AsyncMock()
    await lock_user_for_quota(db, _uuid.uuid4())
    sql = str(db.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
    assert "FOR NO KEY UPDATE" in sql
