"""asset_service.py 추가 단위 테스트 — sync_account, get_provider."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


class TestGetProvider:
    def test_kis_api_returns_kis_provider(self, override_settings, make_account):
        from app.providers.kis_provider import KISProvider
        from app.services.accounts.asset_service import get_provider

        account = make_account(data_source="KIS_API")
        provider = get_provider(account)
        assert isinstance(provider, KISProvider)

    def test_kiwoom_api_returns_kiwoom_provider(self, override_settings, make_account):
        from app.providers.kiwoom_provider import KiwoomProvider
        from app.services.accounts.asset_service import get_provider

        account = make_account(data_source="KIWOOM_API")
        provider = get_provider(account)
        assert isinstance(provider, KiwoomProvider)

    def test_manual_returns_manual_provider(self, override_settings, make_account):
        from app.providers.manual_provider import ManualProvider
        from app.services.accounts.asset_service import get_provider

        account = make_account(data_source="MANUAL")
        provider = get_provider(account)
        assert isinstance(provider, ManualProvider)

    def test_unknown_raises_credential_error(self, override_settings, make_account):
        from app.exceptions import ProviderCredentialError
        from app.services.accounts.asset_service import get_provider

        account = make_account(data_source="UNKNOWN_SOURCE")
        with pytest.raises(ProviderCredentialError):
            get_provider(account)


class TestSyncAccount:
    @pytest.mark.asyncio
    async def test_sync_account_calls_provider_and_returns_snapshot(self, mock_db, override_settings, make_account):
        from app.providers.base import BalanceResult
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="MANUAL")

        balance = BalanceResult(
            total_value_krw=10_000_000.0,
            positions=[],
        )

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)

        fake_snapshot = SimpleNamespace(id=uuid.uuid4())

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=AsyncMock(return_value=fake_snapshot)),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            result = await sync_account(account, mock_db, cache=MagicMock())

        assert result.snapshot is fake_snapshot
        assert result.positions_changed is False
        mock_provider.sync.assert_called_once()

    @pytest.mark.asyncio
    async def test_sync_account_updates_deposit_krw(self, mock_db, override_settings, make_account):
        from app.providers.base import BalanceResult
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="MANUAL")

        balance = BalanceResult(
            total_value_krw=5_000_000.0,
            deposit_krw=1_000_000.0,
            positions=[],
        )

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        fake_snapshot = SimpleNamespace(id=uuid.uuid4())

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=AsyncMock(return_value=fake_snapshot)),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        assert account.deposit_krw == 1_000_000.0

    @pytest.mark.asyncio
    async def test_sync_account_updates_deposit_usd_from_foreign(self, mock_db, override_settings, make_account):
        """deposit_foreign 있으면 account.deposit_usd에 반영 (line 99)."""
        from app.providers.base import BalanceResult
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="MANUAL")

        balance = BalanceResult(
            total_value_krw=5_000_000.0,
            deposit_foreign=500.0,
            positions=[],
        )

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        fake_snapshot = SimpleNamespace(id=uuid.uuid4())

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=AsyncMock(return_value=fake_snapshot)),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        assert account.deposit_usd == 500.0

    @pytest.mark.asyncio
    async def test_sync_account_deposit_foreign_none_preserves_existing_usd(
        self, mock_db, override_settings, make_account
    ):
        """deposit_foreign=None(해외 조회 실패/미조회) → 기존 account.deposit_usd 유지."""
        from app.providers.base import BalanceResult
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="KIWOOM_API")
        account.deposit_usd = 777.0

        balance = BalanceResult(total_value_krw=5_000_000.0, deposit_foreign=None, positions=[])
        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service._CIRCUITS", {}),
            patch(
                "app.services.accounts.asset_service.upsert_snapshot",
                new=AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
            ),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        assert account.deposit_usd == 777.0

    @pytest.mark.asyncio
    async def test_sync_account_deposit_foreign_zero_clears_stale_usd(self, mock_db, override_settings, make_account):
        """deposit_foreign=0.0(확정값) → stale account.deposit_usd를 0으로 갱신."""
        from app.providers.base import BalanceResult
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="KIWOOM_API")
        account.deposit_usd = 777.0

        balance = BalanceResult(total_value_krw=5_000_000.0, deposit_foreign=0.0, positions=[])
        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service._CIRCUITS", {}),
            patch(
                "app.services.accounts.asset_service.upsert_snapshot",
                new=AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
            ),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        assert account.deposit_usd == 0.0

    @pytest.mark.asyncio
    async def test_sync_account_with_positions_deletes_old_positions(self, mock_db, override_settings, make_account):
        from app.providers.base import BalanceResult, Position
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="MANUAL")

        pos = Position(
            ticker="AAPL",
            name="Apple",
            market="NASDAQ",
            qty=10,
            avg_price=150_000.0,
            current_price=185_000.0,
            currency="USD",
            value_krw=1_850_000.0,
        )
        balance = BalanceResult(
            total_value_krw=1_850_000.0,
            positions=[pos],
        )

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        fake_snapshot = SimpleNamespace(id=uuid.uuid4())

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=AsyncMock(return_value=fake_snapshot)),
            patch("app.services.accounts.asset_service.sync_snapshot_positions", new=AsyncMock()),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        # db.execute was called for delete operation
        mock_db.execute.assert_called()

    @pytest.mark.asyncio
    async def test_sync_account_positions_changed_true_for_new_ticker(self, mock_db, override_settings, make_account):
        """기존 보유가 없던 계좌가 신규 매수하면 positions_changed=True → 배당 캐시 전체 무효화."""
        from app.providers.base import BalanceResult, Position
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="MANUAL")
        pos = Position(
            ticker="AAPL",
            name="Apple",
            market="NASDAQ",
            qty=10,
            avg_price=150_000.0,
            current_price=185_000.0,
            currency="USD",
            value_krw=1_850_000.0,
        )
        balance = BalanceResult(total_value_krw=1_850_000.0, positions=[pos])

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        fake_snapshot = SimpleNamespace(id=uuid.uuid4())

        # mock_db.execute 기본값(빈 리스트) = 동기화 전 보유 종목 없음
        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=AsyncMock(return_value=fake_snapshot)),
            patch("app.services.accounts.asset_service.sync_snapshot_positions", new=AsyncMock()),
            patch(
                "app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()
            ) as mock_invalidate,
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            result = await sync_account(account, mock_db, cache=MagicMock())

        assert result.positions_changed is True
        assert mock_invalidate.call_args.kwargs["positions_changed"] is True

    @pytest.mark.asyncio
    async def test_sync_account_positions_changed_false_when_ticker_set_unchanged(
        self, mock_db, override_settings, make_account
    ):
        """이미 보유 중인 종목의 가격/수량만 갱신되는 일반 동기화는 positions_changed=False →
        종목별 배당 추정(외부 API 폴백 체인) 캐시는 그대로 유지해 재계산을 피한다."""
        from app.providers.base import BalanceResult, Position
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="MANUAL")
        pos = Position(
            ticker="AAPL",
            name="Apple",
            market="NASDAQ",
            qty=12,  # 수량만 변경 — 티커 구성은 동일
            avg_price=150_000.0,
            current_price=190_000.0,
            currency="USD",
            value_krw=2_280_000.0,
        )
        balance = BalanceResult(total_value_krw=2_280_000.0, positions=[pos])

        # 동기화 전에도 동일 티커(AAPL/NASDAQ)를 보유 중이었던 상황 — 수량 10 → 12
        mock_db.execute.return_value.all.return_value = [SimpleNamespace(ticker="AAPL", market="NASDAQ", qty=10)]

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        fake_snapshot = SimpleNamespace(id=uuid.uuid4())

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=AsyncMock(return_value=fake_snapshot)),
            patch("app.services.accounts.asset_service.sync_snapshot_positions", new=AsyncMock()),
            patch(
                "app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()
            ) as mock_invalidate,
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            result = await sync_account(account, mock_db, cache=MagicMock())

        assert result.positions_changed is False
        assert mock_invalidate.call_args.kwargs["positions_changed"] is False
        # 수량이 바뀌었으니(일부 매도·추가 매수) 실현손익·리스크 캐시는 지운다
        assert mock_invalidate.call_args.kwargs["holdings_changed"] is True

    @pytest.mark.asyncio
    async def test_sync_account_holdings_unchanged_when_ticker_and_qty_same(
        self, mock_db, override_settings, make_account
    ):
        """종목·수량이 그대로(DB Numeric 10.0000 vs 브로커 10)면 holdings_changed=False — 가격만 갱신."""
        from decimal import Decimal

        from app.providers.base import BalanceResult, Position
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="MANUAL")
        pos = Position(
            ticker="AAPL",
            name="Apple",
            market="NASDAQ",
            qty=10,
            avg_price=150_000.0,
            current_price=190_000.0,
            currency="USD",
            value_krw=1_900_000.0,
        )
        balance = BalanceResult(total_value_krw=1_900_000.0, positions=[pos])
        mock_db.execute.return_value.all.return_value = [
            SimpleNamespace(ticker="AAPL", market="NASDAQ", qty=Decimal("10.0000"))
        ]

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        fake_snapshot = SimpleNamespace(id=uuid.uuid4())

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=AsyncMock(return_value=fake_snapshot)),
            patch("app.services.accounts.asset_service.sync_snapshot_positions", new=AsyncMock()),
            patch(
                "app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()
            ) as mock_invalidate,
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        assert mock_invalidate.call_args.kwargs["positions_changed"] is False
        assert mock_invalidate.call_args.kwargs["holdings_changed"] is False

    @pytest.mark.asyncio
    async def test_sync_account_success_sets_last_synced_at_and_clears_error(
        self, mock_db, override_settings, make_account
    ):
        """성공 시 last_synced_at이 갱신되고, 이전 실패로 남아있던 last_sync_error는 초기화된다."""
        from app.providers.base import BalanceResult
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="MANUAL", last_sync_error="이전 동기화 실패 메시지")
        balance = BalanceResult(total_value_krw=1_000_000.0, positions=[])

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        fake_snapshot = SimpleNamespace(id=uuid.uuid4())

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=AsyncMock(return_value=fake_snapshot)),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        assert account.last_synced_at is not None
        assert account.last_sync_error is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("deposit_foreign", "confirmed"), [(None, False), (0.0, True), (120.5, True)])
    async def test_sync_marks_usd_time_only_when_usd_confirmed(
        self, mock_db, override_settings, make_account, deposit_foreign, confirmed
    ):
        """plans/129 B2 — 해외 조회 실패(None)는 달러를 유지하고 달러 기준 시각도 그대로 둔다."""
        from app.providers.base import BalanceResult
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="MANUAL")
        account.deposit_usd_synced_at = None
        balance = BalanceResult(total_value_krw=1_000_000.0, positions=[], deposit_foreign=deposit_foreign)
        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch(
                "app.services.accounts.asset_service.upsert_snapshot",
                new=AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
            ),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        assert (account.deposit_usd_synced_at is not None) is confirmed

    @pytest.mark.asyncio
    async def test_sync_account_provider_failure_persists_error_and_reraises(
        self, mock_db, override_settings, make_account
    ):
        """provider 호출 실패 시 last_sync_error를 커밋하고 원래 예외를 그대로 재-raise한다."""
        from app.exceptions import ProviderCredentialError
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="KIS_API")

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(side_effect=ProviderCredentialError("KIS 자격증명이 없습니다"))

        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
            pytest.raises(ProviderCredentialError),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        assert account.last_sync_error == "KIS 자격증명이 없습니다"
        assert not hasattr(account, "last_synced_at")
        mock_db.rollback.assert_called_once()
        mock_db.commit.assert_called_once()


def _executed_deletes(mock_db) -> list[str]:
    from sqlalchemy.sql.dml import Delete

    return [str(c.args[0]) for c in mock_db.execute.call_args_list if isinstance(c.args[0], Delete)]


class TestSyncAccountPositionReplacement:
    """브로커 동기화 결과로 현재 포지션을 교체하는 규칙 (전량 매도 / 해외 조회 실패)."""

    async def _run(self, account, balance, mock_db):
        from app.services.accounts.asset_service import sync_account

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service._CIRCUITS", {}),
            patch(
                "app.services.accounts.asset_service.upsert_snapshot",
                new=AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
            ),
            patch("app.services.accounts.asset_service.sync_snapshot_positions", new=AsyncMock()),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

    @pytest.mark.asyncio
    async def test_broker_empty_result_clears_all_positions(self, mock_db, override_settings, make_account):
        """브로커 조회 성공 + 빈 결과(전량 매도) → 기존 포지션 전부 삭제."""
        from app.providers.base import BalanceResult

        account = make_account(data_source="KIS_API")
        await self._run(account, BalanceResult(total_value_krw=0.0, positions=[]), mock_db)

        deletes = _executed_deletes(mock_db)
        assert len(deletes) == 1
        assert "currency" not in deletes[0]

    @pytest.mark.asyncio
    async def test_overseas_unknown_only_replaces_krw_positions(self, mock_db, override_settings, make_account):
        """해외 조회 실패(overseas_known=False) → KRW 포지션만 교체, 해외 포지션 보존."""
        from app.providers.base import BalanceResult

        account = make_account(data_source="KIS_API")
        balance = BalanceResult(total_value_krw=0.0, positions=[], deposit_foreign=None, overseas_known=False)
        await self._run(account, balance, mock_db)

        deletes = _executed_deletes(mock_db)
        assert len(deletes) == 1
        assert "currency" in deletes[0]

    @pytest.mark.parametrize("overseas_known", [False, True])
    @pytest.mark.asyncio
    async def test_overseas_unknown_snapshot_includes_preserved_overseas(
        self, mock_db, override_settings, make_account, overseas_known
    ):
        """해외 조회 실패 시 스냅샷 금액·포지션에 보존된 해외 포지션과 기존 외화예수금을 합산한다.
        확정(True)이면 balance 값 그대로."""
        from app.providers.base import BalanceResult, Position
        from app.services.accounts.asset_service import sync_account

        account = make_account(data_source="KIS_API")
        account.deposit_usd = 100.0
        domestic = Position(
            ticker="005930",
            name="삼성전자",
            market="KRX",
            qty=10,
            avg_price=80_000.0,
            current_price=100_000.0,
            currency="KRW",
        )
        balance = BalanceResult(
            total_value_krw=1_000_000.0,
            invested_krw=800_000.0,
            pnl_krw=200_000.0,
            positions=[domestic],
            deposit_foreign=None if not overseas_known else 100.0,
            overseas_known=overseas_known,
            usd_krw_rate=1_400.0,
        )
        preserved = SimpleNamespace(ticker="AAPL", market="NASD", value_krw=500_000.0, avg_price=200_000.0, qty=2)

        mock_provider = AsyncMock()
        mock_provider.sync = AsyncMock(return_value=balance)
        upsert = AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))
        snap_positions = AsyncMock()
        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=mock_provider),
            patch("app.services.accounts.asset_service._CIRCUITS", {}),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=upsert),
            patch("app.services.accounts.asset_service.sync_snapshot_positions", new=snap_positions),
            patch(
                "app.services.accounts.asset_service._preserved_overseas_positions",
                new=AsyncMock(return_value=[preserved]),
            ),
            patch("app.services.accounts.asset_service.fetch_yahoo_batch", new=AsyncMock(return_value={})),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())

        kwargs = upsert.call_args.kwargs
        positions = snap_positions.call_args.kwargs["positions"]
        if overseas_known:
            assert kwargs["amount_krw"] == 1_000_000.0
            assert kwargs["invested_amount"] == 800_000.0
            assert positions == [domestic]
        else:
            assert kwargs["amount_krw"] == 1_000_000.0 + 500_000.0 + 100.0 * 1_400.0
            assert kwargs["invested_amount"] == 800_000.0 + 400_000.0
            assert kwargs["unrealized_pnl"] == 200_000.0 + 100_000.0
            assert positions == [domestic, preserved]

    @pytest.mark.asyncio
    async def test_revalue_preserved_overseas_uses_yahoo_price(self, override_settings):
        """보존 해외 포지션은 Yahoo 현재가(USD) × 이번 환율로 재평가, 가격 없는 종목은 기존 값 유지."""
        from app.services.accounts.asset_service import _revalue_preserved_overseas

        aapl = SimpleNamespace(ticker="AAPL", market="NASD", qty=2, current_price=1.0, value_krw=2.0, usd_rate=1.0)
        msft = SimpleNamespace(ticker="MSFT", market="NASD", qty=1, current_price=5.0, value_krw=5.0, usd_rate=1.0)
        with patch(
            "app.services.accounts.asset_service.fetch_yahoo_batch", new=AsyncMock(return_value={"AAPL": 300.0})
        ):
            await _revalue_preserved_overseas([aapl, msft], 1_400.0)

        assert aapl.current_price == 420_000.0
        assert aapl.value_krw == 840_000.0
        assert aapl.usd_rate == 1_400.0
        assert (msft.current_price, msft.value_krw) == (5.0, 5.0)

    @pytest.mark.parametrize("failure", ["fallback_rate", "yahoo_error"])
    @pytest.mark.asyncio
    async def test_revalue_preserved_overseas_keeps_values_on_failure(self, override_settings, failure):
        from app.core.config import settings
        from app.services.accounts.asset_service import _revalue_preserved_overseas

        pos = SimpleNamespace(ticker="AAPL", market="NASD", qty=2, current_price=1.0, value_krw=2.0, usd_rate=1.0)
        if failure == "fallback_rate":
            yahoo = AsyncMock(return_value={"AAPL": 300.0})
        else:
            yahoo = AsyncMock(side_effect=RuntimeError("boom"))
        rate = settings.usd_krw_fallback_rate if failure == "fallback_rate" else 1_400.0
        with patch("app.services.accounts.asset_service.fetch_yahoo_batch", new=yahoo):
            await _revalue_preserved_overseas([pos], rate)

        assert (pos.current_price, pos.value_krw) == (1.0, 2.0)
        if failure == "fallback_rate":
            yahoo.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_manual_empty_result_does_not_touch_positions(self, mock_db, override_settings, make_account):
        from app.providers.base import BalanceResult

        account = make_account(data_source="MANUAL")
        await self._run(account, BalanceResult(total_value_krw=1_000.0, positions=[]), mock_db)

        assert _executed_deletes(mock_db) == []


class TestSyncAccountNow:
    @pytest.mark.asyncio
    async def test_uses_own_short_lived_session_and_rereads_account(self, mock_db, override_settings, make_account):
        """요청 세션이 아닌 AsyncSessionLocal()로 연 별도 세션을 사용하고(QueuePool 고갈 수정), account는 merge하지 않고
        새로 읽는다 — merge는 요청 시점 값을 복사해 그 사이 삭제·수정을 되돌린다(plans/156 A1)."""
        from app.services.accounts.asset_service import sync_account_now

        account = make_account(data_source="MANUAL")
        fake_snapshot = SimpleNamespace(id=uuid.uuid4(), snapshot_date="2026-09-12", amount_krw=1_000_000.0)

        mock_db.__aenter__ = AsyncMock(return_value=mock_db)
        mock_db.__aexit__ = AsyncMock(return_value=None)
        fresh = make_account(data_source="MANUAL")
        fresh.id = account.id
        mock_db.get = AsyncMock(return_value=fresh)
        mock_db.merge = AsyncMock()

        from app.services.accounts.asset_service import SyncAccountResult

        cache = AsyncMock()
        fake_result = SyncAccountResult(snapshot=fake_snapshot, positions_changed=False)
        with (
            patch("app.services.accounts.asset_service.AsyncSessionLocal", return_value=mock_db),
            patch(
                "app.services.accounts.asset_service.sync_account", new=AsyncMock(return_value=fake_result)
            ) as mock_sync,
        ):
            result = await sync_account_now(account, cache=cache)

        mock_db.merge.assert_not_awaited()
        mock_sync.assert_awaited_once_with(fresh, mock_db, cache)
        # plans/128 A1 — 사용자가 누른 동기화는 "해외 없음" 표식을 지워 달러 예수금을 다시 조회한다
        from app.utils.cache_keys import has_overseas_key

        cache.delete.assert_awaited_once_with(has_overseas_key(account.id))
        assert result == {
            "detail": "동기화 완료",
            "snapshot_date": "2026-09-12",
            "amount_krw": 1_000_000.0,
        }

    @pytest.mark.asyncio
    async def test_inactive_account_is_not_synced(self, mock_db, override_settings, make_account):
        """요청과 동기화 사이에 삭제(is_active=False)된 계좌는 동기화하지 않고 404 — merge였다면 삭제를 되돌렸다."""
        from app.exceptions import NotFoundError
        from app.services.accounts.asset_service import sync_account_now

        account = make_account(data_source="MANUAL")
        mock_db.__aenter__ = AsyncMock(return_value=mock_db)
        mock_db.__aexit__ = AsyncMock(return_value=None)
        mock_db.get = AsyncMock(return_value=make_account(data_source="MANUAL", is_active=False))

        with (
            patch("app.services.accounts.asset_service.AsyncSessionLocal", return_value=mock_db),
            patch("app.services.accounts.asset_service.sync_account", new=AsyncMock()) as mock_sync,
            pytest.raises(NotFoundError),
        ):
            await sync_account_now(account, cache=AsyncMock())

        mock_sync.assert_not_awaited()


class TestKiwoomSyncPaused:
    """KIWOOM_SYNC_ENABLED=false 서버(운영)는 키움만 건너뛰고 실패로 기록하지 않는다."""

    async def test_manual_sync_is_rejected_without_recording_failure(self, make_account, monkeypatch):
        from app.core.config import settings
        from app.exceptions import ConflictError
        from app.services.accounts.asset_service import sync_account_now

        monkeypatch.setattr(settings, "kiwoom_sync_enabled", False)
        with (
            patch("app.services.accounts.asset_service.AsyncSessionLocal") as session,
            pytest.raises(ConflictError, match="로컬 PC"),
        ):
            await sync_account_now(make_account(data_source="KIWOOM_API"), cache=AsyncMock())
        session.assert_not_called()

    @pytest.mark.parametrize(
        ("data_source", "enabled", "expected"),
        [("KIWOOM_API", False, True), ("KIWOOM_API", True, False), ("KIS_API", False, False)],
    )
    def test_only_kiwoom_is_paused(self, make_account, monkeypatch, data_source, enabled, expected):
        from app.core.config import settings
        from app.services.accounts.broker_api_gate import is_broker_api_paused

        monkeypatch.setattr(settings, "kiwoom_sync_enabled", enabled)
        assert is_broker_api_paused(make_account(data_source=data_source)) is expected


class TestSyncSnapshotConsistency:
    """plans/109 B2·B3 — 오늘 스냅샷이 현재 잔고와 어긋나지 않게 한다."""

    @staticmethod
    async def _sync(account, balance, mock_db):
        from app.services.accounts.asset_service import sync_account

        provider = AsyncMock()
        provider.sync = AsyncMock(return_value=balance)
        upsert = AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))
        sync_positions = AsyncMock()
        with (
            patch("app.services.accounts.asset_service.get_provider", return_value=provider),
            patch("app.services.accounts.asset_service.upsert_snapshot", new=upsert),
            patch("app.services.accounts.asset_service.sync_snapshot_positions", new=sync_positions),
            patch("app.services.accounts.asset_service.invalidate_asset_account_caches", new=AsyncMock()),
            patch("app.services.accounts.asset_service.broker_sync_duration"),
        ):
            await sync_account(account, mock_db, cache=MagicMock())
        return upsert, sync_positions

    @pytest.mark.asyncio
    async def test_full_sell_clears_todays_snapshot_positions(self, mock_db, override_settings, make_account):
        from app.providers.base import BalanceResult

        account = make_account(data_source="KIS_API")
        _upsert, sync_positions = await self._sync(account, BalanceResult(total_value_krw=0.0, positions=[]), mock_db)

        sync_positions.assert_awaited_once()
        assert sync_positions.await_args.kwargs["positions"] == []

    @pytest.mark.asyncio
    async def test_unknown_usd_deposit_is_kept_and_stays_in_snapshot_total(
        self, mock_db, override_settings, make_account
    ):
        from app.providers.base import BalanceResult

        account = make_account(data_source="KIS_API")
        account.deposit_usd = 100.0
        balance = BalanceResult(
            total_value_krw=1_000_000.0, positions=[], deposit_foreign=None, overseas_known=True, usd_krw_rate=1400.0
        )
        upsert, _sync_positions = await self._sync(account, balance, mock_db)

        assert account.deposit_usd == 100.0
        assert upsert.await_args.kwargs["amount_krw"] == 1_140_000.0

    @pytest.mark.asyncio
    async def test_manual_usd_deposit_is_not_added_twice(self, mock_db, override_settings, make_account):
        """수기 provider 합계엔 달러 예수금이 이미 들어 있다 — deposit_foreign=None이어도 다시 더하지 않는다."""
        from app.providers.base import BalanceResult

        account = make_account(data_source="MANUAL")
        account.deposit_usd = 100.0
        balance = BalanceResult(
            total_value_krw=1_140_000.0,
            positions=[],
            deposit_foreign=None,
            overseas_known=True,
            usd_deposit_in_total=True,
        )
        upsert, _sync_positions = await self._sync(account, balance, mock_db)

        assert account.deposit_usd == 100.0
        assert upsert.await_args.kwargs["amount_krw"] == 1_140_000.0

    @pytest.mark.asyncio
    async def test_usd_deposit_correction_follows_balance_flag_not_data_source(
        self, mock_db, override_settings, make_account
    ):
        """보정 여부는 provider 계약(usd_deposit_in_total)으로 정한다 — 계좌 출처로 막지 않는다(plans/135 B1)."""
        from app.providers.base import BalanceResult

        account = make_account(data_source="MANUAL")
        account.deposit_usd = 100.0
        balance = BalanceResult(
            total_value_krw=1_000_000.0, positions=[], deposit_foreign=None, overseas_known=True, usd_krw_rate=1400.0
        )
        upsert, _sync_positions = await self._sync(account, balance, mock_db)

        assert upsert.await_args.kwargs["amount_krw"] == 1_140_000.0
