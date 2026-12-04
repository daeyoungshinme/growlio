"""rebalancing_plan.py(인증) / rebalancing_plan_public.py(비인증) 엔드포인트 테스트."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from tests.api_helpers import make_user


def _make_mock_db():
    from sqlalchemy.ext.asyncio import AsyncSession

    db = AsyncMock(spec=AsyncSession)
    db.scalar = AsyncMock(return_value=None)
    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    result.all.return_value = []
    db.execute = AsyncMock(return_value=result)
    db.commit = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    db.get = AsyncMock(return_value=None)
    return db


def _setup_authenticated_app(user, db):
    from app.api.deps import get_current_user
    from app.core.database import get_db
    from app.main import app

    async def override_auth():
        return user

    async def override_db():
        yield db

    app.dependency_overrides[get_current_user] = override_auth
    app.dependency_overrides[get_db] = override_db
    return app


def _setup_public_app(db):
    from app.core.database import get_db
    from app.main import app

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    return app


def _teardown_app():
    from app.main import app

    app.dependency_overrides.clear()


def _make_leg(*, side="BUY", status="PENDING", plan_id=None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        plan_id=plan_id or uuid.uuid4(),
        side=side,
        status=status,
        deadline_at=datetime.now(tz=UTC) + timedelta(minutes=10),
        decided_at=None,
        decided_by=None,
        execution_id=None,
        error_message=None,
        token_consumed_at=None,
        items=[],
    )


# ── 인증 필요 (rebalancing_plan.py) ────────────────────────────


class TestListPlans:
    def test_returns_leg_summaries(self):
        user = make_user()
        db = _make_mock_db()
        leg = _make_leg()
        plan = SimpleNamespace(id=leg.plan_id, portfolio_id=uuid.uuid4(), account_id=None)

        with patch(
            "app.api.v1.rebalancing_plan.list_recent_plan_legs",
            new=AsyncMock(return_value=[(leg, plan, "포트폴리오", None)]),
        ):
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                resp = client.get("/api/v1/rebalancing/plans")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 1
        assert body[0]["side"] == "BUY"
        assert body[0]["portfolio_name"] == "포트폴리오"

    def test_marks_partially_executed_when_sibling_leg_executed(self):
        """매도는 체결(EXECUTED, 목록에서 제외)됐는데 매수가 FAILED면 반쪽 실행으로 표시. PENDING은 진행 중이라 제외."""
        user = make_user()
        db = _make_mock_db()
        half_plan = SimpleNamespace(id=uuid.uuid4(), portfolio_id=uuid.uuid4(), account_id=None)
        pending_plan = SimpleNamespace(id=uuid.uuid4(), portfolio_id=uuid.uuid4(), account_id=None)
        clean_plan = SimpleNamespace(id=uuid.uuid4(), portfolio_id=uuid.uuid4(), account_id=None)
        rows = [
            (_make_leg(status="FAILED", plan_id=half_plan.id), half_plan, "P", None),
            (_make_leg(status="PENDING", plan_id=pending_plan.id), pending_plan, "P", None),
            (_make_leg(status="EXPIRED", plan_id=clean_plan.id), clean_plan, "P", None),
        ]

        with (
            patch("app.api.v1.rebalancing_plan.list_recent_plan_legs", new=AsyncMock(return_value=rows)),
            patch(
                "app.api.v1.rebalancing_plan.executed_plan_ids",
                new=AsyncMock(return_value={half_plan.id, pending_plan.id}),
            ),
        ):
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                resp = client.get("/api/v1/rebalancing/plans")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        assert [leg["partially_executed"] for leg in resp.json()] == [True, False, False]


class TestCancelPlanLeg:
    def test_returns_404_when_not_owned(self):
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)

        app = _setup_authenticated_app(user, db)
        client = TestClient(app)
        try:
            resp = client.post(f"/api/v1/rebalancing/plans/{uuid.uuid4()}/legs/{uuid.uuid4()}/cancel")
        finally:
            _teardown_app()

        assert resp.status_code == 404

    def test_cancels_buy_leg(self):
        user = make_user()
        db = _make_mock_db()
        leg = _make_leg(side="BUY")
        db.scalar = AsyncMock(return_value=leg)

        with patch("app.api.v1.rebalancing_plan.cancel_buy_leg", new=AsyncMock()) as mock_cancel:
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                resp = client.post(f"/api/v1/rebalancing/plans/{leg.plan_id}/legs/{leg.id}/cancel")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        assert resp.json()["status"] == "CANCELED"
        mock_cancel.assert_called_once()

    def test_rejects_sell_leg(self):
        user = make_user()
        db = _make_mock_db()
        leg = _make_leg(side="SELL")
        db.scalar = AsyncMock(return_value=leg)

        with patch("app.api.v1.rebalancing_plan.reject_sell_leg", new=AsyncMock()) as mock_reject:
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                resp = client.post(f"/api/v1/rebalancing/plans/{leg.plan_id}/legs/{leg.id}/cancel")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        assert resp.json()["status"] == "REJECTED"
        mock_reject.assert_called_once()


class TestApprovePlanLeg:
    def test_approves_buy_leg(self):
        """앱에서 매수 대기시간을 건너뛰고 즉시 실행 — approve_buy_leg 경로."""
        user = make_user()
        db = _make_mock_db()
        leg = _make_leg(side="BUY")
        db.scalar = AsyncMock(return_value=leg)

        with patch(
            "app.api.v1.rebalancing_plan.approve_buy_leg", new=AsyncMock(return_value=uuid.uuid4())
        ) as mock_approve:
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                resp = client.post(f"/api/v1/rebalancing/plans/{leg.plan_id}/legs/{leg.id}/approve")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "EXECUTED"
        assert "매수" in body["message"]
        mock_approve.assert_called_once()

    def test_approves_sell_leg(self):
        user = make_user()
        db = _make_mock_db()
        leg = _make_leg(side="SELL")
        db.scalar = AsyncMock(return_value=leg)

        with patch(
            "app.api.v1.rebalancing_plan.approve_sell_leg", new=AsyncMock(return_value=uuid.uuid4())
        ) as mock_approve:
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                resp = client.post(f"/api/v1/rebalancing/plans/{leg.plan_id}/legs/{leg.id}/approve")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        assert resp.json()["status"] == "EXECUTED"
        mock_approve.assert_called_once()

    def test_reports_failure_when_execution_id_none(self):
        user = make_user()
        db = _make_mock_db()
        leg = _make_leg(side="SELL")
        db.scalar = AsyncMock(return_value=leg)

        with patch("app.api.v1.rebalancing_plan.approve_sell_leg", new=AsyncMock(return_value=None)):
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                resp = client.post(f"/api/v1/rebalancing/plans/{leg.plan_id}/legs/{leg.id}/approve")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        assert resp.json()["status"] == "FAILED"

    def test_reports_executed_when_only_history_save_failed(self):
        """plans/62 A7 — 실행 기록만 저장 실패(execution_id 없음)해도 leg가 EXECUTED면 실행됨으로 응답."""
        user = make_user()
        db = _make_mock_db()
        leg = _make_leg(side="SELL")
        db.scalar = AsyncMock(return_value=leg)

        async def _approve(leg_arg, *_a, **_kw):
            leg_arg.status = "EXECUTED"
            return None

        with patch("app.api.v1.rebalancing_plan.approve_sell_leg", new=AsyncMock(side_effect=_approve)):
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                resp = client.post(f"/api/v1/rebalancing/plans/{leg.plan_id}/legs/{leg.id}/approve")
            finally:
                _teardown_app()

        assert resp.json()["status"] == "EXECUTED"
        assert "체결 내역을 확인" in resp.json()["message"]

    def test_local_approval_returns_scheduled(self):
        """plans/174 A — 운영의 키움 leg는 승인만 기록(APPROVED) — 실패가 아니라 예약으로 응답한다."""
        user = make_user()
        db = _make_mock_db()
        leg = _make_leg(side="SELL")
        db.scalar = AsyncMock(return_value=leg)

        async def _approve(leg_arg, *_a, **_kw):
            leg_arg.status = "APPROVED"
            return None

        with patch("app.api.v1.rebalancing_plan.approve_sell_leg", new=AsyncMock(side_effect=_approve)):
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                resp = client.post(f"/api/v1/rebalancing/plans/{leg.plan_id}/legs/{leg.id}/approve")
            finally:
                _teardown_app()

        assert resp.json()["status"] == "SCHEDULED"
        assert "로컬 PC" in resp.json()["message"]


# ── 인증 없음 (rebalancing_plan_public.py) ─────────────────────


class TestPreviewPlanAction:
    def test_returns_not_found_for_unknown_token(self):
        db = _make_mock_db()

        with patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=None)):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.get("/api/v1/rebalancing/plan-actions/bogus-token")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        body = resp.json()
        assert body["valid"] is False
        assert body["reason"] == "NOT_FOUND"

    def test_returns_actionable_preview_for_pending_leg(self):
        db = _make_mock_db()
        leg = _make_leg(side="BUY")
        plan = SimpleNamespace(id=leg.plan_id, portfolio_id=None, account_id=None)
        leg.plan = plan

        with patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=leg)):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.get("/api/v1/rebalancing/plan-actions/valid-token")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        body = resp.json()
        assert body["valid"] is True
        assert body["actionable"] is True
        assert body["leg"]["side"] == "BUY"

    def test_consumed_pending_leg_reports_in_progress(self):
        """plans/117 B6: 실행이 시작된(토큰 소비) PENDING leg는 "만료"가 아니라 실행 중으로 안내한다."""
        db = _make_mock_db()
        leg = _make_leg(side="BUY")
        leg.token_consumed_at = datetime.now(tz=UTC)
        leg.plan = SimpleNamespace(id=leg.plan_id, portfolio_id=None, account_id=None)

        with patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=leg)):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.get("/api/v1/rebalancing/plan-actions/valid-token")
            finally:
                _teardown_app()

        body = resp.json()
        assert body["actionable"] is False
        assert body["reason"] == "IN_PROGRESS"

    def test_waiting_fx_buy_leg_reports_waiting_fx(self):
        """plans/126 A5: 환전 대기 매수는 "이미 처리됨"이 아니다 — 취소 엔드포인트가 받으므로 WAITING_FX로 안내."""
        db = _make_mock_db()
        leg = _make_leg(side="BUY")
        leg.status = "WAITING_FX"
        leg.plan = SimpleNamespace(id=leg.plan_id, portfolio_id=None, account_id=None)

        with patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=leg)):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.get("/api/v1/rebalancing/plan-actions/valid-token")
            finally:
                _teardown_app()

        body = resp.json()
        assert body["actionable"] is False
        assert body["reason"] == "WAITING_FX"

    def test_get_does_not_mutate_db(self):
        """GET은 부작용이 없어야 한다 — db.commit()이 호출되지 않아야 함."""
        db = _make_mock_db()
        leg = _make_leg(side="BUY")
        leg.plan = SimpleNamespace(id=leg.plan_id, portfolio_id=None, account_id=None)

        with patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=leg)):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                client.get("/api/v1/rebalancing/plan-actions/valid-token")
            finally:
                _teardown_app()

        db.commit.assert_not_called()


class TestCancelBuyByToken:
    def test_returns_404_for_unknown_token(self):
        db = _make_mock_db()

        with patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=None)):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.post("/api/v1/rebalancing/plan-actions/bogus-token/buy/cancel")
            finally:
                _teardown_app()

        assert resp.status_code == 404

    def test_cancels_valid_buy_leg(self):
        db = _make_mock_db()
        leg = _make_leg(side="BUY")

        with (
            patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=leg)),
            patch("app.api.v1.rebalancing_plan_public.cancel_buy_leg", new=AsyncMock()) as mock_cancel,
        ):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.post("/api/v1/rebalancing/plan-actions/valid-token/buy/cancel")
            finally:
                _teardown_app()

        assert resp.status_code == 200
        assert resp.json()["status"] == "CANCELED"
        mock_cancel.assert_called_once()


class TestDecideSellByToken:
    def test_returns_404_for_unknown_token(self):
        db = _make_mock_db()

        with patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=None)):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.post(
                    "/api/v1/rebalancing/plan-actions/bogus-token/sell/decision", json={"decision": "APPROVE"}
                )
            finally:
                _teardown_app()

        assert resp.status_code == 404

    def test_email_local_approval_returns_scheduled(self):
        """plans/174 A — 메일 링크 승인도 운영의 키움 leg면 예약(SCHEDULED)으로 응답한다."""
        db = _make_mock_db()
        leg = _make_leg(side="SELL")

        async def _approve(leg_arg, *_a, **_kw):
            leg_arg.status = "APPROVED"
            return None

        with (
            patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=leg)),
            patch("app.api.v1.rebalancing_plan_public.approve_sell_leg", new=AsyncMock(side_effect=_approve)),
        ):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.post(
                    "/api/v1/rebalancing/plan-actions/valid-token/sell/decision", json={"decision": "APPROVE"}
                )
            finally:
                _teardown_app()

        assert resp.json()["status"] == "SCHEDULED"
        assert "로컬 PC" in resp.json()["message"]

    def test_approve_executes_and_returns_executed(self):
        db = _make_mock_db()
        leg = _make_leg(side="SELL")

        with (
            patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=leg)),
            patch(
                "app.api.v1.rebalancing_plan_public.approve_sell_leg", new=AsyncMock(return_value=uuid.uuid4())
            ) as mock_approve,
        ):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.post(
                    "/api/v1/rebalancing/plan-actions/valid-token/sell/decision", json={"decision": "APPROVE"}
                )
            finally:
                _teardown_app()

        assert resp.status_code == 200
        assert resp.json()["status"] == "EXECUTED"
        mock_approve.assert_called_once()

    def test_reject_does_not_execute(self):
        db = _make_mock_db()
        leg = _make_leg(side="SELL")

        with (
            patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=leg)),
            patch("app.api.v1.rebalancing_plan_public.reject_sell_leg", new=AsyncMock()) as mock_reject,
            patch("app.api.v1.rebalancing_plan_public.approve_sell_leg", new=AsyncMock()) as mock_approve,
        ):
            app = _setup_public_app(db)
            client = TestClient(app)
            try:
                resp = client.post(
                    "/api/v1/rebalancing/plan-actions/valid-token/sell/decision", json={"decision": "REJECT"}
                )
            finally:
                _teardown_app()

        assert resp.status_code == 200
        assert resp.json()["status"] == "REJECTED"
        mock_reject.assert_called_once()
        mock_approve.assert_not_called()


class TestRetryFxPlanLeg:
    """환전 대기 적립 해외 매수 '다시 매수'(plans/120)."""

    def _post(self, outcome, execution_id=None, required=None, available=None):
        user = make_user()
        db = _make_mock_db()
        leg = _make_leg(status="WAITING_FX")
        db.scalar = AsyncMock(return_value=leg)
        latest = SimpleNamespace(required_usd=required, available_usd=available)
        with patch(
            "app.api.v1.rebalancing_plan.retry_fx_waiting_leg",
            new=AsyncMock(return_value=(outcome, execution_id, latest)),
        ):
            app = _setup_authenticated_app(user, db)
            client = TestClient(app)
            try:
                return client.post(f"/api/v1/rebalancing/plans/{leg.plan_id}/legs/{leg.id}/retry-fx")
            finally:
                _teardown_app()

    def test_still_short_returns_amounts(self):
        resp = self._post("STILL_SHORT", required=300.0, available=50.0)
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "STILL_SHORT"
        assert body["required_usd"] == 300.0
        assert body["available_usd"] == 50.0
        assert "$300.00" in body["message"]

    def test_scheduled(self):
        body = self._post("SCHEDULED").json()
        assert body["status"] == "SCHEDULED"

    def test_executed(self):
        body = self._post("EXECUTED", execution_id=uuid.uuid4()).json()
        assert body["status"] == "EXECUTED"

    def test_failed(self):
        body = self._post("FAILED").json()
        assert body["status"] == "FAILED"
