"""주요 API 엔드포인트 HTTP 상태코드 통합 테스트.

FastAPI TestClient + 의존성 오버라이드 패턴 사용 (raise_server_exceptions=False).
실제 DB 없이 인증·라우팅·응답 구조만 검증한다. lifespan의 scheduler 무력화는
conftest.py의 autouse `_mock_scheduler`가 전역 처리한다.
"""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# ── 공통 헬퍼 ─────────────────────────────────────────────────


def _make_user(user_id: uuid.UUID | None = None):
    return SimpleNamespace(
        id=user_id or uuid.uuid4(),
        email="test@example.com",
        display_name="테스트 유저",
        is_active=True,
        needs_password_reset=False,
    )


def _make_mock_db():
    from sqlalchemy.ext.asyncio import AsyncSession

    db = AsyncMock(spec=AsyncSession)
    db.scalar = AsyncMock(return_value=None)
    execute_result = MagicMock()
    execute_result.scalars.return_value.all.return_value = []
    execute_result.all.return_value = []
    db.execute = AsyncMock(return_value=execute_result)
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.add = MagicMock()
    return db


def _get_app_with_auth(user=None):
    """인증 + DB 의존성이 오버라이드된 app을 반환한다."""
    from app.api.deps import get_current_user
    from app.core.database import get_db
    from app.main import app

    _user = user or _make_user()
    db = _make_mock_db()

    async def override_auth():
        return _user

    async def override_db():
        yield db

    app.dependency_overrides[get_current_user] = override_auth
    app.dependency_overrides[get_db] = override_db
    return app, _user, db


# ── /health ──────────────────────────────────────────────────


class TestHealth:
    """GET /health — 인증 불필요."""

    @staticmethod
    def _get_db_yielding(db):
        async def _gen():
            yield db

        return _gen

    def test_health_returns_200_when_db_ok(self, override_settings):
        from app.main import app

        db = AsyncMock()
        with (
            patch("app.main.get_db", self._get_db_yielding(db)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/health")
        assert resp.status_code == 200
        db.execute.assert_awaited_once()

    def test_health_is_exempt_from_default_rate_limit(self, override_settings):
        """plans/119 B1: Render 헬스체크 경로라 기본 한도(120/min)를 넘겨도 429를 내지 않는다."""
        from app.limiter import limiter
        from app.main import app

        db = AsyncMock()
        was_enabled = limiter.enabled
        limiter.enabled = True
        try:
            with (
                patch("app.main.get_db", self._get_db_yielding(db)),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                codes = {client.get("/health").status_code for _ in range(125)}
        finally:
            limiter.enabled = was_enabled
            limiter.reset()
        assert codes == {200}

    def test_health_returns_503_when_db_fails(self, override_settings):
        from app.main import app

        db = AsyncMock()
        db.execute.side_effect = ConnectionError("db down")
        with (
            patch("app.main.get_db", self._get_db_yielding(db)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/health")
        assert resp.status_code == 503


# ── /api/v1/auth/me ───────────────────────────────────────────


class TestAuthRoutes:
    """GET /api/v1/auth/me — 인증 상태 확인."""

    def test_me_returns_401_without_token(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/auth/me")
        assert resp.status_code == 401

    def test_me_returns_200_with_auth(self, override_settings):
        from app.api.deps import get_current_user

        app, user, _ = _get_app_with_auth()
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
            assert resp.json()["email"] == user.email
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ── /api/v1/assets ────────────────────────────────────────────


class TestAssetsRoutes:
    """GET /api/v1/assets — 계좌 목록 조회."""

    def test_returns_200_with_empty_accounts(self, override_settings):
        from app.api.deps import get_current_user

        app, user, db = _get_app_with_auth()
        try:
            with (
                patch("app.api.v1.assets.get_cache_store", new_callable=AsyncMock),
                patch("app.utils.currency.fetch_usd_krw", new_callable=AsyncMock, return_value=1350.0),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get("/api/v1/assets", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ── /api/v1/portfolio/current ─────────────────────────────────


class TestPortfolioRoutes:
    """GET /api/v1/portfolio/current — 포트폴리오 통합 조회."""

    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/portfolio/overview")
        assert resp.status_code == 401

    def test_returns_200_with_mocked_service(self, override_settings):
        from app.api.deps import get_current_user

        app, user, db = _get_app_with_auth()
        mock_overview = {
            "total_value_krw": 0,
            "total_invested_krw": 0,
            "total_pnl_krw": 0,
            "total_pnl_pct": 0,
            "positions": [],
            "accounts": [],
            "allocations": [],
        }
        try:
            with (
                patch("app.api.v1.portfolio_analysis.get_cache_store", new_callable=AsyncMock),
                patch(
                    "app.api.v1.portfolio_analysis.build_portfolio_overview",
                    new_callable=AsyncMock,
                    return_value=mock_overview,
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get("/api/v1/portfolio/overview", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_account_ids_one_request_deduped(self, override_settings):
        """여러 계좌를 한 요청으로 — 지정 조회라 합산 제외 계좌도 포함된다(plans/161 A)."""
        import uuid

        from app.api.deps import get_current_user

        app, user, db = _get_app_with_auth()
        a, b = uuid.uuid4(), uuid.uuid4()
        try:
            with (
                patch("app.api.v1.portfolio_analysis.get_cache_store", new_callable=AsyncMock),
                patch(
                    "app.api.v1.portfolio_analysis.build_portfolio_overview",
                    new_callable=AsyncMock,
                    return_value={"all_positions": []},
                ) as build,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    "/api/v1/portfolio/overview",
                    params=[("account_ids", str(a)), ("account_ids", str(b)), ("account_ids", str(a))],
                )
            assert resp.status_code == 200
            assert build.await_args.kwargs["account_ids"] == [a, b]
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_account_id_and_account_ids_together_400(self, override_settings):
        import uuid

        from app.api.deps import get_current_user

        app, user, db = _get_app_with_auth()
        try:
            with (
                patch("app.api.v1.portfolio_analysis.get_cache_store", new_callable=AsyncMock),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    "/api/v1/portfolio/overview",
                    params={"account_id": str(uuid.uuid4()), "account_ids": str(uuid.uuid4())},
                )
            assert resp.status_code == 400
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestPortfolioIndexExposureRoutes:
    """GET /api/v1/portfolio/index-exposure — 추종 지수별 비중."""

    def test_returns_200_with_mocked_service(self, override_settings):
        from app.api.deps import get_current_user
        from app.schemas.portfolio import IndexExposureResponse

        app, user, _db = _get_app_with_auth()
        mock_service = AsyncMock(return_value=IndexExposureResponse(total_stock_krw=100.0))
        try:
            with (
                patch("app.api.v1.portfolio_analysis.get_cache_store", new_callable=AsyncMock),
                patch("app.api.v1.portfolio_analysis.get_index_exposure", mock_service),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get("/api/v1/portfolio/index-exposure", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
            assert resp.json()["total_stock_krw"] == 100.0
            assert mock_service.await_args.args[2] == user.id
            assert mock_service.await_args.args[3] is None
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_returns_404_for_account_not_owned(self, override_settings):
        from app.api.deps import get_current_user

        app, _user, db = _get_app_with_auth()
        db.scalar = AsyncMock(return_value=None)  # 소유 계좌 조회 실패
        mock_service = AsyncMock()
        try:
            with (
                patch("app.api.v1.portfolio_analysis.get_index_exposure", mock_service),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    f"/api/v1/portfolio/index-exposure?account_id={uuid.uuid4()}",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 404
            mock_service.assert_not_awaited()
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestPortfolioDailyChangesRoute:
    """GET /api/v1/portfolio/daily-changes — 보유 종목 전일 대비 등락률(plans/200)."""

    def test_returns_items_for_current_user(self, override_settings):
        from app.api.deps import get_current_user

        app, user, _db = _get_app_with_auth()
        mock_service = AsyncMock(return_value=[{"ticker": "SPY", "market": "AMEX", "change_pct": -0.64}])
        try:
            with (
                patch("app.api.v1.portfolio_analysis.get_cache_store", new_callable=AsyncMock),
                patch("app.api.v1.portfolio_analysis.get_holdings_daily_changes", mock_service),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get("/api/v1/portfolio/daily-changes", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
            assert resp.json() == {"items": [{"ticker": "SPY", "market": "AMEX", "change_pct": -0.64}]}
            assert mock_service.await_args.args[0] == user.id
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ── /api/v1/dividends/summary ─────────────────────────────────


class TestDividendsRoutes:
    """GET /api/v1/dividends/summary — 배당금 요약."""

    def test_returns_200_with_mocked_service(self, override_settings):
        from app.api.deps import get_current_user

        app, user, db = _get_app_with_auth()
        mock_summary = {
            "annual_received": 0.0,
            "estimated_annual": 0.0,
            "monthly_breakdown": [],
            "by_ticker": [],
        }
        try:
            with (
                patch(
                    "app.api.v1.dividends.get_dividend_summary",
                    new_callable=AsyncMock,
                    return_value=mock_summary,
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get("/api/v1/dividends/summary", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ── /api/v1/tax ───────────────────────────────────────────────


class TestTaxRoutes:
    """GET /api/v1/tax — 세금 추정."""

    def test_returns_200_with_mocked_service(self, override_settings):
        from app.api.deps import get_current_user

        app, user, db = _get_app_with_auth()
        mock_tax = {
            "year": 2026,
            "dividend_income": 0.0,
            "dividend_tax": 0.0,
            "overseas_gain": 0.0,
            "overseas_tax": 0.0,
            "total_tax": 0.0,
        }
        try:
            with (
                patch(
                    "app.api.v1.tax.get_tax_summary",
                    new_callable=AsyncMock,
                    return_value=mock_tax,
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get("/api/v1/tax/summary", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ── /api/v1/alerts/exchange-rate ─────────────────────────────


class TestAlertsRoutes:
    """GET /api/v1/alerts/exchange-rate — 환율 알림 목록."""

    def test_exchange_rate_alerts_returns_200_with_empty_list(self, override_settings):
        from app.api.deps import get_current_user

        app, user, db = _get_app_with_auth()
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get(
                    "/api/v1/alerts/exchange-rate",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert isinstance(resp.json(), list)
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestMalformedAccountIdQuery:
    """`account_id` 쿼리가 UUID가 아니면 핸들러 안 `uuid.UUID()` 500이 아니라 422로 거절한다."""

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v1/portfolio/allocation-history",
            "/api/v1/portfolio/overview",
            "/api/v1/dividends/summary",
            "/api/v1/dividends/positions",
            "/api/v1/dividends/by-ticker",
            "/api/v1/tax/overseas-positions",
            "/api/v1/tax/summary",
            "/api/v1/tax/overseas-realized",
        ],
    )
    def test_returns_422(self, override_settings, path):
        app, _, _ = _get_app_with_auth()
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get(path, params={"account_id": "not-a-uuid"})
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)
