"""리밸런싱 API 테스트 (GET /api/v1/rebalancing)."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from tests.api_helpers import make_user, setup_app


def _make_mock_db():
    from sqlalchemy.ext.asyncio import AsyncSession

    db = AsyncMock(spec=AsyncSession)
    db.scalar = AsyncMock(return_value=None)
    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    result.all.return_value = []
    result.scalars.return_value.first.return_value = None
    db.execute = AsyncMock(return_value=result)
    db.commit = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    return db


_MOCK_ANALYSIS = {
    "portfolio_id": str(uuid.uuid4()),
    "portfolio_name": "테스트 포트폴리오",
    "total_value_krw": 10_000_000,
    "items": [],
    "drift_score": 0.0,
    "needs_rebalancing": False,
}


class TestRebalancingAnalyze:
    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        pid = uuid.uuid4()
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get(f"/api/v1/rebalancing/portfolios/{pid}/analyze")
        assert resp.status_code == 401

    def test_returns_404_for_nonexistent_portfolio(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(get=AsyncMock(return_value=None)),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    f"/api/v1/rebalancing/portfolios/{uuid.uuid4()}/analyze",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code in (404, 422)
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_dividend_summary_scoped_to_same_accounts_as_overview(self, override_settings):
        """포트폴리오가 계좌 일부에만 연결된 경우, 배당 조회(get_ticker_dividend_summary)도
        overview(build_portfolio_overview)와 동일한 계좌 범위로 스코프되어야 한다.

        회귀 대상 버그: 예전에는 get_ticker_dividend_summary가 계좌 필터 없이(전체 계좌 기준) 호출되어,
        포트폴리오에 연결되지 않은 계좌에도 동일 종목(특히 해외 주식)을 보유한 경우 배당 총액과
        평가금액의 계좌 범위가 어긋나 "리밸런싱 후 배당" 금액이 왜곡됐다.
        """
        user = make_user()
        db = _make_mock_db()

        scoped_account_id = uuid.uuid4()
        portfolio_id = uuid.uuid4()
        portfolio = SimpleNamespace(
            id=portfolio_id,
            name="해외주식 포트폴리오",
            base_type="STOCK_ONLY",
            account_ids=[str(scoped_account_id)],
            items=[{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100.0}],
        )
        db.scalar = AsyncMock(return_value=portfolio)

        overview = {
            "total_assets_krw": 1_000_000.0,
            "total_stock_krw": 1_000_000.0,
            "all_positions": [
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 1_000_000.0,
                    "current_price": 200_000.0,
                    "qty": 5.0,
                }
            ],
        }

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(get=AsyncMock(return_value=None)),
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.build_portfolio_overview",
                    new_callable=AsyncMock,
                    return_value=overview,
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.get_ticker_dividend_summary",
                    new_callable=AsyncMock,
                    return_value=[],
                ) as mock_dividend_summary,
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.collect_dividend_map",
                    new_callable=AsyncMock,
                    return_value={},
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.get_historical_returns",
                    new_callable=AsyncMock,
                    return_value={},
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.enrich_overview_with_prices",
                    new_callable=AsyncMock,
                    return_value=overview,
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.get_settings_row",
                    new_callable=AsyncMock,
                    return_value=None,
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    f"/api/v1/rebalancing/portfolios/{portfolio_id}/analyze",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200

            # build_portfolio_overview에 전달된 것과 동일한 account_ids로 배당 조회도 스코프돼야 한다.
            call_kwargs = mock_dividend_summary.call_args.kwargs
            assert call_kwargs.get("account_ids") == [scoped_account_id]
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_unlinked_portfolio_dividend_uses_overview_accounts(self, override_settings):
        """plans/117 A4: 연동 계좌가 없으면 개요는 합산 제외 계좌 보유분도 담는다 — 배당 조회도 개요가 쓴
        계좌(합산 제외 포함)를 명시해야 그 종목 배당이 빠지지 않는다(계좌 미지정이면 합산 제외 계좌를 뺀다)."""
        user = make_user()
        db = _make_mock_db()

        scoped_account_id = uuid.uuid4()
        portfolio_id = uuid.uuid4()
        portfolio = SimpleNamespace(
            id=portfolio_id,
            name="해외주식 포트폴리오",
            base_type="STOCK_ONLY",
            account_ids=None,
            items=[{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100.0}],
        )
        db.scalar = AsyncMock(return_value=portfolio)

        overview = {
            "total_assets_krw": 1_000_000.0,
            "total_stock_krw": 1_000_000.0,
            "accounts": [{"id": str(scoped_account_id), "include_in_total": False}],
            "all_positions": [
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 1_000_000.0,
                    "current_price": 200_000.0,
                    "qty": 5.0,
                }
            ],
        }

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(get=AsyncMock(return_value=None)),
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.build_portfolio_overview",
                    new_callable=AsyncMock,
                    return_value=overview,
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.get_ticker_dividend_summary",
                    new_callable=AsyncMock,
                    return_value=[],
                ) as mock_dividend_summary,
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.collect_dividend_map",
                    new_callable=AsyncMock,
                    return_value={},
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.get_historical_returns",
                    new_callable=AsyncMock,
                    return_value={},
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.enrich_overview_with_prices",
                    new_callable=AsyncMock,
                    return_value=overview,
                ),
                patch(
                    "app.services.rebalancing.portfolio_analysis_service.get_settings_row",
                    new_callable=AsyncMock,
                    return_value=None,
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    f"/api/v1/rebalancing/portfolios/{portfolio_id}/analyze",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200

            call_kwargs = mock_dividend_summary.call_args.kwargs
            assert call_kwargs.get("account_ids") == [scoped_account_id]
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


def _execution(triggered_by: str):
    from datetime import UTC, datetime

    return SimpleNamespace(
        id=uuid.uuid4(),
        portfolio_id=None,
        triggered_by=triggered_by,
        strategy="FULL",
        total_success=1,
        total_fail=0,
        total_skipped=0,
        executed_at=datetime(2026, 12, 9, tzinfo=UTC),
    )


def _scalars_result(items):
    r = MagicMock()
    r.scalars.return_value.all.return_value = items
    return r


class TestRebalancingHistoryFilterAndDirectSummary:
    """실행 이력 유형 필터·직접 주문 한 줄 요약(plans/212 D2)."""

    def _get(self, db, **params):
        app = setup_app(make_user(), db)
        with TestClient(app, raise_server_exceptions=False) as client:
            return client.get("/api/v1/rebalancing/history", params=params)

    def test_direct_row_gets_order_line(self, override_settings):
        direct, manual = _execution("DIRECT"), _execution("MANUAL")
        line = SimpleNamespace(execution_id=direct.id, ticker="AAPL", name="Apple", action="BUY", quantity=3)
        db = _make_mock_db()
        db.execute = AsyncMock(side_effect=[_scalars_result([direct, manual]), _scalars_result([line])])

        resp = self._get(db)

        assert resp.status_code == 200
        body = resp.json()
        assert body[0]["direct_order"] == {"ticker": "AAPL", "name": "Apple", "action": "BUY", "quantity": 3}
        assert body[1]["direct_order"] is None

    def test_no_direct_rows_skips_result_query(self, override_settings):
        db = _make_mock_db()
        db.execute = AsyncMock(return_value=_scalars_result([_execution("AUTO")]))

        resp = self._get(db, triggered_by="AUTO")

        assert resp.status_code == 200
        assert db.execute.await_count == 1
        assert "rebalancing_executions.triggered_by" in str(db.execute.await_args.args[0])

    def test_unknown_trigger_is_422(self, override_settings):
        assert self._get(_make_mock_db(), triggered_by="NOPE").status_code == 422


class TestRebalancingHistory:
    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/rebalancing/history")
        assert resp.status_code == 401

    def test_returns_200_empty_history(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        db.execute.return_value.scalars.return_value.all.return_value = []

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get(
                    "/api/v1/rebalancing/history",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert resp.json() == []
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestGoalRecommendationEndpoint:
    def test_base_krw_excludes_real_estate(self, override_settings):
        """부동산은 목표 역산 추천 MVO 엔진의 후보가 아니고 성장도 모델링되지 않으므로,
        필요 수익률 역산 원금(base_krw)에서 제외되어야 한다."""
        user = make_user()
        db = _make_mock_db()
        settings_row = SimpleNamespace(goal_amount=100_000_000.0)
        db.scalar = AsyncMock(return_value=settings_row)

        overview = {
            "total_assets_krw": 90_000_000.0,
            "asset_type_allocation": [
                {"type": "STOCK_KIS", "amount_krw": 50_000_000.0},
                {"type": "REAL_ESTATE", "amount_krw": 40_000_000.0},
            ],
        }

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(),
                ),
                patch(
                    "app.services.goal.goal_recommendation_service.build_portfolio_overview",
                    new_callable=AsyncMock,
                    return_value=overview,
                ),
                patch(
                    "app.services.goal.goal_recommendation_service.get_settings_row",
                    new_callable=AsyncMock,
                    return_value=settings_row,
                ),
                patch(
                    "app.services.goal.goal_recommendation_service.query_latest_position_map",
                    new_callable=AsyncMock,
                    return_value={},
                ),
                patch(
                    "app.services.goal.goal_recommendation_service.get_goal_recommendation",
                    new_callable=AsyncMock,
                    return_value={
                        "generated_at": "2024-01-01T00:00:00Z",
                        "is_configured": True,
                        "required_return_pct": 5.0,
                    },
                ) as mock_get_rec,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    "/api/v1/rebalancing/goal-recommendation",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            # 총자산 90M - 부동산 40M = 투자자산 50M이 필요수익률 역산 원금으로 전달되어야 함
            call_args = mock_get_rec.call_args
            assert call_args.args[1] == 50_000_000.0
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_cache_hit_skips_overview_and_positions(self, override_settings):
        """캐시된 추천이 있으면 계산 입력(overview·포지션) 조회 없이 바로 반환한다."""
        from app.schemas.rebalancing import GoalRecommendation

        user = make_user()
        db = _make_mock_db()
        cached = {"generated_at": "2024-01-01T00:00:00Z", "is_configured": True, "required_return_pct": 5.0}

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cached_goal_recommendation",
                    new_callable=AsyncMock,
                    return_value=GoalRecommendation(**cached),
                ),
                patch(
                    "app.services.goal.goal_recommendation_service.build_portfolio_overview", new_callable=AsyncMock
                ) as mock_overview,
                patch(
                    "app.services.goal.goal_recommendation_service.query_latest_position_map", new_callable=AsyncMock
                ) as mock_positions,
                patch(
                    "app.services.goal.goal_recommendation_service.get_goal_recommendation", new_callable=AsyncMock
                ) as mock_get_rec,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    "/api/v1/rebalancing/goal-recommendation",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert resp.json()["required_return_pct"] == 5.0
            mock_overview.assert_not_called()
            mock_positions.assert_not_called()
            mock_get_rec.assert_not_called()
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_stale_hit_returns_immediately_and_schedules_refresh(self, override_settings):
        """1시간 키가 만료됐어도 마지막 정상 결과가 있으면 계산 없이 반환하고 백그라운드 갱신을 예약한다."""
        from app.schemas.rebalancing import GoalRecommendation

        user = make_user()
        db = _make_mock_db()
        stale = {"generated_at": "2024-01-01T00:00:00Z", "is_configured": True, "required_return_pct": 7.0}

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cached_goal_recommendation",
                    new_callable=AsyncMock,
                    return_value=None,
                ),
                patch(
                    "app.api.v1.rebalancing.get_stale_goal_recommendation",
                    new_callable=AsyncMock,
                    return_value=GoalRecommendation(**stale),
                ),
                patch(
                    "app.api.v1.rebalancing.refresh_goal_recommendation_in_background",
                    new_callable=AsyncMock,
                ) as mock_refresh,
                patch(
                    "app.api.v1.rebalancing.get_overall_goal_recommendation_for_user",
                    new_callable=AsyncMock,
                ) as mock_compute,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    "/api/v1/rebalancing/goal-recommendation",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert resp.json()["required_return_pct"] == 7.0
            # 화면이 "다시 계산 중"을 알고 곧 다시 받는다(plans/212 B4)
            assert resp.json()["is_stale"] is True
            mock_compute.assert_not_called()
            mock_refresh.assert_awaited_once()
            assert mock_refresh.call_args.args[0] == user.id
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestSubRecommendationStaleWhileRevalidate:
    """by-horizon·by-age도 전체 추천과 같은 SWR을 쓴다(plans/90 C6)."""

    @pytest.mark.parametrize(
        ("path", "kind", "stale"),
        [
            (
                "/api/v1/rebalancing/goal-recommendation/by-horizon",
                "horizon_recommendations",
                {"generated_at": "2024-01-01T00:00:00Z", "recommendations": []},
            ),
            (
                "/api/v1/rebalancing/goal-recommendation/by-age",
                "age_based_recommendation",
                {"generated_at": "2024-01-01T00:00:00Z", "is_configured": True, "required_return_pct": 7.0},
            ),
        ],
    )
    def test_stale_hit_returns_immediately_and_schedules_refresh(self, override_settings, path, kind, stale):
        from app.schemas.rebalancing import GoalRecommendation, HorizonRecommendationResponse

        model = HorizonRecommendationResponse if kind == "horizon_recommendations" else GoalRecommendation
        compute_name = (
            "get_horizon_recommendations" if kind == "horizon_recommendations" else ("get_age_based_recommendation")
        )
        user = make_user()
        db = _make_mock_db()
        app = setup_app(user, db)
        try:
            with (
                patch(f"app.api.v1.rebalancing.get_cached_{kind}", new_callable=AsyncMock, return_value=None),
                patch(f"app.api.v1.rebalancing.get_stale_{kind}", new_callable=AsyncMock, return_value=model(**stale)),
                patch(f"app.api.v1.rebalancing.refresh_{kind}_in_background", new_callable=AsyncMock) as mock_refresh,
                patch(f"app.api.v1.rebalancing.{compute_name}", new_callable=AsyncMock) as mock_compute,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(path, headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
            assert resp.json()["generated_at"] == stale["generated_at"]
            assert resp.json()["is_stale"] is True
            mock_compute.assert_not_called()
            mock_refresh.assert_awaited_once()
            assert mock_refresh.call_args.args[0] == user.id
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestDriftSummary:
    def test_composite_signal_alerts_disabled_forces_has_composite_signal_false(self, override_settings):
        """유저가 composite_signal_alerts_enabled=False로 꺼두면, 실제 신호 상태와 무관하게
        모든 포트폴리오 summary의 has_composite_signal이 False로 강제된다."""
        user = make_user()
        db = _make_mock_db()
        portfolio = SimpleNamespace(
            id=uuid.uuid4(), name="테스트 포트폴리오", account_ids=None, base_type="STOCK", items=[]
        )
        settings_row = SimpleNamespace(composite_signal_alerts_enabled=False)
        db.scalar = AsyncMock(return_value=settings_row)

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.services.rebalancing.drift_summary_service.get_linked_portfolios",
                    new_callable=AsyncMock,
                    return_value=[portfolio],
                ),
                patch(
                    "app.services.rebalancing.drift_summary_service.get_active_alerts_by_portfolio",
                    new_callable=AsyncMock,
                    return_value={},
                ),
                patch(
                    "app.services.rebalancing.drift_summary_service.get_last_rebalanced_at",
                    new_callable=AsyncMock,
                    return_value={},
                ),
                patch(
                    "app.services.rebalancing.drift_summary_service._market_levels",
                    new_callable=AsyncMock,
                    return_value=("GREEN", False),
                ),
                patch(
                    "app.services.rebalancing.drift_summary_service.build_portfolio_overview",
                    new_callable=AsyncMock,
                    return_value={"all_positions": [], "total_assets_krw": 0, "total_stock_krw": 0},
                ),
                patch(
                    "app.services.rebalancing.diagnosis_service.fetch_market_and_risk_signal",
                    new_callable=AsyncMock,
                ) as mock_fetch,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    "/api/v1/rebalancing/drift-summary",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            summaries = resp.json()
            assert len(summaries) == 1
            assert summaries[0]["has_composite_signal"] is False
            mock_fetch.assert_not_called()
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestCompositeSignalStatus:
    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/rebalancing/composite-signal")
        assert resp.status_code == 401

    def test_disabled_returns_enabled_false_and_skips_signal_fetch(self, override_settings):
        """UserSettings 행이 없으면 enabled 기본값 True. 명시적으로 꺼둔 경우엔 신호 조회를 스킵한다."""
        user = make_user()
        db = _make_mock_db()
        settings_row = SimpleNamespace(composite_signal_alerts_enabled=False)
        db.scalar = AsyncMock(return_value=settings_row)

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.services.rebalancing.diagnosis_service.fetch_market_and_risk_signal",
                    new_callable=AsyncMock,
                ) as mock_fetch,
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    "/api/v1/rebalancing/composite-signal",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            data = resp.json()
            assert data["enabled"] is False
            assert data["triggered"] is False
            mock_fetch.assert_not_called()
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_no_settings_row_defaults_enabled_true_and_reports_trigger(self, override_settings):
        """UserSettings 행이 없으면(신규 유저) enabled 기본값 True로 신호를 평가한다."""
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.services.rebalancing.diagnosis_service.fetch_market_and_risk_signal",
                    new_callable=AsyncMock,
                    return_value=("RED", {"data_available": False}),
                ),
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    "/api/v1/rebalancing/composite-signal",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            data = resp.json()
            assert data["enabled"] is True
            assert data["triggered"] is True
            assert data["reason"] is not None
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestBrokerBalance:
    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get(f"/api/v1/rebalancing/broker-balance/{uuid.uuid4()}")
        assert resp.status_code == 401

    def test_returns_404_for_nonexistent_account(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(get=AsyncMock(return_value=None)),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    f"/api/v1/rebalancing/broker-balance/{uuid.uuid4()}",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code in (404, 422, 400)
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_returns_400_on_provider_api_error(self, override_settings):
        """KIS API 오류(ProviderApiError)는 provider 레이어에서 변환되어 전역 핸들러가 처리한다."""
        from types import SimpleNamespace

        from app.exceptions import ProviderApiError

        user = make_user()
        db = _make_mock_db()
        account = SimpleNamespace(
            id=uuid.uuid4(),
            user_id=user.id,
            name="테스트 KIS",
            asset_type="STOCK_KIS",
            is_mock_mode=False,
            kis_account_no="12345678-01",
            kis_app_key="encrypted_key",
            kis_app_secret="encrypted_secret",
        )
        db.scalar = AsyncMock(return_value=account)

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(get=AsyncMock(return_value=None)),
                ),
                patch(
                    "app.api.v1.rebalancing.fetch_broker_balance",
                    new_callable=AsyncMock,
                    side_effect=ProviderApiError("KIS 계좌 조회 실패: 호출 후처리(MCI전송) 오류 입니다. (rt_cd=1)."),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    f"/api/v1/rebalancing/broker-balance/{account.id}",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 400
            assert "KIS 계좌 조회 실패" in resp.json()["detail"]
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_returns_400_when_kiwoom_account_no_missing(self, override_settings):
        """kiwoom_account_no가 없으면 400을 반환한다 (nullable 계좌번호 가드)."""
        user = make_user()
        db = _make_mock_db()
        account = SimpleNamespace(
            id=uuid.uuid4(),
            user_id=user.id,
            name="테스트 키움",
            asset_type="STOCK_KIWOOM",
            is_mock_mode=False,
            kiwoom_app_key="encrypted_key",
            kiwoom_app_secret="encrypted_secret",
            kiwoom_account_no=None,
        )
        db.scalar = AsyncMock(return_value=account)

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(get=AsyncMock(return_value=None)),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    f"/api/v1/rebalancing/broker-balance/{account.id}",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 400
            assert "키움 계좌번호" in resp.json()["detail"]
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestCollectDividendMap:
    """collect_dividend_map이 fetch_ticker_dividend_info(캐시된 멀티소스 폴백)에
    올바르게 위임하는지 검증 — Naver/Yahoo 직접 호출 시절의 회귀 방지용."""

    @staticmethod
    def _make_portfolio(items):
        return SimpleNamespace(items=items)

    async def test_skips_cash_and_property_and_existing_tickers(self):
        from app.services.rebalancing.overview_enrichment import collect_dividend_map

        portfolio = self._make_portfolio(
            [
                {"ticker": "CASH", "market": "KRW"},
                {"ticker": "101", "market": "KR_PROPERTY"},
                {"ticker": "AAPL", "market": "NASDAQ"},  # 이미 base_dividend_map에 존재
            ]
        )
        base_map = {("AAPL", "NASDAQ"): {"ticker": "AAPL", "market": "NASDAQ", "dividend_yield": 0.5}}

        with (
            patch(
                "app.services.rebalancing.overview_enrichment.get_kis_user_credentials",
                new_callable=AsyncMock,
                return_value=None,
            ),
            patch(
                "app.services.rebalancing.overview_enrichment.fetch_dart_api_key",
                new_callable=AsyncMock,
                return_value="",
            ),
            patch(
                "app.services.rebalancing.overview_enrichment.fetch_ticker_dividend_info", new_callable=AsyncMock
            ) as mock_fetch,
        ):
            result = await collect_dividend_map(uuid.uuid4(), MagicMock(), AsyncMock(), portfolio, base_map)

        mock_fetch.assert_not_called()
        assert result == base_map

    async def test_fetches_new_ticker_once_and_scales_yield_to_percent(self):
        from app.services.rebalancing.overview_enrichment import collect_dividend_map

        portfolio = self._make_portfolio([{"ticker": "SPY", "market": "NYSE"}])
        kis_creds = {"app_key": "x"}
        dart_key = "dart-key"

        with (
            patch(
                "app.services.rebalancing.overview_enrichment.get_kis_user_credentials",
                new_callable=AsyncMock,
                return_value=kis_creds,
            ),
            patch(
                "app.services.rebalancing.overview_enrichment.fetch_dart_api_key",
                new_callable=AsyncMock,
                return_value=dart_key,
            ),
            patch(
                "app.services.rebalancing.overview_enrichment.fetch_ticker_dividend_info",
                new_callable=AsyncMock,
                return_value=(0.015, 3.5, [3, 6, 9, 12], "2026-03-15"),
            ) as mock_fetch,
        ):
            cache = AsyncMock()
            result = await collect_dividend_map(uuid.uuid4(), MagicMock(), cache, portfolio, {})

        mock_fetch.assert_called_once()
        call_args = mock_fetch.call_args.args
        assert call_args[0] == "SPY"
        assert call_args[1] == "NYSE"
        assert call_args[2] is cache
        assert call_args[4] == kis_creds
        assert call_args[5] == dart_key
        assert len(call_args) == 6
        assert result[("SPY", "NYSE")]["dividend_yield"] == 1.5


class TestPortfolioExpectedMetricsEndpoint:
    """GET /rebalancing/portfolios/{portfolio_id}/expected-metrics — 적용 전 비교 미리보기용."""

    def test_returns_404_when_portfolio_not_found(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get(
                    f"/api/v1/rebalancing/portfolios/{uuid.uuid4()}/expected-metrics",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 404
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_excludes_cash_and_real_estate_items_and_returns_metrics(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        portfolio = SimpleNamespace(
            id=uuid.uuid4(),
            items=[
                SimpleNamespace(ticker="SPY", market="NYSE", name="SPDR S&P 500", weight=70.0),
                SimpleNamespace(ticker="CASH", market="KRW", name="현금", weight=20.0),
                SimpleNamespace(ticker="MY_HOUSE", market="KR_PROPERTY", name="자가", weight=10.0),
                SimpleNamespace(ticker="CASH_EQUIVALENT", market="CASH", name="현금성 자산", weight=5.0),
            ],
        )
        db.scalar = AsyncMock(return_value=portfolio)
        settings_row = SimpleNamespace(goal_cagr_lookback_years=5)

        metrics_result = SimpleNamespace(
            expected_return_pct=8.0, expected_dividend_yield_pct=1.5, expected_volatility_pct=12.0
        )

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.rebalancing.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(),
                ),
                patch(
                    "app.api.v1.rebalancing.get_settings_row",
                    new_callable=AsyncMock,
                    return_value=settings_row,
                ),
                patch(
                    "app.api.v1.rebalancing.compute_portfolio_expected_metrics",
                    new_callable=AsyncMock,
                    return_value=metrics_result,
                ) as mock_compute,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    f"/api/v1/rebalancing/portfolios/{portfolio.id}/expected-metrics",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            data = resp.json()
            assert data["expected_return_pct"] == 8.0
            assert data["expected_dividend_yield_pct"] == 1.5
            assert data["expected_volatility_pct"] == 12.0

            call_args = mock_compute.call_args
            items_arg = call_args.args[1]
            assert items_arg == [("SPY", "NYSE", "SPDR S&P 500", 70.0)]
            assert call_args.kwargs["cagr_lookback_years"] == 5
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestCandidateOverlap:
    def _post(self, app, body, settings_row=None, pos_map=None):
        with (
            patch("app.api.v1.rebalancing.get_cache_store", new_callable=AsyncMock, return_value=None),
            patch(
                "app.services.etf.etf_overlap_service.get_settings_row",
                new_callable=AsyncMock,
                return_value=settings_row,
            ),
            patch(
                "app.services.etf.etf_overlap_service.query_latest_position_map",
                new_callable=AsyncMock,
                return_value=pos_map or {},
            ),
            patch(
                "app.services.etf.etf_overlap_service.analyze_candidate_overlap",
                new_callable=AsyncMock,
                return_value={"groups": [], "profiles": [], "price_data_available": True},
            ) as mock_analyze,
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(
                "/api/v1/rebalancing/candidates/overlap", json=body, headers={"Authorization": "Bearer fake"}
            )
        return resp, mock_analyze

    def test_uses_draft_candidates_when_given(self, override_settings):
        app = setup_app(make_user(), _make_mock_db())
        try:
            pos_map = {"a": {"ticker": "360200", "name": "ACE 미국S&P500", "market": "KOSPI"}}
            resp, mock_analyze = self._post(
                app,
                {"candidates": [{"ticker": "360750", "name": "TIGER 미국S&P500", "market": "KOSPI"}]},
                pos_map=pos_map,
            )
            assert resp.status_code == 200
            _cache, candidates, existing = mock_analyze.call_args.args
            assert candidates == [
                {"ticker": "360750", "name": "TIGER 미국S&P500", "market": "KOSPI", "asset_class": "EQUITY"}
            ]
            assert existing == [("360200", "ACE 미국S&P500", "KOSPI")]
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_falls_back_to_saved_candidates(self, override_settings):
        app = setup_app(make_user(), _make_mock_db())
        saved = [{"ticker": "SPY", "name": "SPDR S&P 500", "market": "NYSE", "asset_class": "EQUITY"}]
        try:
            resp, mock_analyze = self._post(app, {}, settings_row=SimpleNamespace(goal_candidate_tickers=saved))
            assert resp.status_code == 200
            assert mock_analyze.call_args.args[1] == saved
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_rejects_more_than_max_candidates(self, override_settings):
        app = setup_app(make_user(), _make_mock_db())
        try:
            too_many = [{"ticker": f"T{i}", "name": "x", "market": "NYSE"} for i in range(21)]
            resp, mock_analyze = self._post(app, {"candidates": too_many})
            assert resp.status_code == 422
            mock_analyze.assert_not_called()
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestLiveDepositDelta:
    """plans/175 B — 실시간 잔고 재분석은 조회한 계좌의 원화 예수금 변화분만 반영한다."""

    def test_delta_moves_deposit_and_total_keeping_other_cash(self):
        from app.services.rebalancing.portfolio_analysis_service import _with_deposit_delta

        # 달러·수기 계좌 예수금이 든 총 예수금 300만 — 조회한 계좌만 5만 줄었다
        overview = {"total_deposit_krw": 3_000_000.0, "total_assets_krw": 10_000_000.0}
        result = _with_deposit_delta(overview, -50_000.0)
        assert result["total_deposit_krw"] == 2_950_000.0
        assert result["total_assets_krw"] == 9_950_000.0

    def test_cache_key_separates_delta_from_override(self):
        from app.utils.cache_keys import rebalancing_analysis_key

        uid, pid = uuid.uuid4(), uuid.uuid4()
        keys = {
            rebalancing_analysis_key(uid, pid, "all", None),
            rebalancing_analysis_key(uid, pid, "all", 5000.0),
            rebalancing_analysis_key(uid, pid, "all", None, 5000.0),
        }
        assert len(keys) == 3

    @pytest.mark.parametrize(
        ("query", "status", "expected_delta"),
        # 정상 값은 응답 모델 검증 전 인자만 본다(분석 결과는 mock)
        [("deposit_krw_delta=-50000", None, -50000.0), ("deposit_krw_delta=nan", 422, None)],
    )
    def test_route_passes_delta(self, override_settings, query, status, expected_delta):
        user = make_user()
        db = _make_mock_db()
        portfolio = SimpleNamespace(id=uuid.uuid4(), user_id=user.id)
        db.scalar = AsyncMock(return_value=portfolio)
        analyze = AsyncMock(return_value=_MOCK_ANALYSIS)

        app = setup_app(user, db)
        try:
            with (
                patch("app.api.v1.rebalancing.get_owned_or_404", new=AsyncMock(return_value=portfolio)),
                patch("app.api.v1.rebalancing.analyze_portfolio_rebalancing", new=analyze),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.get(
                    f"/api/v1/rebalancing/portfolios/{portfolio.id}/analyze?{query}",
                    headers={"Authorization": "Bearer fake"},
                )
            if status is not None:
                assert resp.status_code == status
            if expected_delta is not None:
                assert analyze.await_args.args[6] == expected_delta
            else:
                analyze.assert_not_awaited()
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)
