"""자산 API 추가 테스트 (get_account, update_account, get_snapshots)."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.utils.kst import today_kst
from tests.api_helpers import make_mock_db, make_user, setup_app


def _make_cache_mock() -> AsyncMock:
    """SCAN+UNLINK 기반 캐시 무효화(invalidate_portfolio_overview_cache 등)를 사용하는
    코드 경로가 빈 결과를 받도록 scan을 기본 구성한 cache mock."""
    cache = AsyncMock()
    cache.scan = AsyncMock(return_value=(0, []))
    cache.unlink = AsyncMock()
    return cache


def _make_account(user_id, account_id=None):
    _id = account_id or uuid.uuid4()
    return SimpleNamespace(
        id=_id,
        user_id=user_id,
        name="테스트 계좌",
        asset_type="STOCK_OTHER",
        data_source="MANUAL",
        is_active=True,
        is_mock_mode=False,
        sort_order=0,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
        manual_amount=None,
        manual_currency="KRW",
        kis_account_no=None,
        kis_app_key=None,
        kis_app_secret=None,
        kiwoom_app_key=None,
        kiwoom_app_secret=None,
        kiwoom_account_no=None,
        toss_account_no=None,
        toss_client_id=None,
        toss_client_secret=None,
        meritz_account_no=None,
        meritz_app_key=None,
        meritz_app_secret=None,
        deposit_krw=None,
        deposit_usd=None,
        goal_portfolio_id=None,
        real_estate_details=None,
        institution=None,
        manual_updated_at=None,
        include_in_total=True,
        notes=None,
    )


def _make_snapshot(user_id, account_id):
    return SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        account_id=account_id,
        snapshot_date=today_kst(),
        amount_krw=10_000_000.0,
        invested_amount=9_000_000.0,
        unrealized_pnl=1_000_000.0,
        positions=[],
        source="MANUAL",
        created_at=datetime.now(UTC),
    )


class TestUpdateAccount:
    def test_update_account_name(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)

        async def mock_refresh(obj):
            pass

        db.refresh = AsyncMock(side_effect=mock_refresh)

        app = setup_app(user, db)
        payload = {"name": "새 계좌 이름"}
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/assets/{account.id}", json=payload)
        assert resp.status_code == 200

    def test_rotating_toss_key_deletes_old_tokens_and_caches(self, override_settings):
        """plans/116 B1: 키를 바꾸면 옛 키로 발급된 토큰(DB·캐시)과 accountSeq 캐시를 지운다."""
        user = make_user()
        account = _make_account(user.id)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock()
        cache = _make_cache_mock()
        app = setup_app(user, db)
        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=cache)),
            patch("app.api.v1.assets.encrypt_if_present", side_effect=lambda v: f"enc:{v}"),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(
                f"/api/v1/assets/{account.id}", json={"toss_client_id": "new-id", "toss_client_secret": "new-secret"}
            )
        assert resp.status_code == 200
        assert account.toss_client_id == "enc:new-id"
        executed = [str(c.args[0]) for c in db.execute.await_args_list]
        assert any("toss_tokens" in sql for sql in executed)
        deleted = {c.args[0] for c in cache.delete.await_args_list}
        assert f"toss_acctseq:{account.id}" in deleted

    def test_update_account_returns_404_for_nonexistent(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/assets/{uuid.uuid4()}", json={"name": "test"})
        assert resp.status_code == 404


class TestManualUpdatedAtOnlyOnBalanceChange:
    """plans/178 A1: 수정 모달은 금액을 안 고쳐도 예수금을 보낸다 — 값이 실제로 바뀔 때만 기준 시각을 찍는다."""

    def _put(self, account, payload, usd_rate: float = 1_300.0):
        user = make_user()
        account.user_id = user.id
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock()
        app = setup_app(user, db)
        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch(
                "app.services.accounts.account_update_service.require_live_usd_krw", AsyncMock(return_value=usd_rate)
            ),
            patch("app.api.v1.assets.get_latest_snapshot_with_positions", AsyncMock(return_value=(None, []))),
            patch(
                "app.services.accounts.account_update_service.write_manual_deposit_snapshot",
                AsyncMock(return_value=(None, 0.0)),
            ),
            patch("app.api.v1.assets.upsert_snapshot", AsyncMock()),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(f"/api/v1/assets/{account.id}", json=payload)
        assert resp.status_code == 200
        return account

    def _bank(self):
        account = _make_account(uuid.uuid4())
        account.asset_type = "BANK_ACCOUNT"
        account.deposit_krw = 500_000.0
        account.deposit_usd = 100.0
        account.manual_amount = 630_000.0
        account.deposit_usd_synced_at = datetime(2026, 12, 1, tzinfo=UTC)
        return account

    def test_rename_with_same_deposits_does_not_stamp(self, override_settings):
        # 은행 모달은 달러를 지금 환율로 환산한 manual_amount도 보내 저장마다 값이 다르다 — 이것도 금액 수정이 아니다
        account = self._put(
            self._bank(),
            {"name": "새 이름", "deposit_krw": 500_000.0, "deposit_usd": 100.0, "manual_amount": 640_000.0},
        )
        assert account.manual_updated_at is None
        assert account.deposit_usd_synced_at == datetime(2026, 12, 1, tzinfo=UTC)

    def test_changed_deposit_krw_stamps(self, override_settings):
        account = self._put(self._bank(), {"deposit_krw": 400_000.0, "deposit_usd": 100.0})
        assert account.manual_updated_at is not None
        assert account.deposit_usd_synced_at == datetime(2026, 12, 1, tzinfo=UTC)

    def test_changed_deposit_usd_stamps_both(self, override_settings):
        account = self._put(self._bank(), {"deposit_krw": 500_000.0, "deposit_usd": 50.0})
        assert account.manual_updated_at is not None
        assert account.deposit_usd_synced_at != datetime(2026, 12, 1, tzinfo=UTC)

    def test_manual_amount_only_request_compares_manual_amount(self, override_settings):
        account = _make_account(uuid.uuid4())
        account.asset_type = "REAL_ESTATE"
        account.manual_amount = 500_000_000.0
        same = self._put(account, {"name": "집", "manual_amount": 500_000_000.0})
        assert same.manual_updated_at is None
        changed = self._put(same, {"manual_amount": 520_000_000.0})
        assert changed.manual_updated_at is not None

    def test_real_estate_details_change_stamps(self, override_settings):
        account = _make_account(uuid.uuid4())
        account.asset_type = "REAL_ESTATE"
        account.manual_amount = 500_000_000.0
        details = {
            "address": "서울",
            "property_type": "APARTMENT",
            "purchase_price_krw": 400_000_000.0,
            "mortgage_balance_krw": 100_000_000.0,
        }
        account.real_estate_details = dict(details)  # 저장값도 exclude_none으로 덤프된 모양
        same = self._put(account, {"real_estate_details": details})
        assert same.manual_updated_at is None
        changed = self._put(same, {"real_estate_details": {**details, "mortgage_balance_krw": 50_000_000.0}})
        assert changed.manual_updated_at is not None


class TestMockModeFlag:
    """is_mock_mode 컬럼 기본값이 True라 모의투자가 없는 계좌도 True로 저장돼 있다(plans/167 B)."""

    @pytest.mark.parametrize(
        ("asset_type", "expected"),
        [
            ("STOCK_OTHER", False),
            ("STOCK_TOSS", False),
            ("STOCK_MERITZ", False),
            ("STOCK_KIS", True),
            ("STOCK_KIWOOM", True),
        ],
    )
    def test_response_hides_default_flag(self, asset_type, expected):
        from app.api.v1.assets import _account_response

        account = _make_account(uuid.uuid4())
        account.asset_type = asset_type
        account.is_mock_mode = True
        assert _account_response(account).is_mock_mode is expected

    def test_create_meritz_never_saves_mock(self, override_settings):
        db = make_mock_db()
        app = setup_app(make_user(), db)
        body = {"name": "메리츠", "asset_type": "STOCK_MERITZ", "data_source": "MERITZ_API", "is_mock_mode": True}
        body |= {"meritz_account_no": "1", "meritz_app_key": "k", "meritz_app_secret": "s"}
        with TestClient(app, raise_server_exceptions=False) as client:
            client.post("/api/v1/assets", json=body)
        assert db.add.call_args.args[0].is_mock_mode is False


class TestUpdateAccountCashTransaction:
    """현금성 계좌(BANK_ACCOUNT/DEPOSIT/CASH_OTHER) 잔액 수정 시 입출금 거래 자동 생성 검증.

    수정 없이 잔액만 바꾸면 Modified Dietz 수익률 계산(net_flows_after)에서 이 변화가
    빠져 홈탭 누적 수익률이 왜곡되는 버그의 회귀 테스트."""

    def _make_cash_account(self, user_id, asset_type="BANK_ACCOUNT", deposit_krw=1_000_000.0):
        acc = _make_account(user_id)
        acc.asset_type = asset_type
        acc.deposit_krw = deposit_krw
        acc.deposit_usd = None
        acc.manual_amount = deposit_krw
        return acc

    def test_balance_increase_creates_deposit_transaction(self, override_settings):
        user = make_user()
        account = self._make_cash_account(user.id, deposit_krw=1_000_000.0)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        latest_snap = SimpleNamespace(amount_krw=1_000_000.0, invested_amount=None, unrealized_pnl=None)

        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch("app.services.accounts.account_update_service.require_live_usd_krw", AsyncMock(return_value=1_300.0)),
            patch(
                "app.api.v1.assets.get_latest_snapshot_with_positions",
                AsyncMock(return_value=(latest_snap, [])),
            ),
            patch(
                "app.services.accounts.snapshot_service.upsert_snapshot",
                AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(f"/api/v1/assets/{account.id}", json={"deposit_krw": 5_000_000.0})

        assert resp.status_code == 200
        assert db.add.call_count == 1
        tx = db.add.call_args_list[0].args[0]
        assert tx.transaction_type == "DEPOSIT"
        assert tx.amount == 4_000_000.0
        assert tx.account_id == account.id

    def test_balance_decrease_creates_withdrawal_transaction(self, override_settings):
        user = make_user()
        account = self._make_cash_account(user.id, deposit_krw=5_000_000.0)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        latest_snap = SimpleNamespace(amount_krw=5_000_000.0, invested_amount=None, unrealized_pnl=None)

        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch("app.services.accounts.account_update_service.require_live_usd_krw", AsyncMock(return_value=1_300.0)),
            patch(
                "app.api.v1.assets.get_latest_snapshot_with_positions",
                AsyncMock(return_value=(latest_snap, [])),
            ),
            patch(
                "app.services.accounts.snapshot_service.upsert_snapshot",
                AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(f"/api/v1/assets/{account.id}", json={"deposit_krw": 1_000_000.0})

        assert resp.status_code == 200
        assert db.add.call_count == 1
        tx = db.add.call_args_list[0].args[0]
        assert tx.transaction_type == "WITHDRAWAL"
        assert tx.amount == 4_000_000.0

    def test_no_change_creates_no_transaction(self, override_settings):
        user = make_user()
        account = self._make_cash_account(user.id, deposit_krw=1_000_000.0)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        latest_snap = SimpleNamespace(amount_krw=1_000_000.0, invested_amount=None, unrealized_pnl=None)

        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch("app.services.accounts.account_update_service.require_live_usd_krw", AsyncMock(return_value=1_300.0)),
            patch(
                "app.api.v1.assets.get_latest_snapshot_with_positions",
                AsyncMock(return_value=(latest_snap, [])),
            ),
            patch(
                "app.services.accounts.snapshot_service.upsert_snapshot",
                AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(f"/api/v1/assets/{account.id}", json={"deposit_krw": 1_000_000.0})

        assert resp.status_code == 200
        assert db.add.call_count == 0

    def _put_cash(self, account, payload, *, snap_amount: float, rate: float = 1_420.0):
        """직전 스냅샷 금액·현재 환율을 정해 PUT하고 (db, upsert mock)을 돌려준다."""
        user = make_user()
        account.user_id = user.id
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        latest_snap = SimpleNamespace(amount_krw=snap_amount, invested_amount=None, unrealized_pnl=None)
        upsert = AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))
        self.rate_mock = AsyncMock(return_value=rate)
        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch("app.services.accounts.account_update_service.require_live_usd_krw", self.rate_mock),
            patch("app.api.v1.assets.get_latest_snapshot_with_positions", AsyncMock(return_value=(latest_snap, []))),
            patch("app.services.accounts.snapshot_service.upsert_snapshot", upsert),
            patch("app.api.v1.assets.upsert_snapshot", upsert),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(f"/api/v1/assets/{account.id}", json=payload)
        assert resp.status_code == 200
        return db, upsert

    def _usd_bank(self):
        account = self._make_cash_account(uuid.uuid4(), deposit_krw=1_000_000.0)
        account.deposit_usd = 1_000.0
        return account

    def test_fx_drift_is_not_recorded_as_flow(self, override_settings):
        """plans/179 A: 직전 스냅샷은 어제 환율(1,400) — 원화만 10만 원 줄이면 출금은 정확히 10만 원이다."""
        db, _ = self._put_cash(
            self._usd_bank(), {"deposit_krw": 900_000.0, "deposit_usd": 1_000.0}, snap_amount=2_400_000.0
        )
        assert db.add.call_count == 1
        tx = db.add.call_args_list[0].args[0]
        assert tx.transaction_type == "WITHDRAWAL"
        assert tx.amount == 100_000.0

    def test_usd_change_is_valued_at_current_rate(self, override_settings):
        db, _ = self._put_cash(
            self._usd_bank(), {"deposit_krw": 1_000_000.0, "deposit_usd": 1_500.0}, snap_amount=2_400_000.0
        )
        tx = db.add.call_args_list[0].args[0]
        assert tx.transaction_type == "DEPOSIT"
        assert tx.amount == 500 * 1_420.0

    def test_resent_same_deposits_writes_nothing(self, override_settings):
        """옛 앱은 이름만 바꿔도 같은 예수금과 환율 환산 합계를 보낸다 — 스냅샷도 입출금도 없다."""
        db, upsert = self._put_cash(
            self._usd_bank(),
            {"name": "새 이름", "deposit_krw": 1_000_000.0, "deposit_usd": 1_000.0, "manual_amount": 2_420_000.0},
            snap_amount=2_400_000.0,
        )
        assert db.add.call_count == 0
        upsert.assert_not_called()

    def test_legacy_manual_amount_account_first_deposit_entry(self, override_settings):
        """예수금 칸 없이 manual_amount만 있던 옛 계좌 — 처음 예수금을 적어도 잔액 전체가 입금이 되지 않는다."""
        account = self._make_cash_account(uuid.uuid4(), deposit_krw=1_000_000.0)
        account.deposit_krw = None
        account.manual_amount = 1_000_000.0
        db, _ = self._put_cash(account, {"deposit_krw": 1_200_000.0, "deposit_usd": 0.0}, snap_amount=1_000_000.0)
        tx = db.add.call_args_list[0].args[0]
        assert tx.transaction_type == "DEPOSIT"
        assert tx.amount == 200_000.0

    def test_rate_failure_saves_nothing_and_retry_records_flow(self, override_settings):
        """plans/180 A: 실환율 실패는 계좌를 바꾸기 전 503 — 같은 값으로 다시 저장하면 입출금이 기록된다."""
        from app.exceptions import ServiceUnavailableError

        account = self._usd_bank()
        user = make_user()
        account.user_id = user.id
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)
        payload = {"deposit_krw": 900_000.0, "deposit_usd": 1_000.0}
        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch(
                "app.services.accounts.account_update_service.require_live_usd_krw",
                AsyncMock(side_effect=ServiceUnavailableError("환율을 확인할 수 없어요")),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(f"/api/v1/assets/{account.id}", json=payload)
        assert resp.status_code == 503
        db.commit.assert_not_called()
        assert account.deposit_krw == 1_000_000.0
        assert account.manual_updated_at is None

        db2, _ = self._put_cash(account, payload, snap_amount=2_400_000.0)
        tx = db2.add.call_args_list[0].args[0]
        assert tx.transaction_type == "WITHDRAWAL"
        assert tx.amount == 100_000.0

    def test_krw_only_account_does_not_fetch_rate(self, override_settings):
        account = self._make_cash_account(uuid.uuid4(), deposit_krw=1_000_000.0)
        db, _ = self._put_cash(account, {"deposit_krw": 900_000.0}, snap_amount=1_000_000.0)
        assert db.add.call_args_list[0].args[0].amount == 100_000.0
        self.rate_mock.assert_not_called()

    def test_usd_to_zero_fetches_rate(self, override_settings):
        """달러를 0으로 바꾸는 수정도 수정 전 달러를 환산해야 하므로 실환율을 받는다."""
        db, _ = self._put_cash(
            self._usd_bank(), {"deposit_krw": 1_000_000.0, "deposit_usd": 0.0}, snap_amount=2_400_000.0
        )
        self.rate_mock.assert_awaited_once()
        tx = db.add.call_args_list[0].args[0]
        assert tx.transaction_type == "WITHDRAWAL"
        assert tx.amount == 1_420_000.0

    def test_first_snapshot_creates_no_transaction(self, override_settings):
        """계좌의 최초 스냅샷(latest_snap is None)은 base 값이므로 거래로 잡지 않는다."""
        user = make_user()
        account = self._make_cash_account(user.id, deposit_krw=3_000_000.0)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)

        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch("app.services.accounts.account_update_service.require_live_usd_krw", AsyncMock(return_value=1_300.0)),
            patch(
                "app.api.v1.assets.get_latest_snapshot_with_positions",
                AsyncMock(return_value=(None, [])),
            ),
            patch(
                "app.services.accounts.snapshot_service.upsert_snapshot",
                AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(f"/api/v1/assets/{account.id}", json={"deposit_krw": 3_000_000.0})

        assert resp.status_code == 200
        assert db.add.call_count == 0

    def test_non_cash_account_creates_no_transaction(self, override_settings):
        """STOCK_OTHER 등 비현금성 계좌는 잔액 변화가 시세 변동일 수 있으므로 거래를 만들지 않는다."""
        user = make_user()
        account = _make_account(user.id)
        account.asset_type = "STOCK_OTHER"
        account.deposit_krw = 1_000_000.0
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        latest_snap = SimpleNamespace(amount_krw=1_000_000.0, invested_amount=None, unrealized_pnl=None)

        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch("app.services.accounts.account_update_service.require_live_usd_krw", AsyncMock(return_value=1_300.0)),
            patch(
                "app.api.v1.assets.get_latest_snapshot_with_positions",
                AsyncMock(return_value=(latest_snap, [])),
            ),
            patch(
                "app.services.accounts.snapshot_service.upsert_snapshot",
                AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
            ),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(f"/api/v1/assets/{account.id}", json={"deposit_krw": 8_000_000.0})

        assert resp.status_code == 200
        assert db.add.call_count == 0


class TestUpdateAccountManualStockSnapshotConsistency:
    """STOCK_OTHER/MANUAL 계좌 편집 시 manual_amount·deposit_krw가 동시에 전송되어
    (프론트 StockAccountModal.handleEditSubmit의 실제 동작) 오늘자 스냅샷에서
    보유 종목 평가액이 누락되던 상호작용 버그의 회귀 테스트."""

    def test_position_value_preserved_when_manual_amount_and_deposit_sent_together(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        # 예수금을 실제로 고친 저장 — 같은 값 재전송은 스냅샷을 다시 쓰지 않는다(plans/179 A)
        account.deposit_krw = 900_000.0
        account.deposit_usd = 0.0
        account.manual_amount = 900_000.0
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)

        position = SimpleNamespace(
            ticker="005930",
            name="삼성전자",
            market="KOSPI",
            qty=10,
            avg_price=10_000.0,
            avg_price_usd=None,
            current_price=15_000.0,
            value_krw=150_000.0,
            currency="KRW",
            usd_rate=None,
        )
        yesterday_snap = SimpleNamespace(amount_krw=1_150_000.0, invested_amount=100_000.0, unrealized_pnl=50_000.0)

        upsert_calls: list[dict] = []

        async def fake_upsert_snapshot(_db, **kwargs):
            upsert_calls.append(kwargs)
            return SimpleNamespace(id=uuid.uuid4())

        async def fake_get_latest(_db, _account_id):
            # 수정 전 코드는 이 함수를 블록 1의 upsert 이후 다시 호출해 방금 쓴(포지션 미반영)
            # 스냅샷을 "최신"으로 잘못 인식한다. 고친 코드는 이 함수를 블록 1 실행 전, 딱 한 번만
            # 호출하므로 upsert_calls가 항상 비어 있는 시점에 호출돼야 한다.
            if upsert_calls:
                stale_amount = upsert_calls[-1]["amount_krw"]
                stale_snap = SimpleNamespace(amount_krw=stale_amount, invested_amount=None, unrealized_pnl=None)
                return stale_snap, []
            return yesterday_snap, [position]

        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch("app.services.accounts.account_update_service.require_live_usd_krw", AsyncMock(return_value=1_300.0)),
            patch("app.api.v1.assets.get_latest_snapshot_with_positions", AsyncMock(side_effect=fake_get_latest)),
            patch(
                "app.services.accounts.snapshot_service.upsert_snapshot",
                AsyncMock(side_effect=fake_upsert_snapshot),
            ),
            patch("app.services.accounts.snapshot_service.sync_snapshot_positions", AsyncMock()) as mock_sync_pos,
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(
                f"/api/v1/assets/{account.id}",
                json={"manual_amount": 1_000_000.0, "deposit_krw": 1_000_000.0, "deposit_usd": 0.0},
            )

        assert resp.status_code == 200
        # 오늘자 스냅샷은 정확히 한 번만 upsert돼야 한다 (포지션 미반영 중간 쓰기 금지).
        assert len(upsert_calls) == 1
        # 최종 평가금액에 포지션 평가액(150,000)이 반드시 포함돼야 한다.
        assert upsert_calls[0]["amount_krw"] == 150_000.0 + 1_000_000.0 + 0.0
        mock_sync_pos.assert_called_once()
        assert mock_sync_pos.call_args.kwargs["positions"] == [position]
        # 예수금을 고친 수정이라 기준 시각을 찍는다(plans/177 A1·178 A1)
        assert account.manual_updated_at is not None

    @pytest.mark.parametrize(("new_usd", "stamped"), [(250.0, True), (0.0, False)])
    def test_edited_deposit_usd_stamps_synced_at(self, override_settings, new_usd, stamped):
        """plans/132 B4 — 사용자가 고친 달러는 그 시각에 확정된 값. 그대로면 기준 시각을 바꾸지 않는다."""
        user = make_user()
        account = _make_account(user.id)
        account.deposit_krw = 1_000_000.0
        account.deposit_usd = 0.0
        account.deposit_usd_synced_at = None
        account.manual_amount = 1_000_000.0
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch("app.services.accounts.account_update_service.require_live_usd_krw", AsyncMock(return_value=1_300.0)),
            patch("app.api.v1.assets.get_latest_snapshot_with_positions", AsyncMock(return_value=(None, []))),
            patch("app.services.accounts.snapshot_service.upsert_snapshot", AsyncMock()),
            patch("app.services.accounts.snapshot_service.sync_snapshot_positions", AsyncMock()),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(f"/api/v1/assets/{account.id}", json={"deposit_usd": new_usd})
        assert resp.status_code == 200
        assert (account.deposit_usd_synced_at is not None) is stamped

    def test_real_estate_snapshot_still_written_without_deposit_fields(self, override_settings):
        """REAL_ESTATE 편집(deposit_krw/usd 미전송)은 블록 1(모기지 차감 경로)이 그대로 실행돼야 한다."""
        user = make_user()
        account = _make_account(user.id)
        account.asset_type = "REAL_ESTATE"
        account.data_source = "MANUAL"
        account.manual_amount = 500_000_000.0
        account.real_estate_details = {"mortgage_balance_krw": 100_000_000.0}
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)

        upsert_calls: list[dict] = []

        async def fake_upsert_snapshot(_db, **kwargs):
            upsert_calls.append(kwargs)
            return SimpleNamespace(id=uuid.uuid4())

        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch(
                "app.api.v1.assets.get_latest_snapshot_with_positions",
                AsyncMock(return_value=(None, [])),
            ),
            patch("app.api.v1.assets.upsert_snapshot", AsyncMock(side_effect=fake_upsert_snapshot)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.put(
                f"/api/v1/assets/{account.id}",
                json={
                    "real_estate_details": {
                        "address": "서울시 강남구",
                        "property_type": "APARTMENT",
                        "mortgage_balance_krw": 100_000_000.0,
                    }
                },
            )

        assert resp.status_code == 200
        assert len(upsert_calls) == 1
        assert upsert_calls[0]["amount_krw"] == 400_000_000.0


class TestDeleteAccount:
    def test_delete_account_success(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.scalars = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[])))
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/assets/{account.id}")
        assert resp.status_code == 204
        # plans/126 A4 — 소프트 삭제라 FK SET NULL 대신 추가 환전 보관 계좌 지정을 직접 푼다
        sqls = [str(c.args[0]) for c in db.execute.await_args_list if c.args]
        assert any("UPDATE fx_extra_needs SET reserved_account_id" in sql for sql in sqls)

    def test_delete_broker_account_removes_credentials_and_stops_automation(self, override_settings):
        """plans/109 C5 — 복구 경로가 없으니 자격증명을 남기지 않고, 이 계좌로 주문하던 알림·대기 매수도 멈춘다."""
        user = make_user()
        account = _make_account(user.id)
        account.data_source = "KIS_API"
        alert = SimpleNamespace(id=uuid.uuid4(), is_active=True)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.scalars = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[alert])))
        app = setup_app(user, db)
        delete_credentials = AsyncMock()
        cancel = AsyncMock()

        with (
            patch("app.api.v1.assets.delete_credentials", new=delete_credentials),
            patch("app.services.rebalancing.plan_execution.cancel_pending_buy_legs", new=cancel),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.delete(f"/api/v1/assets/{account.id}")

        assert resp.status_code == 204
        assert account.is_active is False
        assert alert.is_active is False
        cancel.assert_awaited_once_with(db, alert_id=alert.id)
        delete_credentials.assert_awaited_once()


class TestBatchSetTargetPortfolio:
    def test_batch_set_empty_ids_returns_empty(self, override_settings):
        user = make_user()
        db = make_mock_db()
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                "/api/v1/assets/batch-target-portfolio",
                json={"portfolio_id": str(uuid.uuid4()), "account_ids": []},
            )
        assert resp.status_code == 200
        assert resp.json() == []

    def test_batch_set_forbidden_accounts(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        db = make_mock_db()
        result = MagicMock()
        result.scalars.return_value.all.return_value = [account]  # Only 1 of 2 requested
        db.execute = AsyncMock(return_value=result)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                "/api/v1/assets/batch-target-portfolio",
                json={"portfolio_id": None, "account_ids": [str(uuid.uuid4()), str(uuid.uuid4())]},
            )
        assert resp.status_code == 403

    def test_batch_set_success(self, override_settings):
        user = make_user()
        account1 = _make_account(user.id)
        account2 = _make_account(user.id)
        db = make_mock_db()
        result = MagicMock()
        result.scalars.return_value.all.return_value = [account1, account2]
        db.execute = AsyncMock(return_value=result)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        portfolio_id = uuid.uuid4()
        db.scalar = AsyncMock(return_value=MagicMock(id=portfolio_id, user_id=user.id))  # 소유 포트폴리오
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                "/api/v1/assets/batch-target-portfolio",
                json={"portfolio_id": str(portfolio_id), "account_ids": [str(account1.id), str(account2.id)]},
            )
        assert resp.status_code == 200
        assert account1.target_portfolio_id == portfolio_id
        assert account2.target_portfolio_id == portfolio_id

    def test_batch_set_duplicate_ids_are_deduplicated(self, override_settings):
        """plans/119 B5: 같은 계좌 ID가 두 번 와도 403이 아니라 한 번 지정한다. 조회는 활성 계좌만 본다."""
        user = make_user()
        account = _make_account(user.id)
        db = make_mock_db()
        result = MagicMock()
        result.scalars.return_value.all.return_value = [account]
        db.execute = AsyncMock(return_value=result)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                "/api/v1/assets/batch-target-portfolio",
                json={"portfolio_id": None, "account_ids": [str(account.id), str(account.id)]},
            )
        assert resp.status_code == 200
        assert len(resp.json()) == 1
        sql = str(db.execute.await_args.args[0].compile(compile_kwargs={"literal_binds": False}))
        assert "asset_accounts.is_active" in sql

    def test_batch_set_rejects_portfolio_not_owned(self, override_settings):
        """다른 사용자의 포트폴리오 id는 지정할 수 없다 — 계좌 소유만 보고 포트폴리오 소유는 안 보던 허점."""
        user = make_user()
        account = _make_account(user.id)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)  # 본인 소유 포트폴리오 아님
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                "/api/v1/assets/batch-target-portfolio",
                json={"portfolio_id": str(uuid.uuid4()), "account_ids": [str(account.id)]},
            )
        assert resp.status_code == 404
        db.commit.assert_not_awaited()


class TestDeleteCredentials:
    def test_delete_kis_credentials_not_found(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/assets/{uuid.uuid4()}/kis-credentials")
        assert resp.status_code == 404

    def test_delete_kis_credentials_success(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        account.kis_app_key = "encrypted_key"
        account.kis_app_secret = "encrypted_secret"
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/assets/{account.id}/kis-credentials")
        assert resp.status_code == 204
        assert account.kis_app_key is None
        assert account.kis_app_secret is None

    def test_delete_kiwoom_credentials_success(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        account.kiwoom_app_key = "encrypted_key"
        account.kiwoom_app_secret = "encrypted_secret"
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/assets/{account.id}/kiwoom-credentials")
        assert resp.status_code == 204
        assert account.kiwoom_app_key is None

    def test_delete_toss_credentials_success(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        account.toss_client_id = "encrypted_id"
        account.toss_client_secret = "encrypted_secret"
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/assets/{account.id}/toss-credentials")
        assert resp.status_code == 204
        assert account.toss_client_id is None
        assert account.toss_client_secret is None
        # 토스 토큰 테이블 삭제가 실행됐는지
        executed_sql = str(db.execute.await_args.args[0])
        assert "toss_tokens" in executed_sql


class TestVerifyKiwoomCredentials:
    _URL = "/api/v1/assets/verify-kiwoom-credentials"
    _BODY = {"kiwoom_app_key": "k", "kiwoom_app_secret": "s", "is_mock": True}
    _SERVICE = "app.api.v1.assets._verify_kiwoom_credentials_service"

    def _post(self, side_effect=None):
        user = make_user()
        app = setup_app(user, make_mock_db())
        with (
            patch(self._SERVICE, new=AsyncMock(side_effect=side_effect)) as svc,
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(self._URL, json=self._BODY)
        return resp, svc

    def test_valid(self, override_settings):
        resp, svc = self._post()
        assert resp.status_code == 200
        assert resp.json()["valid"] is True
        svc.assert_awaited_once_with("k", "s", True)

    def test_invalid_key_return_code(self, override_settings):
        # 키움은 잘못된 키에 HTTP 200 + return_code != 0 → _request_token이 KiwoomTokenIssueError
        from app.kiwoom.client import KiwoomTokenIssueError

        resp, _ = self._post(KiwoomTokenIssueError("키움 토큰 발급 실패: 앱키 오류"))
        assert resp.status_code == 400
        assert "키움 자격증명이 잘못되었습니다" in resp.json()["detail"]

    def test_http_401(self, override_settings):
        req = httpx.Request("POST", "https://kiwoom.example/oauth2/token")
        err = httpx.HTTPStatusError("401", request=req, response=httpx.Response(401, request=req))
        resp, _ = self._post(err)
        assert resp.status_code == 400

    def test_http_500(self, override_settings):
        req = httpx.Request("POST", "https://kiwoom.example/oauth2/token")
        err = httpx.HTTPStatusError("500", request=req, response=httpx.Response(500, request=req))
        resp, _ = self._post(err)
        assert resp.status_code == 502

    def test_timeout(self, override_settings):
        resp, _ = self._post(httpx.ConnectTimeout("timeout"))
        assert resp.status_code == 504


class TestVerifyMeritzCredentials:
    _URL = "/api/v1/assets/verify-meritz-credentials"
    _BODY = {"meritz_app_key": "k", "meritz_app_secret": "s"}
    _SERVICE = "app.api.v1.assets._verify_meritz_credentials_service"

    def _post(self, side_effect=None):
        user = make_user()
        app = setup_app(user, make_mock_db())
        with (
            patch(self._SERVICE, new=AsyncMock(side_effect=side_effect)) as svc,
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(self._URL, json=self._BODY)
        return resp, svc

    def test_valid(self, override_settings):
        resp, svc = self._post()
        assert resp.status_code == 200
        svc.assert_awaited_once_with("k", "s")

    def test_invalid_key_body_code_is_400_not_502(self, override_settings):
        # 메리츠는 잘못된 키도 HTTP 500 — 본문 코드(MeritzApiError)로 400을 돌려줘야 "서버 오류"로 오인하지 않는다
        from app.meritz.client import MeritzApiError

        resp, _ = self._post(MeritzApiError("EGW00103", "유효하지 않은 client_id", status_code=500))
        assert resp.status_code == 400
        assert "메리츠 자격증명이 잘못되었습니다" in resp.json()["detail"]

    def test_timeout(self, override_settings):
        resp, _ = self._post(httpx.ConnectTimeout("timeout"))
        assert resp.status_code == 504


class TestDeleteMeritzCredentials:
    def test_delete_meritz_credentials_success(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        account.meritz_app_key = "encrypted_key"
        account.meritz_app_secret = "encrypted_secret"
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/v1/assets/{account.id}/meritz-credentials")
        assert resp.status_code == 204
        assert account.meritz_app_key is None
        assert account.meritz_app_secret is None
        assert "meritz_tokens" in str(db.execute.await_args.args[0])


class TestUpdateIsaPnlOverride:
    def test_not_found(self, override_settings):
        user = make_user()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                f"/api/v1/assets/{uuid.uuid4()}/isa-pnl-override",
                json={"cumulative_pnl_krw": 1_000_000},
            )
        assert resp.status_code == 404

    def test_rejects_non_isa_account(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        account.tax_type = "GENERAL"
        account.isa_manual_cumulative_pnl_krw = None
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                f"/api/v1/assets/{account.id}/isa-pnl-override",
                json={"cumulative_pnl_krw": 1_000_000},
            )
        assert resp.status_code == 400

    def test_sets_override_on_isa_account(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        account.tax_type = "ISA"
        account.isa_manual_cumulative_pnl_krw = None
        db = make_mock_db()
        db.scalar = AsyncMock(side_effect=[account, None])  # 계좌 조회 → 소급 배당 합계
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                f"/api/v1/assets/{account.id}/isa-pnl-override",
                json={"cumulative_pnl_krw": 2_500_000},
            )
        assert resp.status_code == 200
        assert account.isa_manual_cumulative_pnl_krw == 2_500_000

    def test_override_invalidates_home_tax_action_cache(self, override_settings):
        """홈 "지금 할 일"의 ISA 이전 항목은 세금 소스 15분 캐시를 탄다 — 손익을 고치면 지워야 옛 값이 안 남는다."""
        user = make_user()
        account = _make_account(user.id)
        account.tax_type = "ISA"
        account.isa_manual_cumulative_pnl_krw = None
        db = make_mock_db()
        db.scalar = AsyncMock(side_effect=[account, None])  # 계좌 조회 → 소급 배당 합계
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        with (
            patch("app.api.v1.assets.invalidate_tax_action_items_cache", new_callable=AsyncMock) as invalidate,
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.patch(
                f"/api/v1/assets/{account.id}/isa-pnl-override",
                json={"cumulative_pnl_krw": 2_500_000},
            )
        assert resp.status_code == 200
        invalidate.assert_awaited_once()
        assert invalidate.await_args.args[1] == user.id

    def test_sets_override_captures_baseline_auto_pnl(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        account.tax_type = "ISA"
        account.isa_manual_cumulative_pnl_krw = None
        account.isa_baseline_auto_pnl_krw = None
        account.isa_baseline_captured_at = None
        db = make_mock_db()
        db.scalar = AsyncMock(side_effect=[account, None])  # 계좌 조회 → 소급 배당 합계
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                f"/api/v1/assets/{account.id}/isa-pnl-override",
                json={"cumulative_pnl_krw": 2_500_000},
            )
        assert resp.status_code == 200
        # 빈 DB 결과(mock)이므로 auto_pnl은 0.0으로 캡처되지만, 필드 자체는 채워져야 함
        assert account.isa_baseline_auto_pnl_krw == 0.0
        assert account.isa_baseline_captured_at == today_kst()

    def test_clears_override_with_null(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        account.tax_type = "ISA"
        account.isa_manual_cumulative_pnl_krw = 2_500_000.0
        account.isa_baseline_auto_pnl_krw = 100_000.0
        account.isa_baseline_captured_at = today_kst()
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        db.refresh = AsyncMock(side_effect=lambda obj: None)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.patch(
                f"/api/v1/assets/{account.id}/isa-pnl-override",
                json={"cumulative_pnl_krw": None},
            )
        assert resp.status_code == 200
        assert account.isa_manual_cumulative_pnl_krw is None
        assert account.isa_baseline_auto_pnl_krw is None
        assert account.isa_baseline_captured_at is None
        assert account.kiwoom_app_secret is None


class TestSyncAccountEndpoint:
    """POST /assets/{id}/sync — 브로커 동기화(느린 외부 HTTP) 전 요청 DB 세션을 반환해야 한다
    (QueuePool 고갈 수정 회귀 테스트)."""

    def test_commits_request_session_before_broker_sync(self, override_settings):
        user = make_user()
        account = _make_account(user.id)
        db = make_mock_db()
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)

        @asynccontextmanager
        async def fake_lock(cache, key, ttl=120):
            yield True

        sync_result = {"detail": "동기화 완료", "snapshot_date": "2026-09-12", "amount_krw": 1_000_000.0}

        with (
            patch("app.api.v1.assets.get_cache_store", AsyncMock(return_value=_make_cache_mock())),
            patch("app.api.v1.assets.inproc_lock", fake_lock),
            patch("app.api.v1.assets._sync_account_now", AsyncMock(return_value=sync_result)) as mock_sync_now,
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(f"/api/v1/assets/{account.id}/sync")

        assert resp.status_code == 200
        assert resp.json() == sync_result
        db.commit.assert_called_once()
        mock_sync_now.assert_awaited_once()
        assert mock_sync_now.await_args.args[0] is account
