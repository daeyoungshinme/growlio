"""설정 API 테스트 (GET/PUT /api/v1/settings)."""

from datetime import date
from decimal import Decimal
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
    db.execute = AsyncMock(return_value=result)
    db.commit = AsyncMock()
    db.add = MagicMock()
    return db


class TestGetSettings:
    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/settings")
        assert resp.status_code == 401

    def test_returns_200_no_settings_row(self, override_settings):
        """UserSettings 행 없을 때 기본값 반환."""
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get("/api/v1/settings", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
            data = resp.json()
            assert data["has_kis"] is False
            assert data["has_dart"] is False
            assert data["user_email"] == "test@example.com"
            assert data["auto_rebalancing_max_order_value_krw"] == 50_000_000.0
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_returns_200_with_settings_row(self, override_settings):
        """UserSettings 행 있을 때 실제 값 반환."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(
            dart_api_key="encrypted_key",
            goal_amount=100_000_000,
            goal_annual_return_pct=7.0,
            annual_deposit_goal=10_000_000,
            monthly_deposit_amount=0,
            retirement_target_year=2045,
            annual_dividend_goal=None,
            notification_email=None,
            fcm_token=None,
            composite_signal_alerts_enabled=True,
            market_signal_daily_digest_enabled=False,
            year_end_tax_reminder_enabled=False,
            goal_achievement_alerts_enabled=True,
            monthly_report_enabled=True,
            recommendation_drift_alert_enabled=False,
            challenge_reminders_enabled=False,
            goal_candidate_tickers=None,
            goal_risk_tolerance=None,
            goal_max_weight_pct=None,
            goal_cagr_lookback_years=None,
            goal_short_term_equity_floor_pct=None,
            goal_bond_ceiling_pct=None,
            goal_cash_ceiling_pct=None,
            age_group="TWENTIES",
            birth_year=1995,
            income_bracket="UNDER_55M",
            retirement_monthly_expense_krw=Decimal("3000000.00"),
            retirement_inflation_pct=None,
            retirement_post_return_pct=None,
            retirement_end_age=90,
            retirement_pension_monthly_krw=None,
            retirement_pension_start_age=None,
            retirement_expense_set_on=date(2026, 12, 14),
            retirement_pension_set_on=None,
            auto_rebalancing_daily_value_cap_krw=None,
        )
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get("/api/v1/settings", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
            data = resp.json()
            assert data["has_dart"] is True
            assert data["goal_amount"] == 100_000_000
            assert data["retirement_monthly_expense_krw"] == 3_000_000
            assert data["retirement_end_age"] == 90
            assert data["retirement_expense_set_on"] == "2026-12-14"
            assert data["retirement_pension_set_on"] is None
            assert data["retirement_inflation_pct"] is None
            # 저장된 0은 0으로 돌려준다(검증기가 0을 허용) — 미설정(NULL)만 None
            assert data["monthly_deposit_amount"] == 0
            assert data["annual_dividend_goal"] is None
            assert data["goal_candidate_tickers"] == []
            # 신규 추천 설정 컬럼이 NULL이면 기존 하드코딩 기본값과 동일하게 echo된다
            assert data["goal_risk_tolerance"] == "CONSERVATIVE"
            assert data["goal_max_weight_pct"] == 40.0
            assert data["goal_cagr_lookback_years"] == 10
            assert data["age_group"] == "TWENTIES"
            assert data["income_bracket"] == "UNDER_55M"
            assert data["birth_year"] == 1995
            assert data["goal_short_term_equity_floor_pct"] == 80.0
            assert data["goal_bond_ceiling_pct"] is None
            assert data["goal_cash_ceiling_pct"] is None
            assert data["auto_rebalancing_max_order_value_krw"] == 50_000_000.0
            assert data["auto_rebalancing_daily_value_cap_krw"] is None
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestUpdateGoal:
    def test_put_goal_returns_200(self, override_settings):
        """목표 금액 업데이트."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(
            goal_amount=None,
            goal_annual_return_pct=None,
            annual_deposit_goal=None,
            monthly_deposit_amount=None,
            retirement_target_year=None,
            goal_start_date=None,
            goal_initial_amount=None,
            annual_dividend_goal=None,
        )
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal",
                    json={"goal_amount": 200_000_000},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200, resp.text
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_with_all_fields(self, override_settings):
        """모든 목표 필드 동시 업데이트."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(
            goal_amount=None,
            goal_annual_return_pct=None,
            annual_deposit_goal=None,
            monthly_deposit_amount=None,
            retirement_target_year=None,
            goal_start_date=None,
            goal_initial_amount=None,
            annual_dividend_goal=None,
        )
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal",
                    json={
                        "goal_amount": 200_000_000,
                        "goal_annual_return_pct": 7.0,
                        "annual_deposit_goal": 10_000_000,
                        "monthly_deposit_amount": 800_000,
                        "retirement_target_year": 2045,
                        "goal_start_date": "2026-01-01",
                        "goal_initial_amount": 5_000_000,
                        "annual_dividend_goal": 12_000_000,
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200, resp.text
            # Date 컬럼(plans/114 B) — datetime으로 저장하면 asyncpg가 date 파라미터를 거부한다
            assert settings.goal_start_date == date(2026, 1, 1)
            assert type(settings.goal_start_date) is date
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_with_birth_year_derives_age_group(self, override_settings):
        """birth_year를 보내면 age_group이 자동 파생되어 함께 저장된다(온보딩 전용)."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(
            goal_amount=None,
            goal_annual_return_pct=None,
            annual_deposit_goal=None,
            monthly_deposit_amount=None,
            retirement_target_year=None,
            goal_start_date=None,
            goal_initial_amount=None,
            annual_dividend_goal=None,
            birth_year=None,
            age_group=None,
        )
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal",
                    json={"goal_amount": 200_000_000, "retirement_target_year": 2045, "birth_year": 1995},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.birth_year == 1995
            assert settings.age_group == "THIRTIES"
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_null_clears_and_omitted_keeps(self, override_settings):
        """명시적 null은 값을 비우고, 생략한 필드는 그대로 둔다(입력을 지워도 이전 목표가 남던 버그)."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(
            goal_amount=300_000_000,
            goal_annual_return_pct=7.0,
            annual_deposit_goal=10_000_000,
            monthly_deposit_amount=800_000,
            retirement_target_year=2045,
            goal_start_date=None,
            goal_initial_amount=None,
            annual_dividend_goal=12_000_000,
            birth_year=1990,
            age_group="THIRTIES",
        )
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal",
                    json={"annual_dividend_goal": None, "retirement_target_year": None, "birth_year": None},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.annual_dividend_goal is None
            assert settings.retirement_target_year is None
            assert settings.birth_year is None
            # 생략한 필드는 유지
            assert settings.goal_amount == 300_000_000
            assert settings.monthly_deposit_amount == 800_000
            # 출생연도를 지워도 직접 고를 수 있는 age_group은 유지
            assert settings.age_group == "THIRTIES"
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_rejects_invalid_birth_year(self, override_settings):
        """미래 출생연도는 422 반환."""
        user = make_user()
        db = _make_mock_db()

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal",
                    json={"birth_year": 3000},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_rejects_negative_amount(self, override_settings):
        """음수 목표 금액은 422 반환."""
        user = make_user()
        db = _make_mock_db()

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal",
                    json={"goal_amount": -1000},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestUpdateRetirementPlan:
    """은퇴 생활비 계획 저장(plans/224)."""

    def _put(self, settings, payload):
        from app.api.deps import get_current_user
        from app.core.database import get_db

        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=settings)
        app = setup_app(make_user(), db)
        try:
            with (
                patch("app.api.v1.settings.invalidate_goal_recommendation_caches", AsyncMock()) as recommendation,
                patch("app.api.v1.settings.invalidate_user_caches", AsyncMock()) as user_caches,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.put("/api/v1/settings/goal", json=payload, headers={"Authorization": "Bearer fake"})
        finally:
            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)
        return resp, recommendation, user_caches

    def test_living_expense_only_keeps_recommendation_cache(self, override_settings):
        settings = SimpleNamespace(retirement_monthly_expense_krw=None, retirement_end_age=95, goal_amount=1.0)
        resp, recommendation, user_caches = self._put(
            settings, {"retirement_monthly_expense_krw": 3_000_000, "retirement_end_age": None}
        )
        assert resp.status_code == 200, resp.text
        assert settings.retirement_monthly_expense_krw == 3_000_000
        assert settings.retirement_end_age is None
        assert settings.goal_amount == 1.0
        recommendation.assert_not_awaited()
        user_caches.assert_not_awaited()

    def test_amount_date_follows_only_sent_amounts(self, override_settings):
        """금액을 보낼 때만 입력일이 오늘로 바뀌고, 지우면 함께 비운다. 같은 금액도 다시 보내면 오늘 기준."""
        old = date(2024, 1, 5)
        settings = SimpleNamespace(
            retirement_monthly_expense_krw=3_000_000,
            retirement_expense_set_on=old,
            retirement_pension_monthly_krw=1_000_000,
            retirement_pension_set_on=old,
        )
        with patch("app.api.v1.settings.today_kst", return_value=date(2026, 12, 14)):
            self._put(settings, {"retirement_end_age": 95})
            assert (settings.retirement_expense_set_on, settings.retirement_pension_set_on) == (old, old)

            self._put(settings, {"retirement_monthly_expense_krw": 3_000_000})
            assert settings.retirement_expense_set_on == date(2026, 12, 14)
            assert settings.retirement_pension_set_on == old

            self._put(settings, {"retirement_pension_monthly_krw": None})
            assert settings.retirement_pension_set_on is None

    def test_with_retirement_year_invalidates_caches(self, override_settings):
        settings = SimpleNamespace(retirement_monthly_expense_krw=None, retirement_target_year=None)
        resp, recommendation, user_caches = self._put(
            settings, {"retirement_monthly_expense_krw": 3_000_000, "retirement_target_year": 2050}
        )
        assert resp.status_code == 200, resp.text
        assert settings.retirement_target_year == 2050
        recommendation.assert_awaited_once()
        user_caches.assert_awaited_once()


class TestUpdateCompositeSignalAlerts:
    def test_put_composite_signal_alerts_returns_200_and_sets_flag(self, override_settings):
        """복합신호(시장/리스크) 알림 수신 여부를 유저 단위로 저장한다."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(composite_signal_alerts_enabled=True)
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/composite-signal-alerts",
                    json={"enabled": False},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.composite_signal_alerts_enabled is False
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_composite_signal_alerts_invalidates_analysis_cache(self, override_settings, monkeypatch):
        """진단 캐시의 diagnosis_context가 이 설정으로 계산되므로 토글 즉시 비워야 한다."""
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=SimpleNamespace(composite_signal_alerts_enabled=True))
        invalidate = AsyncMock()
        monkeypatch.setattr("app.api.v1.settings.invalidate_rebalancing_analysis_cache_all", invalidate)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/composite-signal-alerts",
                    json={"enabled": False},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            invalidate.assert_awaited_once()
            assert invalidate.await_args.args[1] == user.id
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_composite_signal_alerts_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put("/api/v1/settings/composite-signal-alerts", json={"enabled": True})
        assert resp.status_code == 401


class TestUpdateMarketSignalDigest:
    def test_put_market_signal_digest_returns_200_and_sets_flag(self, override_settings):
        """시장신호 매일 요약(08:30 KST) 수신 여부를 유저 단위로 저장한다 — 기본값 OFF의 옵트인 설정."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(market_signal_daily_digest_enabled=False)
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/market-signal-digest",
                    json={"enabled": True},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.market_signal_daily_digest_enabled is True
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_market_signal_digest_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put("/api/v1/settings/market-signal-digest", json={"enabled": True})
        assert resp.status_code == 401


class TestUpdateAutoRebalancingDailyCap:
    def test_put_daily_cap_returns_200_and_sets_value(self, override_settings):
        """AUTO 리밸런싱 유저 단위 하루 합산 거래대금 상한을 저장한다."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(auto_rebalancing_daily_value_cap_krw=None)
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/auto-rebalancing-daily-cap",
                    json={"daily_value_cap_krw": 80_000_000.0},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.auto_rebalancing_daily_value_cap_krw == 80_000_000.0
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_daily_cap_accepts_null_to_clear(self, override_settings):
        """None(미지정)으로 다시 보내면 무제한(기본값)으로 되돌아간다."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(auto_rebalancing_daily_value_cap_krw=80_000_000.0)
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/auto-rebalancing-daily-cap",
                    json={"daily_value_cap_krw": None},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.auto_rebalancing_daily_value_cap_krw is None
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_daily_cap_rejects_zero_or_negative(self, override_settings):
        user = make_user()
        db = _make_mock_db()

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/auto-rebalancing-daily-cap",
                    json={"daily_value_cap_krw": 0},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_daily_cap_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put("/api/v1/settings/auto-rebalancing-daily-cap", json={"daily_value_cap_krw": 100.0})
        assert resp.status_code == 401


class TestUpdateIncomeBracket:
    def test_put_income_bracket_sets_and_clears(self, override_settings):
        """절세 액션 플랜의 연금 공제율 분기용 소득 구간 — 설정 후 null로 해제할 수 있다."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(income_bracket=None)
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/income-bracket",
                    json={"income_bracket": "UNDER_55M"},
                    headers={"Authorization": "Bearer fake"},
                )
                assert resp.status_code == 200
                assert settings.income_bracket == "UNDER_55M"
                resp = client.put(
                    "/api/v1/settings/income-bracket",
                    json={"income_bracket": None},
                    headers={"Authorization": "Bearer fake"},
                )
                assert resp.status_code == 200
                assert settings.income_bracket is None
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_income_bracket_rejects_unknown_value(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=SimpleNamespace(income_bracket=None))

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/income-bracket",
                    json={"income_bracket": "70000000"},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestUpdateGoalAchievementAlerts:
    def test_put_goal_achievement_alerts_returns_200_and_sets_flag(self, override_settings):
        """자산/입금/배당 목표 달성 알림 수신 여부를 유저 단위로 저장한다 — 기본값 ON에서 끌 수 있어야 한다."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(goal_achievement_alerts_enabled=True)
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal-achievement-alerts",
                    json={"enabled": False},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.goal_achievement_alerts_enabled is False
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_achievement_alerts_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put("/api/v1/settings/goal-achievement-alerts", json={"enabled": True})
        assert resp.status_code == 401


class TestUpdateMonthlyReportAlerts:
    def test_put_monthly_report_alerts_returns_200_and_sets_flag(self, override_settings):
        """월간 리포트 수신 여부를 유저 단위로 저장한다 — 기본값 ON에서 끌 수 있어야 한다."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(monthly_report_enabled=True)
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/monthly-report-alerts",
                    json={"enabled": False},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.monthly_report_enabled is False
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_monthly_report_alerts_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put("/api/v1/settings/monthly-report-alerts", json={"enabled": True})
        assert resp.status_code == 401


class TestUpdateGoalCandidateTickers:
    def test_put_goal_candidate_tickers_returns_200_and_saves_list(self, override_settings):
        """목표 역산 추천용 사용자 등록 후보 ETF 목록을 저장한다."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(goal_candidate_tickers=None)
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal-candidate-tickers",
                    json={
                        "tickers": [{"ticker": "TLT", "name": "iShares 20+ Year Treasury Bond ETF", "market": "NYSE"}]
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.goal_candidate_tickers == [
                {
                    "ticker": "TLT",
                    "name": "iShares 20+ Year Treasury Bond ETF",
                    "market": "NYSE",
                    "asset_class": "EQUITY",
                    "index_region": None,
                }
            ]
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_candidate_tickers_rejects_over_twenty(self, override_settings):
        """후보 ETF가 20개를 초과하면 422를 반환한다."""
        user = make_user()
        db = _make_mock_db()

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal-candidate-tickers",
                    json={"tickers": [{"ticker": f"T{i}", "name": f"ETF {i}", "market": "NYSE"} for i in range(21)]},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_candidate_tickers_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put("/api/v1/settings/goal-candidate-tickers", json={"tickers": []})
        assert resp.status_code == 401


class TestUpdateGoalRecommendationOptions:
    def test_put_goal_recommendation_options_returns_200_and_saves_fields(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(
            goal_risk_tolerance=None,
            goal_max_weight_pct=None,
            goal_cagr_lookback_years=None,
            goal_short_term_equity_floor_pct=None,
            goal_bond_ceiling_pct=None,
            goal_cash_ceiling_pct=None,
            age_group=None,
        )
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal-recommendation-options",
                    json={
                        "risk_tolerance": "AGGRESSIVE",
                        "max_weight_pct": 25.0,
                        "cagr_lookback_years": 5,
                        "short_term_equity_floor_pct": 60.0,
                        "age_group": "THIRTIES",
                        "bond_ceiling_pct": 30.0,
                        "cash_ceiling_pct": 20.0,
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.goal_risk_tolerance == "AGGRESSIVE"
            assert settings.goal_max_weight_pct == 25.0
            assert settings.goal_cagr_lookback_years == 5
            assert settings.goal_short_term_equity_floor_pct == 60.0
            assert settings.age_group == "THIRTIES"
            assert settings.goal_bond_ceiling_pct == 30.0
            assert settings.goal_cash_ceiling_pct == 20.0
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_recommendation_options_rejects_bond_ceiling_out_of_range(self, override_settings):
        user = make_user()
        db = _make_mock_db()

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal-recommendation-options",
                    json={
                        "risk_tolerance": "BALANCED",
                        "max_weight_pct": 40.0,
                        "cagr_lookback_years": 10,
                        "bond_ceiling_pct": 150.0,
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_recommendation_options_rejects_short_term_equity_floor_out_of_range(self, override_settings):
        user = make_user()
        db = _make_mock_db()

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal-recommendation-options",
                    json={
                        "risk_tolerance": "BALANCED",
                        "max_weight_pct": 40.0,
                        "cagr_lookback_years": 10,
                        "short_term_equity_floor_pct": 150.0,
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_recommendation_options_rejects_invalid_age_group(self, override_settings):
        user = make_user()
        db = _make_mock_db()

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal-recommendation-options",
                    json={
                        "risk_tolerance": "BALANCED",
                        "max_weight_pct": 40.0,
                        "cagr_lookback_years": 10,
                        "short_term_equity_floor_pct": 80.0,
                        "age_group": "TEENS",
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_recommendation_options_rejects_max_weight_out_of_range(self, override_settings):
        user = make_user()
        db = _make_mock_db()

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal-recommendation-options",
                    json={"risk_tolerance": "BALANCED", "max_weight_pct": 5.0, "cagr_lookback_years": 5},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_recommendation_options_rejects_invalid_lookback_years(self, override_settings):
        user = make_user()
        db = _make_mock_db()

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/goal-recommendation-options",
                    json={"risk_tolerance": "BALANCED", "max_weight_pct": 40.0, "cagr_lookback_years": 7},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_goal_recommendation_options_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(
                "/api/v1/settings/goal-recommendation-options",
                json={"risk_tolerance": "CONSERVATIVE", "max_weight_pct": 40.0, "cagr_lookback_years": 10},
            )
        assert resp.status_code == 401


class TestUpdateDartKey:
    def test_put_dart_returns_200(self, override_settings):
        """DART API 키 저장 성공."""
        from unittest.mock import patch as _patch

        user = make_user()
        db = _make_mock_db()
        settings_row = SimpleNamespace(dart_api_key=None)
        db.scalar = AsyncMock(return_value=settings_row)

        app = setup_app(user, db)
        try:
            with (
                _patch("app.api.v1.settings.encrypt", return_value="enc_key"),
                _patch("app.api.v1.settings.reset_corp_code_failures") as mock_reset,
                _patch("app.api.v1.settings.invalidate_dividend_caches", new_callable=AsyncMock) as mock_invalidate,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.put(
                    "/api/v1/settings/dart",
                    json={"api_key": "test_dart_key"},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            # plans/117 B1: 키 없이 계산된 종목별 배당(DPS 0) 캐시를 지우고 이전 실패 기록을 푼다
            mock_reset.assert_called_once()
            assert mock_invalidate.await_args.args[1] == user.id
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_dart_strips_whitespace(self, override_settings):
        """plans/118 B1: 붙여넣은 키의 앞뒤 공백·개행을 지운 뒤 암호화한다."""
        from unittest.mock import patch as _patch

        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=SimpleNamespace(dart_api_key=None))
        app = setup_app(user, db)
        try:
            with (
                _patch("app.api.v1.settings.encrypt", return_value="enc_key") as mock_encrypt,
                _patch("app.api.v1.settings.reset_corp_code_failures"),
                _patch("app.api.v1.settings.invalidate_dividend_caches", new_callable=AsyncMock),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                ok = client.put(
                    "/api/v1/settings/dart", json={"api_key": "  key123\n"}, headers={"Authorization": "Bearer fake"}
                )
                blank = client.put(
                    "/api/v1/settings/dart", json={"api_key": "   "}, headers={"Authorization": "Bearer fake"}
                )
            assert ok.status_code == 200
            mock_encrypt.assert_called_once_with("key123")
            assert blank.status_code == 422
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_delete_dart_invalidates_dividend_caches(self, override_settings):
        """plans/118 B1: 삭제도 저장과 대칭으로 배당 캐시를 지운다."""
        from unittest.mock import patch as _patch

        user = make_user()
        db = _make_mock_db()
        row = SimpleNamespace(dart_api_key="enc")
        db.scalar = AsyncMock(return_value=row)
        app = setup_app(user, db)
        try:
            with (
                _patch("app.api.v1.settings.get_settings_row", new_callable=AsyncMock, return_value=row),
                _patch("app.api.v1.settings.invalidate_dividend_caches", new_callable=AsyncMock) as mock_invalidate,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.delete("/api/v1/settings/dart", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
            assert row.dart_api_key is None
            assert mock_invalidate.await_args.args[1] == user.id
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)


class TestUpdateChallengeReminders:
    def test_put_challenge_reminders_returns_200_and_sets_flag(self, override_settings):
        """적립 챌린지 알림 수신 여부를 유저 단위로 저장한다 — 옵트인(기본 OFF)."""
        user = make_user()
        db = _make_mock_db()
        settings = SimpleNamespace(challenge_reminders_enabled=False)
        db.scalar = AsyncMock(return_value=settings)

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    "/api/v1/settings/challenge-reminders",
                    json={"enabled": True},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert settings.challenge_reminders_enabled is True
        finally:
            from app.api.deps import get_current_user
            from app.core.database import get_db

            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

    def test_put_challenge_reminders_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put("/api/v1/settings/challenge-reminders", json={"enabled": True})
        assert resp.status_code == 401


class TestPushToken:
    """같은 기기 토큰이 다른 사용자 row에 남지 않게 한다 (plans/61 A4)."""

    def _put(self, payload):
        from unittest.mock import patch

        user = make_user()
        db = _make_mock_db()
        row = SimpleNamespace(fcm_token="old")
        app = setup_app(user, db)
        with (
            patch("app.api.v1.settings.get_or_create_settings", AsyncMock(return_value=row)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put("/api/v1/settings/push-token", json=payload)
        return resp, db, row, user

    def test_register_detaches_token_from_other_users(self, override_settings):
        resp, db, row, user = self._put({"fcm_token": "device-token"})
        assert resp.status_code == 200
        assert row.fcm_token == "device-token"
        stmt = db.execute.call_args_list[0][0][0]
        sql = str(stmt.compile(compile_kwargs={"literal_binds": True}))
        assert sql.startswith("UPDATE user_settings SET fcm_token=NULL")
        assert "fcm_token = 'device-token'" in sql
        assert f"user_id != '{user.id.hex}'" in sql or f"user_id != '{user.id}'" in sql

    def test_clear_does_not_touch_other_users(self, override_settings):
        resp, db, row, _ = self._put({"fcm_token": None})
        assert resp.status_code == 200
        assert row.fcm_token is None
        db.execute.assert_not_called()


# 경로 → 컬럼 매핑을 고정한다(plans/91 D). 테이블(_TOGGLE_SETTINGS)을 읽지 않고 기대값을 따로 적어 오배선을 잡는다.
_TOGGLE_CASES = [
    ("composite-signal-alerts", "composite_signal_alerts_enabled", True),
    ("market-signal-digest", "market_signal_daily_digest_enabled", False),
    ("year-end-tax-reminder", "year_end_tax_reminder_enabled", False),
    ("goal-achievement-alerts", "goal_achievement_alerts_enabled", False),
    ("monthly-report-alerts", "monthly_report_enabled", False),
    ("recommendation-drift-alert", "recommendation_drift_alert_enabled", False),
    ("challenge-reminders", "challenge_reminders_enabled", False),
]


@pytest.mark.parametrize(("path", "column", "invalidates_analysis"), _TOGGLE_CASES)
@pytest.mark.parametrize("enabled", [True, False])
def test_toggle_put_sets_only_its_column(override_settings, monkeypatch, path, column, invalidates_analysis, enabled):
    user = make_user()
    db = _make_mock_db()
    row = SimpleNamespace(**{c: None for _, c, _ in _TOGGLE_CASES})
    db.scalar = AsyncMock(return_value=row)
    invalidate = AsyncMock()
    monkeypatch.setattr("app.api.v1.settings.invalidate_rebalancing_analysis_cache_all", invalidate)

    app = setup_app(user, db)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(
                f"/api/v1/settings/{path}", json={"enabled": enabled}, headers={"Authorization": "Bearer fake"}
            )
        assert resp.status_code == 200
        assert resp.json()["detail"].endswith("저장되었습니다")
        assert getattr(row, column) is enabled
        assert all(getattr(row, c) is None for _, c, _ in _TOGGLE_CASES if c != column)
        db.commit.assert_awaited_once()
        assert invalidate.await_count == (1 if invalidates_analysis else 0)
    finally:
        from app.api.deps import get_current_user
        from app.core.database import get_db

        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
