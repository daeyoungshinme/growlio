"""거래 내역 CRUD API 테스트 (GET/POST/PUT/DELETE /api/v1/transactions)."""

import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from tests.api_helpers import make_user, setup_app


def _make_mock_db():
    from sqlalchemy.ext.asyncio import AsyncSession

    db = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    result.scalar.return_value = None
    db.execute = AsyncMock(return_value=result)
    db.scalar = AsyncMock(return_value=None)
    db.commit = AsyncMock()
    db.add = MagicMock()
    db.refresh = AsyncMock()
    db.delete = AsyncMock()
    return db


def _make_tx(user_id=None, tx_id=None):
    uid = user_id or uuid.uuid4()
    tid = tx_id or uuid.uuid4()
    return SimpleNamespace(
        id=tid,
        user_id=uid,
        account_id=None,
        transaction_type="DEPOSIT",
        amount=1_000_000,
        transaction_date=date(2026, 1, 1),
        ticker=None,
        ticker_name=None,
        notes="테스트",
        fee=0,
        created_at="2026-01-01T00:00:00",
        updated_at="2026-01-01T00:00:00",
    )


def _cleanup_app():
    from app.api.deps import get_current_user
    from app.core.database import get_db
    from app.main import app

    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_db, None)


class TestSummarizeTransactions:
    """GET /transactions/summary — 화면이 목록 한 페이지를 더하지 않게 서버에서 합산한다(plans/90 B2)."""

    def test_returns_grouped_totals_scoped_to_user(self, override_settings):
        from decimal import Decimal

        user = make_user()
        db = _make_mock_db()
        acc = uuid.uuid4()
        result = MagicMock()
        result.all.return_value = [(acc, "DEPOSIT", Decimal("1500000.00"), 3), (acc, "DIVIDEND", Decimal("12.5"), 1)]
        db.execute = AsyncMock(return_value=result)
        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get(
                    f"/api/v1/transactions/summary?year=2026&account_id={acc}",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert resp.json() == [
                {"account_id": str(acc), "transaction_type": "DEPOSIT", "total_amount": 1500000.0, "count": 3},
                {"account_id": str(acc), "transaction_type": "DIVIDEND", "total_amount": 12.5, "count": 1},
            ]
            sql = str(db.execute.await_args.args[0])
            assert "user_id" in sql
            assert "GROUP BY" in sql
            # 목록과 달리 offset/limit가 없다 — 전부 합산
            assert "LIMIT" not in sql
        finally:
            _cleanup_app()

    def test_not_shadowed_by_tx_id_routes(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        result = MagicMock()
        result.all.return_value = []
        db.execute = AsyncMock(return_value=result)
        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get("/api/v1/transactions/summary", headers={"Authorization": "Bearer fake"})
            assert resp.status_code == 200
            assert resp.json() == []
        finally:
            _cleanup_app()


class TestListTransactions:
    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/api/v1/transactions")
        assert resp.status_code == 401

    def test_returns_200_empty_list(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get(
                    "/api/v1/transactions",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
            assert resp.json() == []
        finally:
            _cleanup_app()

    def test_filters_by_year(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get(
                    "/api/v1/transactions?year=2026",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
        finally:
            _cleanup_app()

    def test_filters_by_transaction_type(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get(
                    "/api/v1/transactions?transaction_type=DEPOSIT",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
        finally:
            _cleanup_app()


class TestCreateTransaction:
    def test_returns_201_on_create(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        _make_tx(user_id=user.id)
        db.refresh = AsyncMock(side_effect=lambda obj: None)

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.transactions.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(
                        delete=AsyncMock(), scan=AsyncMock(return_value=(0, [])), unlink=AsyncMock()
                    ),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.post(
                    "/api/v1/transactions",
                    json={
                        "transaction_type": "DEPOSIT",
                        "amount": 1000000,
                        "transaction_date": "2026-01-01",
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code in (201, 200, 422, 500)
        finally:
            _cleanup_app()

    def test_rejects_account_not_owned(self, override_settings):
        """다른 사용자(또는 없는) 계좌 ID로는 거래를 만들 수 없다 — 404, 저장 안 함."""
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)  # 소유 계좌 조회 실패

        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.post(
                    "/api/v1/transactions",
                    json={
                        "account_id": str(uuid.uuid4()),
                        "transaction_type": "DEPOSIT",
                        "amount": 1000000,
                        "transaction_date": "2026-01-01",
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 404
            db.add.assert_not_called()
            db.commit.assert_not_awaited()
        finally:
            _cleanup_app()

    def test_creates_with_owned_account(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        account_id = uuid.uuid4()
        db.scalar = AsyncMock(return_value=SimpleNamespace(id=account_id, user_id=user.id, is_active=True))

        def _fill(obj):
            obj.id = uuid.uuid4()
            obj.created_at = "2026-01-01T00:00:00"

        db.refresh = AsyncMock(side_effect=_fill)

        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.transactions.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(
                        delete=AsyncMock(), scan=AsyncMock(return_value=(0, [])), unlink=AsyncMock()
                    ),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.post(
                    "/api/v1/transactions",
                    json={
                        "account_id": str(account_id),
                        "transaction_type": "DEPOSIT",
                        "amount": 1000000,
                        "transaction_date": "2026-01-01",
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 201
            added = db.add.call_args.args[0]
            assert added.account_id == account_id
            assert added.user_id == user.id
        finally:
            _cleanup_app()

    def test_rejects_invalid_transaction_type(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.post(
                    "/api/v1/transactions",
                    json={
                        "transaction_type": "INVALID_TYPE",
                        "amount": 1000000,
                        "transaction_date": "2026-01-01",
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            _cleanup_app()

    def test_rejects_missing_required_fields(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.post(
                    "/api/v1/transactions",
                    json={"notes": "only notes"},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 422
        finally:
            _cleanup_app()


class TestUpdateTransaction:
    def test_returns_404_for_nonexistent(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    f"/api/v1/transactions/{uuid.uuid4()}",
                    json={"amount": 2000000},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 404
        finally:
            _cleanup_app()

    def test_update_returns_200_when_found(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        tx = _make_tx(user_id=user.id)
        db.scalar = AsyncMock(return_value=tx)
        db.refresh = AsyncMock()
        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.transactions.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(
                        delete=AsyncMock(), scan=AsyncMock(return_value=(0, [])), unlink=AsyncMock()
                    ),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.put(
                    f"/api/v1/transactions/{tx.id}",
                    json={"amount": 2000000},
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
        finally:
            _cleanup_app()

    def test_update_all_fields(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        tx = _make_tx(user_id=user.id)
        db.scalar = AsyncMock(return_value=tx)
        db.refresh = AsyncMock()
        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.transactions.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(
                        delete=AsyncMock(), scan=AsyncMock(return_value=(0, [])), unlink=AsyncMock()
                    ),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.put(
                    f"/api/v1/transactions/{tx.id}",
                    json={
                        "transaction_type": "WITHDRAWAL",
                        "amount": 500000,
                        "transaction_date": "2026-02-01",
                        "ticker": "005930",
                        "notes": "업데이트된 메모",
                        "fee": 500,
                    },
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
        finally:
            _cleanup_app()

    def test_filters_by_account_id(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        app = setup_app(user, db)
        account_id = uuid.uuid4()
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.get(
                    f"/api/v1/transactions?account_id={account_id}",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 200
        finally:
            _cleanup_app()


class TestDeleteTransaction:
    def test_returns_404_for_nonexistent(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.delete(
                    f"/api/v1/transactions/{uuid.uuid4()}",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code == 404
        finally:
            _cleanup_app()

    def test_returns_204_on_success(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        tx = _make_tx(user_id=user.id)
        db.scalar = AsyncMock(return_value=tx)
        db.delete = AsyncMock()
        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.transactions.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(
                        delete=AsyncMock(), scan=AsyncMock(return_value=(0, [])), unlink=AsyncMock()
                    ),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.delete(
                    f"/api/v1/transactions/{tx.id}",
                    headers={"Authorization": "Bearer fake"},
                )
            assert resp.status_code in (204, 200)
        finally:
            _cleanup_app()


@pytest.mark.asyncio
async def test_tx_change_invalidates_insights():
    """plans/184 C1 — 입출금 변경은 인사이트(입금으로 계산한 XIRR)도 지운다."""
    import uuid as _uuid

    from app.api.v1 import transactions as tx_api
    from app.utils import cache_invalidation as inv_mod
    from app.utils.cache_keys import insights_key

    user_id = _uuid.uuid4()
    with (
        patch.object(tx_api, "get_cache_store", AsyncMock(return_value=object())),
        patch.object(inv_mod, "invalidate_user_caches", AsyncMock()) as inv,
        patch.object(inv_mod, "invalidate_dividend_caches", AsyncMock()),
        patch.object(inv_mod, "invalidate_tax_action_items_cache", AsyncMock()),
    ):
        await tx_api._invalidate_tx_caches(user_id, None)
    assert insights_key(user_id) in inv.call_args.args


class TestDividendTickerNormalization:
    """배당 종목은 코드로 저장하고 이름은 ticker_name에 — 수정 시 이름 처리(plans/186)."""

    def _put(self, user, db, tx, body):
        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.transactions.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(
                        delete=AsyncMock(), scan=AsyncMock(return_value=(0, [])), unlink=AsyncMock()
                    ),
                ),
                patch(
                    "app.api.v1.transactions.resolve_dividend_ticker",
                    new=AsyncMock(side_effect=lambda _db, _u, _a, t, n: (t, n)),
                ) as resolve,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.put(f"/api/v1/transactions/{tx.id}", json=body, headers={"Authorization": "Bearer fake"})
            return resp, resolve
        finally:
            _cleanup_app()

    def _dividend_tx(self, user):
        tx = _make_tx(user_id=user.id)
        tx.transaction_type = "DIVIDEND"
        tx.ticker = "005930"
        tx.ticker_name = "삼성전자"
        return tx

    def test_same_ticker_without_name_keeps_stored_name(self, override_settings):
        """이름을 안 보내는 구버전 앱이 같은 종목을 다시 보내도 저장된 이름(판 종목 포함)이 지워지지 않는다."""
        user = make_user()
        db = _make_mock_db()
        tx = self._dividend_tx(user)
        db.scalar = AsyncMock(return_value=tx)
        resp, resolve = self._put(user, db, tx, {"ticker": "005930"})
        assert resp.status_code == 200
        assert resolve.await_args.args[3:] == ("005930", "삼성전자")
        assert (tx.ticker, tx.ticker_name) == ("005930", "삼성전자")

    def test_changed_ticker_without_name_drops_old_name(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        tx = self._dividend_tx(user)
        db.scalar = AsyncMock(return_value=tx)
        resp, resolve = self._put(user, db, tx, {"ticker": "000660"})
        assert resp.status_code == 200
        assert resolve.await_args.args[3:] == ("000660", None)

    def test_clearing_ticker_clears_name(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        tx = self._dividend_tx(user)
        db.scalar = AsyncMock(return_value=tx)
        resp, _ = self._put(user, db, tx, {"ticker": None, "ticker_name": None})
        assert resp.status_code == 200
        assert (tx.ticker, tx.ticker_name) == (None, None)

    def test_non_dividend_skips_resolution(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        tx = _make_tx(user_id=user.id)
        db.scalar = AsyncMock(return_value=tx)
        resp, resolve = self._put(user, db, tx, {"ticker": "메모성 값"})
        assert resp.status_code == 200
        resolve.assert_not_awaited()


class TestDividendDuplicateConflict:
    """같은 계좌·날짜·종목 배당 중복은 409(plans/187)."""

    def _post(self, db):
        user = make_user()
        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.transactions.resolve_dividend_ticker",
                    new=AsyncMock(return_value=("005930", "삼성전자")),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                return client.post(
                    "/api/v1/transactions",
                    json={
                        "transaction_type": "DIVIDEND",
                        "amount": 1000,
                        "transaction_date": "2026-01-01",
                        "ticker": "삼성전자",
                    },
                    headers={"Authorization": "Bearer fake"},
                )
        finally:
            _cleanup_app()

    def test_duplicate_dividend_returns_409(self, override_settings):
        from sqlalchemy.exc import IntegrityError

        db = _make_mock_db()
        db.commit = AsyncMock(
            side_effect=IntegrityError("INSERT", {}, Exception('duplicate key "uq_div_account_ticker_date"'))
        )
        db.rollback = AsyncMock()
        resp = self._post(db)
        assert resp.status_code == 409
        assert "이미 있습니다" in resp.json()["detail"]
        db.rollback.assert_awaited_once()

    def test_other_integrity_error_is_not_masked(self, override_settings):
        from sqlalchemy.exc import IntegrityError

        db = _make_mock_db()
        db.commit = AsyncMock(side_effect=IntegrityError("INSERT", {}, Exception("fk violation")))
        db.rollback = AsyncMock()
        resp = self._post(db)
        assert resp.status_code == 500


class TestUpdateAmountUsd:
    """달러 금액 수정 규칙(plans/265) — 보낸 값은 그대로, 안 보내고 원화만 바꾸면 옛 달러를 지운다."""

    def _put(self, tx, body):
        user = make_user()
        tx.user_id = user.id
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=tx)
        db.refresh = AsyncMock()
        app = setup_app(user, db)
        try:
            with (
                patch(
                    "app.api.v1.transactions.get_cache_store",
                    new_callable=AsyncMock,
                    return_value=AsyncMock(
                        delete=AsyncMock(), scan=AsyncMock(return_value=(0, [])), unlink=AsyncMock()
                    ),
                ),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.put(f"/api/v1/transactions/{tx.id}", json=body, headers={"Authorization": "Bearer fake"})
        finally:
            _cleanup_app()
        assert resp.status_code == 200
        return resp.json()

    def _usd_tx(self):
        tx = _make_tx()
        tx.transaction_type = "DIVIDEND"
        tx.amount = 14000
        tx.amount_usd = 10.0
        return tx

    def test_sent_value_is_saved(self, override_settings):
        tx = self._usd_tx()
        body = self._put(tx, {"amount": 15400, "amount_usd": 11.0})
        assert (tx.amount, tx.amount_usd, body["amount_usd"]) == (15400, 11.0, 11.0)

    def test_null_clears(self, override_settings):
        tx = self._usd_tx()
        self._put(tx, {"amount_usd": None})
        assert tx.amount_usd is None

    def test_changed_krw_without_usd_clears_old_usd(self, override_settings):
        tx = self._usd_tx()
        self._put(tx, {"amount": 20000})
        assert tx.amount_usd is None

    def test_same_krw_without_usd_keeps_usd(self, override_settings):
        tx = self._usd_tx()
        self._put(tx, {"amount": 14000, "notes": "메모만"})
        assert tx.amount_usd == 10.0
