"""증권사 입출금·배당 가져오기 — 기간·환산·실패 격리(plans/203). 대조·장부 SQL은 test_real_db_upserts."""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.providers.base import BrokerCashEvent
from app.services.accounts import transaction_import_service as svc


def _event(**kw) -> BrokerCashEvent:
    base = {"kind": "DEPOSIT", "day": date(2026, 12, 1), "amount": 100.0, "currency": "KRW", "broker_key": "k1"}
    base.update(kw)
    return BrokerCashEvent(**base)


class TestImportWindow:
    def test_disabled_or_missing_since_is_none(self, make_account):
        today = date(2026, 12, 8)
        assert svc.import_window(make_account(tx_import_enabled=False, tx_import_since=today), today) is None
        assert svc.import_window(make_account(tx_import_enabled=True, tx_import_since=None), today) is None

    def test_old_since_reads_only_overlap_days(self, make_account):
        today = date(2026, 12, 8)
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 1, 1))
        assert svc.import_window(account, today) == (today - timedelta(days=svc.OVERLAP_DAYS), today)

    def test_recent_since_starts_at_since(self, make_account):
        today = date(2026, 12, 8)
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 12, 5))
        assert svc.import_window(account, today) == (date(2026, 12, 5), today)


class TestAmountKrw:
    async def test_krw_passes_through(self):
        assert await svc._amount_krw(_event(amount=1234.567), None) == 1234.57

    async def test_usd_prefers_broker_rate(self):
        with patch.object(svc, "fetch_usd_krw_on", AsyncMock()) as fx:
            assert await svc._amount_krw(_event(currency="USD", amount=10, fx_rate=1400.0), None) == 14000.0
        fx.assert_not_awaited()

    async def test_usd_falls_back_to_close_rate(self):
        with patch.object(svc, "fetch_usd_krw_on", AsyncMock(return_value=(1350.0, date(2026, 11, 28)))):
            assert await svc._amount_krw(_event(currency="USD", amount=10), None) == 13500.0

    async def test_usd_without_any_rate_is_not_stored(self):
        with patch.object(svc, "fetch_usd_krw_on", AsyncMock(return_value=None)):
            assert await svc._amount_krw(_event(currency="USD", amount=10), None) is None


class TestApplySkips:
    async def test_events_before_since_or_future_are_ignored(self, make_account):
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 12, 5))
        db = MagicMock()
        db.execute = AsyncMock()
        with patch.object(svc, "today_kst", return_value=date(2026, 12, 8)):
            result, years = await svc.apply_cash_events(
                db, account, [_event(day=date(2026, 12, 4)), _event(day=date(2026, 12, 9))], None
            )
        assert (result.created, result.matched, years) == (0, 0, set())
        db.execute.assert_not_awaited()

    async def test_fx_unavailable_is_skipped_without_ledger(self, make_account):
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        db = MagicMock()
        db.execute = AsyncMock(return_value=MagicMock(scalars=lambda: MagicMock(all=lambda: [])))
        db.add = MagicMock()
        with (
            patch.object(svc, "today_kst", return_value=date(2026, 12, 8)),
            patch.object(svc, "fetch_usd_krw_on", AsyncMock(return_value=None)),
        ):
            result, _ = await svc.apply_cash_events(db, account, [_event(currency="USD")], None)
        assert result.skipped_fx == 1
        db.add.assert_not_called()  # 장부에 남기지 않아야 다음 동기화가 다시 시도한다


class TestImportAccount:
    async def test_unsupported_broker_is_not_called(self, make_account):
        account = make_account(data_source="KIS_API", tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        provider = MagicMock()
        provider.fetch_cash_events = AsyncMock()
        assert await svc.import_account_cash_events(account, provider, MagicMock(), None) is None
        provider.fetch_cash_events.assert_not_awaited()

    async def test_apply_failure_rolls_back_and_raises(self, make_account):
        account = make_account(data_source="KIWOOM_API", tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        provider = MagicMock()
        provider.fetch_cash_events = AsyncMock(return_value=[_event()])
        db = MagicMock()
        db.rollback = AsyncMock()
        db.commit = AsyncMock()
        with (
            patch.object(svc, "apply_cash_events", AsyncMock(side_effect=RuntimeError("boom"))),
            pytest.raises(RuntimeError),
        ):
            await svc.import_account_cash_events(account, provider, db, None)
        db.rollback.assert_awaited_once()
        db.commit.assert_not_awaited()


async def test_sync_swallows_import_failure(make_account):
    """가져오기 실패가 잔고 동기화를 실패로 만들지 않는다 — Sentry에만 남긴다."""
    from app.services.accounts import asset_service

    account = make_account(data_source="KIWOOM_API")
    with (
        patch.object(asset_service, "import_account_cash_events", AsyncMock(side_effect=RuntimeError("down"))),
        patch.object(asset_service, "report_handled_failure") as report,
    ):
        await asset_service._import_cash_events_safely(account, MagicMock(), MagicMock(), None)
    report.assert_called_once()
    assert report.call_args.args[0] == "broker_tx_import_failed"
