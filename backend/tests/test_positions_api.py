"""포지션 API 테스트 (GET/PUT /api/v1/assets/{account_id}/positions)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.utils.kst import today_kst
from tests.api_helpers import make_user, setup_app


def _make_account(user_id, account_id=None):
    _id = account_id or uuid.uuid4()
    return SimpleNamespace(
        id=_id,
        user_id=user_id,
        name="수동 계좌",
        asset_type="STOCK_OTHER",
        data_source="MANUAL",
        is_active=True,
        is_mock_mode=False,
        manual_amount=0.0,
        manual_currency="KRW",
        deposit_krw=None,
        deposit_usd=None,
        manual_updated_at=None,
    )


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
    return db


class TestSavePositions:
    def test_save_positions_returns_404_for_nonexistent_account(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)
        app = setup_app(user, db)
        payload = [{"ticker": "005930", "name": "삼성전자", "market": "KOSPI", "qty": 10.0, "avg_price": 70000.0}]
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/assets/{uuid.uuid4()}/positions", json=payload)
        assert resp.status_code == 404

    def test_save_positions_returns_200_with_empty_list(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)

        mock_snap = SimpleNamespace(
            id=uuid.uuid4(),
            account_id=account.id,
            user_id=user.id,
            snapshot_date=today_kst(),
            amount_krw=0.0,
        )

        with patch("app.api.v1.positions.get_cache_store") as mock_get_cache:
            mock_cache = AsyncMock()
            mock_cache.set = AsyncMock(return_value=True)
            mock_cache.get = AsyncMock(return_value=None)
            mock_cache.delete = AsyncMock()
            mock_cache.scan = AsyncMock(return_value=(0, []))
            mock_cache.unlink = AsyncMock()
            mock_get_cache.return_value = mock_cache
            with patch("app.utils.inproc_lock.inproc_lock") as mock_lock:
                mock_cm = MagicMock()
                mock_cm.__aenter__ = AsyncMock(return_value=True)
                mock_cm.__aexit__ = AsyncMock(return_value=None)
                mock_lock.return_value = mock_cm
                with (
                    patch("app.api.v1.positions.upsert_snapshot", AsyncMock(return_value=mock_snap)),
                    TestClient(app, raise_server_exceptions=False) as client,
                ):
                    resp = client.put(
                        f"/api/v1/assets/{account.id}/positions",
                        json=[],
                    )
        assert resp.status_code == 200

    def test_save_positions_manual_amount_includes_deposit(self, override_settings):
        """plans/118 B5: manual_amount는 ManualProvider.sync와 같은 정의(평가액 + 예수금)로 저장한다."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        account.deposit_krw = 300_000.0
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)
        mock_snap = SimpleNamespace(id=uuid.uuid4(), account_id=account.id, user_id=user.id)
        payload = [
            {
                "ticker": "005930",
                "name": "삼성전자",
                "market": "KOSPI",
                "qty": 10.0,
                "avg_price": 70000.0,
                "current_price": 80000.0,
            }
        ]
        with (
            patch("app.api.v1.positions.get_cache_store", AsyncMock(return_value=AsyncMock())),
            patch("app.api.v1.positions.inproc_lock") as mock_lock,
            patch("app.api.v1.positions.invalidate_asset_account_caches", AsyncMock()),
            patch("app.api.v1.positions.upsert_snapshot", AsyncMock(return_value=mock_snap)) as mock_upsert,
        ):
            mock_cm = MagicMock()
            mock_cm.__aenter__ = AsyncMock(return_value=True)
            mock_cm.__aexit__ = AsyncMock(return_value=None)
            mock_lock.return_value = mock_cm
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(f"/api/v1/assets/{account.id}/positions", json=payload)
        assert resp.status_code == 200
        assert account.manual_amount == 1_100_000.0
        assert mock_upsert.await_args.kwargs["amount_krw"] == 1_100_000.0
        assert account.manual_updated_at is None  # 보유종목 저장은 현금 확인이 아니다(plans/177 A1)

    def test_save_positions_rate_failure_before_delete(self, override_settings):
        """달러 예수금 환율은 포지션을 지우기 전에 받는다 — 503이면 DELETE도 커밋도 없다(행 잠금을 쥔 채 대기 금지)."""
        from app.exceptions import ServiceUnavailableError

        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        account.deposit_usd = 100.0
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)
        with (
            patch("app.api.v1.positions.get_cache_store", AsyncMock(return_value=AsyncMock())),
            patch("app.api.v1.positions.inproc_lock") as mock_lock,
            patch("app.api.v1.positions.release_read_connection", AsyncMock()) as release,
            patch(
                "app.api.v1.positions.require_live_usd_krw",
                AsyncMock(side_effect=ServiceUnavailableError("환율")),
            ),
        ):
            mock_cm = MagicMock()
            mock_cm.__aenter__ = AsyncMock(return_value=True)
            mock_cm.__aexit__ = AsyncMock(return_value=None)
            mock_lock.return_value = mock_cm
            db.execute.reset_mock()
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(f"/api/v1/assets/{account.id}/positions", json=[])
        assert resp.status_code == 503
        release.assert_awaited_once()
        db.execute.assert_not_called()
        db.commit.assert_not_called()

    def test_save_positions_rejects_synced_account(self, override_settings):
        """plans/117 B6: 증권사 연동 계좌의 오늘 스냅샷을 수동 값으로 덮지 않는다."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        account.data_source = "KIS_API"
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/assets/{account.id}/positions", json=[])
        assert resp.status_code == 400
        db.commit.assert_not_called()

    def test_save_positions_rejects_oversized_list(self, override_settings):
        """plans/159 A6: 항목마다 행 2개를 만들므로 목록 길이에 상한이 있다."""
        from app.api.v1.positions import MAX_MANUAL_POSITIONS

        user = make_user()
        db = _make_mock_db()
        app = setup_app(user, db)
        item = {"ticker": "005930", "name": "삼성전자", "qty": 1, "avg_price": 70000}
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(f"/api/v1/assets/{uuid.uuid4()}/positions", json=[item] * (MAX_MANUAL_POSITIONS + 1))
        assert resp.status_code == 422
        db.commit.assert_not_called()


class TestGetPositions:
    def test_returns_401_without_auth(self, override_settings):
        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        account_id = uuid.uuid4()
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get(f"/api/v1/assets/{account_id}/positions")
        assert resp.status_code == 401

    def test_returns_404_for_nonexistent_account(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        db.scalar = AsyncMock(return_value=None)  # account not found
        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get(f"/api/v1/assets/{uuid.uuid4()}/positions")
        assert resp.status_code == 404

    def test_returns_positions_for_valid_account(self, override_settings):
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        db.scalar = AsyncMock(return_value=account)

        result = MagicMock()
        mock_pos = SimpleNamespace(
            ticker="005930",
            name="삼성전자",
            market="KOSPI",
            qty=10.0,
            avg_price=70000.0,
            current_price=75000.0,
            value_krw=750000.0,
            currency="KRW",
            usd_rate=None,
            avg_price_usd=None,
        )
        mock_pos.to_dict = lambda: {
            "ticker": mock_pos.ticker,
            "name": mock_pos.name,
            "market": mock_pos.market,
            "qty": mock_pos.qty,
            "avg_price": mock_pos.avg_price,
            "current_price": mock_pos.current_price,
        }
        result.scalars.return_value.all.return_value = [mock_pos]
        db.execute = AsyncMock(return_value=result)

        app = setup_app(user, db)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get(f"/api/v1/assets/{account.id}/positions")
        assert resp.status_code == 200
        data = resp.json()
        assert "positions" in data
        assert "summary" in data


class TestSavePositionsExtended:
    """save_positions 추가 커버 — _build, USD rate, lock conflict (lines 97, 108-109, 121, 125, 139)."""

    def _make_cache_lock_ctx(self, acquired=True):
        mock_cm = MagicMock()
        mock_cm.__aenter__ = AsyncMock(return_value=acquired)
        mock_cm.__aexit__ = AsyncMock(return_value=None)
        return mock_cm

    def test_save_positions_with_actual_positions(self, override_settings):
        """비어 있지 않은 포지션 리스트 저장 (lines 108-109, 121, 139)."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)

        mock_snap = SimpleNamespace(id=uuid.uuid4(), account_id=account.id, user_id=user.id)

        with patch("app.api.v1.positions.get_cache_store") as mock_gr:
            mock_cache = AsyncMock()
            mock_cache.set = AsyncMock(return_value=True)
            mock_cache.get = AsyncMock(return_value=None)
            mock_cache.delete = AsyncMock()
            mock_cache.scan = AsyncMock(return_value=(0, []))
            mock_cache.unlink = AsyncMock()
            mock_gr.return_value = mock_cache
            with (
                patch("app.utils.inproc_lock.inproc_lock", return_value=self._make_cache_lock_ctx(True)),
                patch("app.api.v1.positions.upsert_snapshot", AsyncMock(return_value=mock_snap)),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.put(
                    f"/api/v1/assets/{account.id}/positions",
                    json=[
                        {
                            "ticker": "005930",
                            "name": "삼성전자",
                            "market": "KOSPI",
                            "qty": 10.0,
                            "avg_price": 70000.0,
                        }
                    ],
                )
        assert resp.status_code == 200
        data = resp.json()
        assert "positions" in data
        assert len(data["positions"]) == 1

    def test_save_positions_with_deposit_usd_fetches_rate(self, override_settings):
        """deposit_usd 있을 때 환율 조회 경로 (line 125)."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        account.deposit_usd = 1000.0
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)

        mock_snap = SimpleNamespace(id=uuid.uuid4(), account_id=account.id, user_id=user.id)

        with patch("app.api.v1.positions.get_cache_store") as mock_gr:
            mock_cache = AsyncMock()
            mock_cache.set = AsyncMock(return_value=True)
            mock_cache.get = AsyncMock(return_value=None)
            mock_cache.delete = AsyncMock()
            mock_cache.scan = AsyncMock(return_value=(0, []))
            mock_cache.unlink = AsyncMock()
            mock_gr.return_value = mock_cache
            with (
                patch("app.utils.inproc_lock.inproc_lock", return_value=self._make_cache_lock_ctx(True)),
                patch("app.api.v1.positions.upsert_snapshot", AsyncMock(return_value=mock_snap)),
                patch("app.api.v1.positions.fetch_usd_krw", AsyncMock(return_value=1350.0)),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.put(
                    f"/api/v1/assets/{account.id}/positions",
                    json=[
                        {
                            "ticker": "005930",
                            "name": "삼성전자",
                            "market": "KOSPI",
                            "qty": 5.0,
                            "avg_price": 70000.0,
                        }
                    ],
                )
        assert resp.status_code == 200

    def test_save_positions_lock_conflict_returns_409(self, override_settings):
        """Cache 락 획득 실패 시 409 (line 97)."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)

        with patch("app.api.v1.positions.get_cache_store") as mock_gr:
            mock_cache = AsyncMock()
            mock_cache.set = AsyncMock(return_value=None)  # Lock NOT acquired
            mock_cache.delete = AsyncMock()
            mock_cache.scan = AsyncMock(return_value=(0, []))
            mock_cache.unlink = AsyncMock()
            mock_gr.return_value = mock_cache
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.put(
                    f"/api/v1/assets/{account.id}/positions",
                    json=[],
                )
        assert resp.status_code == 409


class TestSyncPositionPrices:
    """sync_position_prices 엔드포인트 커버 (lines 155-215)."""

    def _make_cache_lock_ctx(self, acquired=True):
        mock_cm = MagicMock()
        mock_cm.__aenter__ = AsyncMock(return_value=acquired)
        mock_cm.__aexit__ = AsyncMock(return_value=None)
        return mock_cm

    def test_sync_no_positions_returns_400(self, override_settings):
        """저장된 포지션 없을 때 400 (lines 155-173)."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)

        with patch("app.api.v1.positions.get_cache_store") as mock_gr:
            mock_cache = AsyncMock()
            mock_cache.set = AsyncMock(return_value=True)
            mock_cache.delete = AsyncMock()
            mock_cache.scan = AsyncMock(return_value=(0, []))
            mock_cache.unlink = AsyncMock()
            mock_gr.return_value = mock_cache
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.post(f"/api/v1/assets/{account.id}/positions/sync-prices")
        assert resp.status_code == 400

    def test_sync_prices_rejects_synced_account(self, override_settings):
        """plans/144 A1: 연동 계좌의 오늘 스냅샷을 MANUAL로 덮지 않는다(포지션 조회 전에 거부)."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        account.data_source = "KIWOOM_API"
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)

        with (
            patch("app.api.v1.positions.upsert_snapshot", new_callable=AsyncMock) as mock_upsert,
            patch("app.api.v1.positions.fetch_prices_batch", new_callable=AsyncMock) as mock_prices,
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.post(f"/api/v1/assets/{account.id}/positions/sync-prices")
        assert resp.status_code == 400
        mock_upsert.assert_not_called()
        mock_prices.assert_not_called()
        db.commit.assert_not_called()
        assert account.manual_amount == 0.0

    def test_sync_prices_lock_conflict_returns_409(self, override_settings):
        """sync-prices 락 획득 실패 시 409 (line 161)."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        db.scalar = AsyncMock(return_value=account)
        app = setup_app(user, db)

        with patch("app.api.v1.positions.get_cache_store") as mock_gr:
            mock_cache = AsyncMock()
            mock_cache.set = AsyncMock(return_value=None)  # Lock NOT acquired
            mock_cache.delete = AsyncMock()
            mock_cache.scan = AsyncMock(return_value=(0, []))
            mock_cache.unlink = AsyncMock()
            mock_gr.return_value = mock_cache
            with TestClient(app, raise_server_exceptions=False) as client:
                resp = client.post(f"/api/v1/assets/{account.id}/positions/sync-prices")
        assert resp.status_code == 409

    def test_sync_prices_success(self, override_settings):
        """현재가 동기화 성공 경로. manual_amount도 저장 경로처럼 예수금을 포함한다(plans/119 A2)."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        account.deposit_krw = 100_000.0
        db.scalar = AsyncMock(return_value=account)

        mock_pos = SimpleNamespace(
            ticker="005930",
            name="삼성전자",
            market="KOSPI",
            qty=10.0,
            avg_price=70000.0,
            current_price=75000.0,
            value_krw=750000.0,
        )
        mock_pos.to_dict = lambda: {
            "ticker": mock_pos.ticker,
            "name": mock_pos.name,
            "market": mock_pos.market,
            "qty": mock_pos.qty,
            "avg_price": mock_pos.avg_price,
            "current_price": mock_pos.current_price,
        }

        pos_result = MagicMock()
        pos_result.scalars.return_value.all.return_value = [mock_pos]
        db.execute = AsyncMock(return_value=pos_result)

        mock_snap = SimpleNamespace(id=uuid.uuid4(), account_id=account.id)
        app = setup_app(user, db)

        with patch("app.api.v1.positions.get_cache_store") as mock_gr:
            mock_cache = AsyncMock()
            mock_cache.set = AsyncMock(return_value=True)
            mock_cache.delete = AsyncMock()
            mock_cache.scan = AsyncMock(return_value=(0, []))
            mock_cache.unlink = AsyncMock()
            mock_gr.return_value = mock_cache
            with (
                patch("app.api.v1.positions.fetch_prices_batch", AsyncMock(return_value={"005930": 76000.0})),
                patch("app.api.v1.positions.fetch_usd_krw", AsyncMock(return_value=None)),
                patch("app.api.v1.positions.upsert_snapshot", AsyncMock(return_value=mock_snap)),
                patch("app.api.v1.positions.sync_snapshot_positions", AsyncMock()),
                patch("app.api.v1.positions.invalidate_asset_account_caches", AsyncMock()) as invalidate,
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.post(f"/api/v1/assets/{account.id}/positions/sync-prices")
        assert resp.status_code == 200
        data = resp.json()
        assert "positions" in data
        assert account.manual_amount == pytest.approx(mock_pos.current_price * mock_pos.qty + 100_000.0)
        # 현재가만 바뀌었다 — 추천·위험·실현손익 캐시는 지우지 않는다(plans/159 D2)
        assert invalidate.await_args.kwargs == {"positions_changed": False, "holdings_changed": False}

    def test_sync_prices_overseas_applies_usd_rate(self, override_settings):
        """해외 종목 환율 적용 경로 (lines 181, 187)."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        db.scalar = AsyncMock(return_value=account)

        mock_pos = SimpleNamespace(
            ticker="AAPL",
            name="애플",
            market="NASDAQ",
            qty=5.0,
            avg_price=200000.0,
            current_price=200000.0,
            value_krw=1000000.0,
        )
        mock_pos.to_dict = lambda: {
            "ticker": mock_pos.ticker,
            "name": mock_pos.name,
            "market": mock_pos.market,
            "qty": mock_pos.qty,
            "avg_price": mock_pos.avg_price,
            "current_price": mock_pos.current_price,
        }

        pos_result = MagicMock()
        pos_result.scalars.return_value.all.return_value = [mock_pos]
        db.execute = AsyncMock(return_value=pos_result)

        mock_snap = SimpleNamespace(id=uuid.uuid4(), account_id=account.id)
        app = setup_app(user, db)

        with patch("app.api.v1.positions.get_cache_store") as mock_gr:
            mock_cache = AsyncMock()
            mock_cache.set = AsyncMock(return_value=True)
            mock_cache.delete = AsyncMock()
            mock_cache.scan = AsyncMock(return_value=(0, []))
            mock_cache.unlink = AsyncMock()
            mock_gr.return_value = mock_cache
            with (
                patch("app.api.v1.positions.fetch_prices_batch", AsyncMock(return_value={"AAPL": 210.0})),
                patch("app.api.v1.positions.fetch_usd_krw", AsyncMock(return_value=1350.0)),
                patch("app.api.v1.positions.upsert_snapshot", AsyncMock(return_value=mock_snap)),
                patch("app.api.v1.positions.sync_snapshot_positions", AsyncMock()),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.post(f"/api/v1/assets/{account.id}/positions/sync-prices")
        assert resp.status_code == 200
        assert mock_pos.current_price == pytest.approx(210.0 * 1350.0)

    def test_sync_prices_no_price_in_map_uses_fallback(self, override_settings):
        """가격 미조회 시 기존 current_price 사용 (line 191)."""
        user = make_user()
        db = _make_mock_db()
        account = _make_account(user.id)
        db.scalar = AsyncMock(return_value=account)

        mock_pos = SimpleNamespace(
            ticker="005930",
            name="삼성전자",
            market="KOSPI",
            qty=10.0,
            avg_price=70000.0,
            current_price=71000.0,
            value_krw=710000.0,
        )
        mock_pos.to_dict = lambda: {
            "ticker": mock_pos.ticker,
            "name": mock_pos.name,
            "market": mock_pos.market,
            "qty": mock_pos.qty,
            "avg_price": mock_pos.avg_price,
            "current_price": mock_pos.current_price,
        }

        pos_result = MagicMock()
        pos_result.scalars.return_value.all.return_value = [mock_pos]
        db.execute = AsyncMock(return_value=pos_result)

        mock_snap = SimpleNamespace(id=uuid.uuid4(), account_id=account.id)
        app = setup_app(user, db)

        with patch("app.api.v1.positions.get_cache_store") as mock_gr:
            mock_cache = AsyncMock()
            mock_cache.set = AsyncMock(return_value=True)
            mock_cache.delete = AsyncMock()
            mock_cache.scan = AsyncMock(return_value=(0, []))
            mock_cache.unlink = AsyncMock()
            mock_gr.return_value = mock_cache
            with (
                patch(
                    "app.api.v1.positions.fetch_prices_batch", AsyncMock(return_value={})
                ),  # Empty → ticker not found
                patch("app.api.v1.positions.fetch_usd_krw", AsyncMock(return_value=None)),
                patch("app.api.v1.positions.upsert_snapshot", AsyncMock(return_value=mock_snap)),
                patch("app.api.v1.positions.sync_snapshot_positions", AsyncMock()),
                TestClient(app, raise_server_exceptions=False) as client,
            ):
                resp = client.post(f"/api/v1/assets/{account.id}/positions/sync-prices")
        assert resp.status_code == 200
        assert mock_pos.current_price == pytest.approx(71000.0)  # Unchanged
