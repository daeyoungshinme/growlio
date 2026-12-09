"""외부(자매 앱) 읽기 전용 API 테스트 (GET /api/v1/external/accounts)."""

from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from tests.api_helpers import setup_app


def _make_user():
    return SimpleNamespace(id=uuid.uuid4(), email="test@example.com", display_name="테스트", is_active=True)


def _make_account(user_id, **overrides):
    defaults = dict(
        id=uuid.uuid4(),
        user_id=user_id,
        name="테스트 계좌",
        asset_type="BANK_ACCOUNT",
        manual_amount=1000.0,
        data_source="MANUAL",
        deposit_krw=None,
        deposit_usd=None,
        manual_updated_at=None,
        tx_import_enabled=False,
        include_in_total=True,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _make_mock_db():
    from sqlalchemy.ext.asyncio import AsyncSession

    db = AsyncMock(spec=AsyncSession)
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


class TestListAccountBalances:
    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/external/accounts")
        assert resp.status_code == 401

    def test_uses_latest_snapshot_when_available(self, override_settings):
        user = _make_user()
        account = _make_account(user.id)
        db = AsyncMock()
        app = setup_app(user, db)
        snapshot = SimpleNamespace(
            amount_krw=1_234_000.0, snapshot_date=date(2026, 8, 1), invested_amount=None, unrealized_pnl=None
        )

        with (
            patch("app.api.v1.external._list_accounts", AsyncMock(return_value=[account])),
            patch(
                "app.api.v1.external.get_latest_snapshots_by_account",
                AsyncMock(return_value={account.id: snapshot}),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/external/accounts")

        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 1
        assert body[0]["id"] == str(account.id)
        assert body[0]["current_value_krw"] == 1_234_000.0
        assert body[0]["as_of"] == "2026-08-01"

    def test_falls_back_to_manual_amount_without_snapshot(self, override_settings):
        user = _make_user()
        account = _make_account(user.id, manual_amount=500_000.0)
        db = AsyncMock()
        app = setup_app(user, db)

        with (
            patch("app.api.v1.external._list_accounts", AsyncMock(return_value=[account])),
            patch("app.api.v1.external.get_latest_snapshots_by_account", AsyncMock(return_value={})),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/external/accounts")

        assert resp.status_code == 200
        body = resp.json()
        assert body[0]["current_value_krw"] == 500_000.0
        assert body[0]["as_of"] is None
        assert body[0]["include_in_total"] is True

    def test_marks_accounts_excluded_from_total(self, override_settings):
        """합산 제외 계좌도 내려주되 표시한다 — nestlio가 순자산에서 거른다(plans/212 B3)."""
        user = _make_user()
        kept = _make_account(user.id)
        excluded = _make_account(user.id, include_in_total=False)
        app = setup_app(user, AsyncMock())

        with (
            patch("app.api.v1.external._list_accounts", AsyncMock(return_value=[kept, excluded])),
            patch("app.api.v1.external.get_latest_snapshots_by_account", AsyncMock(return_value={})),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/external/accounts")

        flags = {row["id"]: row["include_in_total"] for row in resp.json()}
        assert flags == {str(kept.id): True, str(excluded.id): False}


class TestListRealEstateItems:
    """부동산 시세/담보대출 분리 조회 (GET /api/v1/external/real-estate)."""

    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/external/real-estate")
        assert resp.status_code == 401

    def test_filters_to_real_estate_accounts_only(self, override_settings):
        user = _make_user()
        bank = _make_account(user.id, asset_type="BANK_ACCOUNT", manual_amount=1_000_000.0)
        real_estate = _make_account(
            user.id,
            asset_type="REAL_ESTATE",
            manual_amount=500_000_000.0,
            real_estate_details={
                "address": "서울시 강남구",
                "property_type": "아파트",
                "purchase_price_krw": 400_000_000.0,
                "purchase_date": "2020-01-01",
                "mortgage_balance_krw": 150_000_000.0,
            },
        )
        db = AsyncMock()
        app = setup_app(user, db)

        with (
            patch("app.api.v1.external._list_accounts", AsyncMock(return_value=[bank, real_estate])),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/external/real-estate")

        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 1
        item = body[0]
        assert item["id"] == str(real_estate.id)
        assert item["address"] == "서울시 강남구"
        assert item["property_type"] == "아파트"
        assert item["market_value_krw"] == 500_000_000.0
        assert item["mortgage_balance_krw"] == 150_000_000.0
        assert item["net_equity_krw"] == 350_000_000.0
        assert item["purchase_price_krw"] == 400_000_000.0
        assert item["purchase_date"] == "2020-01-01"

    def test_defaults_mortgage_to_zero_when_details_missing(self, override_settings):
        user = _make_user()
        real_estate = _make_account(
            user.id,
            asset_type="REAL_ESTATE",
            manual_amount=300_000_000.0,
            real_estate_details=None,
        )
        db = AsyncMock()
        app = setup_app(user, db)

        with (
            patch("app.api.v1.external._list_accounts", AsyncMock(return_value=[real_estate])),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/external/real-estate")

        assert resp.status_code == 200
        body = resp.json()
        assert body[0]["mortgage_balance_krw"] == 0
        assert body[0]["net_equity_krw"] == 300_000_000.0
        assert body[0]["address"] is None

    def test_returns_empty_list_when_no_real_estate_accounts(self, override_settings):
        user = _make_user()
        bank = _make_account(user.id, asset_type="BANK_ACCOUNT")
        db = AsyncMock()
        app = setup_app(user, db)

        with (
            patch("app.api.v1.external._list_accounts", AsyncMock(return_value=[bank])),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/external/real-estate")

        assert resp.status_code == 200
        assert resp.json() == []


class TestCreateExternalTransaction:
    """nestlio 저축/투자 내역 반영 (POST /api/v1/external/transactions)."""

    def _patches(self, account, snapshot=None, positions=None):
        return (
            patch("app.api.v1.external._get_owned_account", AsyncMock(return_value=account)),
            patch("app.api.v1.external.get_cache_store", AsyncMock(return_value=None)),
            patch("app.api.v1.external.require_live_usd_krw", AsyncMock(return_value=1300.0)),
            patch(
                "app.api.v1.external.get_latest_snapshot_with_positions",
                AsyncMock(return_value=(snapshot, positions or [])),
            ),
            patch("app.services.accounts.snapshot_service.upsert_snapshot", AsyncMock()),
            patch("app.api.v1.external.invalidate_asset_account_caches", AsyncMock()),
        )

    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(
                "/api/v1/external/transactions",
                json={
                    "account_id": str(uuid.uuid4()),
                    "transaction_type": "DEPOSIT",
                    "amount": 100000,
                    "transaction_date": "2026-08-01",
                },
            )
        assert resp.status_code == 401

    def test_manual_account_deposit_adjusts_deposit_krw_and_snapshots(self, override_settings):
        user = _make_user()
        account = _make_account(user.id, data_source="MANUAL", deposit_krw=100_000.0, deposit_usd=None)
        db = _make_mock_db()
        app = setup_app(user, db)

        patches = self._patches(account)
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4] as upsert_mock,
            patches[5] as invalidate,
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(
                "/api/v1/external/transactions",
                json={
                    "account_id": str(account.id),
                    "transaction_type": "DEPOSIT",
                    "amount": 50_000,
                    "transaction_date": "2026-08-01",
                    "notes": "적금 이체",
                },
            )

        assert resp.status_code == 201
        # 입출금은 보유를 바꾸지 않는다 — 무거운 추천·위험 캐시는 남긴다(plans/159 D2)
        assert invalidate.await_args.kwargs == {"positions_changed": False, "holdings_changed": False}
        body = resp.json()
        assert body["deposit_krw_adjusted"] is True
        assert body["deposit_krw"] == 150_000.0
        assert account.deposit_krw == 150_000.0
        assert account.manual_updated_at is None  # 차액 반영은 사용자가 확인한 잔액이 아니다(plans/177 A1)
        upsert_mock.assert_awaited_once()
        assert db.add.call_count == 1  # Transaction row만 add (계좌는 기존 ORM 객체 수정)
        # 동시 입금이 겹쳐도 금액이 사라지지 않게 계좌 행을 잠그고 최신 값을 읽는다(plans/109 B6)
        db.refresh.assert_any_await(account, with_for_update=True)

    def test_manual_account_deposit_copies_positions_into_new_snapshot(self, override_settings):
        """보유종목이 있는 수동 계좌에 입금하면 오늘 스냅샷에도 포지션이 복사돼야 한다(계좌 수정 경로와 동일).

        예전엔 이 경로만 복사를 빠뜨려 오늘 스냅샷의 포지션 행이 비었다.
        """
        user = _make_user()
        account = _make_account(user.id, data_source="MANUAL", deposit_krw=100_000.0, deposit_usd=None)
        db = _make_mock_db()
        app = setup_app(user, db)
        position = SimpleNamespace(ticker="005930", market="KOSPI", qty=10, avg_price=10_000.0, current_price=15_000.0)
        new_snap = SimpleNamespace(id=uuid.uuid4())

        patches = self._patches(account, positions=[position])
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patch(
                "app.services.accounts.snapshot_service.upsert_snapshot", AsyncMock(return_value=new_snap)
            ) as upsert_mock,
            patch("app.services.accounts.snapshot_service.sync_snapshot_positions", AsyncMock()) as sync_mock,
            patches[5],
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(
                "/api/v1/external/transactions",
                json={
                    "account_id": str(account.id),
                    "transaction_type": "DEPOSIT",
                    "amount": 50_000,
                    "transaction_date": "2026-08-01",
                },
            )

        assert resp.status_code == 201
        assert upsert_mock.call_args.kwargs["amount_krw"] == 150_000.0 + 150_000.0
        sync_mock.assert_awaited_once()
        assert sync_mock.call_args.kwargs["snapshot_id"] == new_snap.id
        assert sync_mock.call_args.kwargs["positions"] == [position]

    def test_manual_account_withdrawal_subtracts_deposit_krw(self, override_settings):
        user = _make_user()
        account = _make_account(user.id, data_source="MANUAL", deposit_krw=100_000.0, deposit_usd=None)
        db = _make_mock_db()
        app = setup_app(user, db)

        patches = self._patches(account)
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(
                "/api/v1/external/transactions",
                json={
                    "account_id": str(account.id),
                    "transaction_type": "WITHDRAWAL",
                    "amount": 30_000,
                    "transaction_date": "2026-08-01",
                },
            )

        assert resp.status_code == 201
        assert resp.json()["deposit_krw"] == 70_000.0

    def _post(self, account, upsert_mock, tx_type="DEPOSIT", amount=50_000):
        user = _make_user()
        account.user_id = user.id
        db = _make_mock_db()
        app = setup_app(user, db)
        patches = self._patches(account)
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patch("app.api.v1.external.upsert_snapshot", upsert_mock),
            patches[5],
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            return client.post(
                "/api/v1/external/transactions",
                json={
                    "account_id": str(account.id),
                    "transaction_type": tx_type,
                    "amount": amount,
                    "transaction_date": "2026-08-01",
                },
            )

    def test_manual_amount_account_adds_to_balance_not_deposit(self, override_settings):
        """plans/116 B2: 금액 직접 입력 계좌는 manual_amount에 더한다 — 예수금에 넣으면 잔액이 입금액만 남았다."""
        account = _make_account(uuid.uuid4(), asset_type="BANK_ACCOUNT", manual_amount=300_000_000.0)
        upsert_mock = AsyncMock()
        resp = self._post(account, upsert_mock)
        assert resp.status_code == 201
        assert resp.json()["deposit_krw_adjusted"] is False
        assert account.deposit_krw is None
        assert account.manual_amount == 300_050_000.0
        assert upsert_mock.call_args.kwargs["amount_krw"] == 300_050_000.0

    def test_real_estate_records_history_only(self, override_settings):
        account = _make_account(uuid.uuid4(), asset_type="REAL_ESTATE", manual_amount=500_000_000.0)
        upsert_mock = AsyncMock()
        resp = self._post(account, upsert_mock, tx_type="WITHDRAWAL")
        assert resp.status_code == 201
        assert resp.json()["deposit_krw_adjusted"] is False
        assert account.manual_amount == 500_000_000.0
        assert account.deposit_krw is None
        upsert_mock.assert_not_awaited()

    def test_auto_synced_account_records_history_without_touching_deposit_krw(self, override_settings):
        user = _make_user()
        account = _make_account(
            user.id, data_source="KIS_API", asset_type="STOCK_KIS", deposit_krw=500_000.0, deposit_usd=None
        )
        db = _make_mock_db()
        app = setup_app(user, db)

        patches = self._patches(account)
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4] as upsert_mock,
            patches[5],
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(
                "/api/v1/external/transactions",
                json={
                    "account_id": str(account.id),
                    "transaction_type": "DEPOSIT",
                    "amount": 50_000,
                    "transaction_date": "2026-08-01",
                },
            )

        assert resp.status_code == 201
        body = resp.json()
        assert body["deposit_krw_adjusted"] is False
        assert body["deposit_krw"] is None
        assert account.deposit_krw == 500_000.0  # 자동연동 계좌는 손대지 않음
        upsert_mock.assert_not_awaited()

    def test_rejects_dividend_transaction_type(self, override_settings):
        user = _make_user()
        account = _make_account(user.id, data_source="MANUAL", deposit_krw=0.0)
        db = _make_mock_db()
        app = setup_app(user, db)

        patches = self._patches(account)
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(
                "/api/v1/external/transactions",
                json={
                    "account_id": str(account.id),
                    "transaction_type": "DIVIDEND",
                    "amount": 1_000,
                    "transaction_date": "2026-08-01",
                },
            )

        assert resp.status_code == 400

    @pytest.mark.parametrize("amount", [-5_000_000, 0, 1e17, "NaN"])
    def test_rejects_non_positive_or_unbounded_amount(self, override_settings, amount):
        # 음수 DEPOSIT이 MANUAL 계좌 예수금을 깎거나, 1e17이 Numeric 오버플로로 500이 나면 안 된다(계획 57 C1)
        user = _make_user()
        account = _make_account(user.id, data_source="MANUAL", deposit_krw=1_000_000.0)
        db = _make_mock_db()
        app = setup_app(user, db)

        patches = self._patches(account)
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            # JSON 리터럴 NaN을 그대로 보내려고 json= 대신 원문 본문을 쓴다
            body = (
                f'{{"account_id": "{account.id}", "transaction_type": "DEPOSIT", '
                f'"amount": {amount}, "transaction_date": "2026-08-01"}}'
            )
            resp = client.post(
                "/api/v1/external/transactions", content=body, headers={"Content-Type": "application/json"}
            )

        assert resp.status_code == 422
        assert account.deposit_krw == 1_000_000.0

    def test_returns_404_for_account_not_owned(self, override_settings):
        from fastapi import HTTPException, status

        user = _make_user()
        db = _make_mock_db()
        app = setup_app(user, db)

        with (
            patch(
                "app.api.v1.external._get_owned_account",
                AsyncMock(side_effect=HTTPException(status.HTTP_404_NOT_FOUND, "계좌를 찾을 수 없습니다")),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(
                "/api/v1/external/transactions",
                json={
                    "account_id": str(uuid.uuid4()),
                    "transaction_type": "DEPOSIT",
                    "amount": 10_000,
                    "transaction_date": "2026-08-01",
                },
            )

        assert resp.status_code == 404


class TestAccountInvestedAmount:
    def test_exposes_invested_amount_and_pnl_from_latest_snapshot(self, override_settings):
        user = _make_user()
        account = _make_account(user.id, asset_type="STOCK_KIS")
        app = setup_app(user, AsyncMock())
        snapshot = SimpleNamespace(
            amount_krw=1_200_000.0,
            snapshot_date=date(2026, 9, 1),
            invested_amount=1_000_000.0,
            unrealized_pnl=200_000.0,
        )

        with (
            patch("app.api.v1.external._list_accounts", AsyncMock(return_value=[account])),
            patch(
                "app.api.v1.external.get_latest_snapshots_by_account",
                AsyncMock(return_value={account.id: snapshot}),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            body = client.get("/api/v1/external/accounts").json()

        assert body[0]["invested_amount_krw"] == 1_000_000.0
        assert body[0]["unrealized_pnl_krw"] == 200_000.0

    def test_invested_amount_is_null_without_snapshot(self, override_settings):
        user = _make_user()
        account = _make_account(user.id)
        app = setup_app(user, AsyncMock())

        with (
            patch("app.api.v1.external._list_accounts", AsyncMock(return_value=[account])),
            patch("app.api.v1.external.get_latest_snapshots_by_account", AsyncMock(return_value={})),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            body = client.get("/api/v1/external/accounts").json()

        assert body[0]["invested_amount_krw"] is None
        assert body[0]["unrealized_pnl_krw"] is None


class TestPerformance:
    def test_returns_return_kpis_from_dashboard_summary(self, override_settings):
        user = _make_user()
        app = setup_app(user, AsyncMock())
        summary = {
            "xirr_pct": 8.5,
            "annual_return_pct": 7.2,
            "cumulative_return_pct": 15.0,
            "goal_annual_return_pct": 6.0,
            "return_goal_gap_pct": 2.5,
            "annual_deposit_goal": 12_000_000.0,
            "annual_deposit_current": 9_000_000.0,
            "deposit_achievement_pct": 75.0,
            "total_assets_krw": 1.0,  # 노출하지 않는 필드
        }

        with (
            patch("app.api.v1.external.get_dashboard_summary", AsyncMock(return_value=summary)),
            patch("app.api.v1.external.get_cache_store", AsyncMock(return_value=None)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/external/performance")

        assert resp.status_code == 200
        body = resp.json()
        assert body["xirr_pct"] == 8.5
        assert body["deposit_achievement_pct"] == 75.0
        assert "total_assets_krw" not in body


def _goal_row(**overrides):
    defaults = dict(
        goal_amount=300_000_000,
        goal_annual_return_pct=6.0,
        goal_start_date=None,
        goal_initial_amount=None,
        annual_deposit_goal=12_000_000,
        annual_dividend_goal=None,
        monthly_deposit_amount=1_000_000,
        retirement_target_year=2045,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class TestExternalGoal:
    def _get(self, row, summary=None, summary_error=None):
        user = _make_user()
        app = setup_app(user, AsyncMock())
        summary_mock = AsyncMock(return_value=summary or {}, side_effect=summary_error)
        with (
            patch("app.api.v1.external.get_settings_row", AsyncMock(return_value=row)),
            patch("app.api.v1.external.get_dashboard_summary", summary_mock),
            patch("app.api.v1.external.get_cache_store", AsyncMock(return_value=None)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/external/goal")
        assert resp.status_code == 200
        return resp.json(), summary_mock

    def test_unconfigured_skips_summary(self, override_settings):
        body, summary_mock = self._get(_goal_row(goal_amount=None))
        assert body["is_configured"] is False
        assert body["investable_assets_krw"] is None
        summary_mock.assert_not_awaited()

    def test_includes_progress_from_dashboard_summary(self, override_settings):
        summary = {
            "investable_assets_krw": 120_000_000.0,
            "goal_achievement_pct": 40.0,
            "annual_deposit_current": 9_000_000.0,
            "estimated_annual_dividends": 1_500_000.0,
            "xirr_pct": None,
            "annual_return_pct": 7.2,
            "cumulative_return_pct": 15.0,
        }
        body, _ = self._get(_goal_row(), summary)
        assert body["is_configured"] is True
        assert body["goal_amount"] == 300_000_000
        assert body["monthly_deposit_amount"] == 1_000_000
        assert body["retirement_target_year"] == 2045
        assert body["investable_assets_krw"] == 120_000_000.0
        assert body["goal_achievement_pct"] == 40.0
        assert body["annual_deposit_current"] == 9_000_000.0
        assert body["estimated_annual_dividend"] == 1_500_000.0
        # XIRR이 없으면 연환산 수익률로 폴백(대시보드의 목표 수익률 비교와 같은 순서)
        assert body["actual_return_pct"] == 7.2
        assert body["actual_return_basis"] == "annualized"

    def test_return_basis_names_the_metric_used(self, override_settings):
        """누적 수익률은 연 단위가 아니다 — nestlio가 목표 연수익률과 바로 비교하지 않게 기준을 알린다(plans/212 B3)."""
        body, _ = self._get(_goal_row(), {"xirr_pct": 6.1, "annual_return_pct": 7.2})
        assert (body["actual_return_pct"], body["actual_return_basis"]) == (6.1, "xirr")
        body, _ = self._get(_goal_row(), {"cumulative_return_pct": 15.0})
        assert (body["actual_return_pct"], body["actual_return_basis"]) == (15.0, "cumulative")
        body, _ = self._get(_goal_row(), {})
        assert (body["actual_return_pct"], body["actual_return_basis"]) == (None, None)

    def test_goal_start_date_serialized_as_date(self, override_settings):
        """nestlio는 date("2024-01-01")로 받는다 — 시각·타임존이 붙으면 안 된다(plans/114 B)."""
        from datetime import date

        body, _ = self._get(_goal_row(goal_start_date=date(2024, 1, 1)), {})
        assert body["goal_start_date"] == "2024-01-01"

    def test_summary_failure_keeps_settings(self, override_settings):
        body, _ = self._get(_goal_row(), summary_error=RuntimeError("dividend api down"))
        assert body["is_configured"] is True
        assert body["goal_amount"] == 300_000_000
        assert body["investable_assets_krw"] is None
        assert body["actual_return_pct"] is None


class TestExternalGoalFeasibility:
    def test_returns_required_return_and_deposit_guide(self, override_settings):
        app = setup_app(_make_user(), AsyncMock())
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get(
                "/api/v1/external/goal-feasibility",
                params={
                    "goal_amount": 30_000_000,
                    "current_amount": 10_000_000,
                    "n_months": 36,
                    "monthly_deposit_amount": 500_000,
                },
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["pv"] == 10_000_000
        assert body["n_months"] == 36
        assert body["required_return_pct"] is not None
        assert [g["annual_return_pct"] for g in body["deposit_guide"]] == [4.0, 7.0, 10.0]

    def test_already_achieved_and_expired(self, override_settings):
        app = setup_app(_make_user(), AsyncMock())
        with TestClient(app, raise_server_exceptions=False) as client:
            done = client.get(
                "/api/v1/external/goal-feasibility",
                params={"goal_amount": 1_000, "current_amount": 2_000, "n_months": 12},
            ).json()
            expired = client.get(
                "/api/v1/external/goal-feasibility",
                params={"goal_amount": 1_000, "current_amount": 0, "n_months": 0},
            ).json()

        assert done["note"] == "이미 목표 금액을 달성했습니다"
        assert "이미 지났습니다" in expired["note"]
