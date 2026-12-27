"""증권사 입출금·배당 가져오기 — 기간·환산·실패 격리(plans/203). 대조·장부 SQL은 test_real_db_upserts."""

from __future__ import annotations

from datetime import date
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

    def test_old_since_reads_from_month_start_of_overlap(self, make_account):
        """월별 이자 합계가 그 달 전체가 되도록 겹침 시작일이 속한 달의 1일부터."""
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 1, 1))
        assert svc.import_window(account, date(2026, 12, 20)) == (date(2026, 12, 1), date(2026, 12, 20))
        assert svc.import_window(account, date(2026, 12, 8)) == (date(2026, 11, 1), date(2026, 12, 8))

    def test_recent_since_starts_at_since(self, make_account):
        today = date(2026, 12, 8)
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 12, 5))
        assert svc.import_window(account, today) == (date(2026, 12, 5), today)


class TestBackfillWindow:
    def test_first_step_runs_from_since_to_end_of_next_month(self):
        assert svc.backfill_window(date(2026, 9, 17), None, date(2026, 12, 1)) == (
            date(2026, 9, 17),
            date(2026, 10, 31),
        )

    def test_cursor_continues_and_stops_before_recent_window(self):
        assert svc.backfill_window(date(2026, 9, 17), date(2026, 11, 1), date(2026, 12, 1)) == (
            date(2026, 11, 1),
            date(2026, 11, 30),
        )
        assert svc.backfill_window(date(2026, 9, 17), date(2026, 12, 1), date(2026, 12, 1)) is None

    def test_recent_since_needs_no_backfill(self):
        assert svc.backfill_window(date(2026, 12, 5), None, date(2026, 12, 5)) is None

    def test_year_boundary(self):
        assert svc.backfill_window(date(2025, 12, 10), None, date(2026, 12, 1)) == (
            date(2025, 12, 10),
            date(2026, 1, 31),
        )

    def test_cursor_key_changes_with_since(self, make_account):
        a = make_account(tx_import_since=date(2026, 9, 1))
        b = make_account(account_id=a.id, tx_import_since=date(2026, 10, 1))
        assert svc.backfill_cursor_key(a) != svc.backfill_cursor_key(b)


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


class TestMonthlyInterest:
    async def test_month_with_unconvertible_usd_is_deferred_whole(self, make_account):
        """한 건이라도 환율이 없으면 그 달은 통째로 미룬다 — 모자란 합계를 저장하지 않게."""
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        events = [
            _event(kind="INTEREST", currency="USD", amount=1.0, fx_rate=1400.0, broker_key="a"),
            _event(kind="INTEREST", currency="USD", amount=1.0, day=date(2026, 12, 2), broker_key="b"),
        ]
        db = MagicMock()
        db.scalar = AsyncMock()
        db.add = MagicMock()
        with (
            patch.object(svc, "today_kst", return_value=date(2026, 12, 8)),
            patch.object(svc, "fetch_usd_krw_on", AsyncMock(return_value=None)),
        ):
            result, years = await svc.apply_cash_events(db, account, events, None)
        assert (result.skipped_fx, result.created, years) == (1, 0, set())
        db.add.assert_not_called()

    async def test_creates_one_row_per_month_and_currency(self, make_account):
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 11, 1))
        events = [
            _event(kind="INTEREST", amount=5017.0, day=date(2026, 11, 28), broker_key="a"),
            _event(kind="INTEREST", amount=1000.0, day=date(2026, 12, 1), broker_key="b"),
            _event(kind="INTEREST", amount=2000.0, day=date(2026, 12, 2), broker_key="c"),
            _event(kind="INTEREST", currency="USD", amount=0.91, fx_rate=1342.0, day=date(2026, 12, 2), broker_key="d"),
        ]
        db = MagicMock()
        db.scalar = AsyncMock(return_value=None)  # 장부 없음
        db.flush = AsyncMock()
        added: list = []
        db.add = added.append
        with patch.object(svc, "today_kst", return_value=date(2026, 12, 8)):
            result, years = await svc.apply_cash_events(db, account, events, None)
        txs = [a for a in added if a.__class__.__name__ == "Transaction"]
        assert sorted((t.transaction_date, t.amount) for t in txs) == [
            (date(2026, 11, 28), 5017.0),
            (date(2026, 12, 2), 1221.22),
            (date(2026, 12, 2), 3000.0),
        ]
        assert (result.created, years) == (3, {2026})
        # 달러 이자는 원래 달러 합계도 남긴다 — 화면이 달러로 보인다(plans/265)
        assert sorted((t.amount, t.amount_usd) for t in txs if t.transaction_date == date(2026, 12, 2)) == [
            (1221.22, 0.91),
            (3000.0, None),
        ]
        ledgers = sorted(a.broker_key for a in added if a.__class__.__name__ == "BrokerTransactionImport")
        assert ledgers == ["interest-month:2026-11:KRW", "interest-month:2026-12:KRW", "interest-month:2026-12:USD"]


class TestAmountUsd:
    async def test_usd_dividend_keeps_original_amount_and_krw_does_not(self, make_account):
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        db = MagicMock()
        db.execute = AsyncMock(return_value=MagicMock(scalars=lambda: MagicMock(all=lambda: [])))
        db.flush = AsyncMock()
        added: list = []
        db.add = added.append
        events = [
            _event(kind="DIVIDEND", currency="USD", amount=12.34, fx_rate=1400.0, ticker="SCHD", broker_key="a"),
            _event(kind="DEPOSIT", amount=50000.0, broker_key="b"),
        ]
        with (
            patch.object(svc, "today_kst", return_value=date(2026, 12, 8)),
            patch.object(svc, "resolve_dividend_ticker", AsyncMock(return_value=("SCHD", "SCHD"))),
            patch.object(svc, "_find_match", AsyncMock(return_value=None)),
        ):
            result, _ = await svc.apply_cash_events(db, account, events, None)
        txs = {t.transaction_type: t for t in added if t.__class__.__name__ == "Transaction"}
        assert result.created == 2
        assert (txs["DIVIDEND"].amount, txs["DIVIDEND"].amount_usd) == (17276.0, 12.34)
        assert txs["DEPOSIT"].amount_usd is None

    async def test_second_same_day_usd_dividend_adds_to_both_amounts(self, make_account):
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        db = MagicMock()
        db.execute = AsyncMock(return_value=MagicMock(scalars=lambda: MagicMock(all=lambda: [])))
        db.flush = AsyncMock()
        db.add = MagicMock()
        first = MagicMock(source="BROKER", amount=14000.0, amount_usd=10.0, transaction_date=date(2026, 12, 3))
        event = _event(kind="DIVIDEND", currency="USD", amount=2.5, fx_rate=1400.0, ticker="SCHD", broker_key="b")
        with (
            patch.object(svc, "today_kst", return_value=date(2026, 12, 8)),
            patch.object(svc, "resolve_dividend_ticker", AsyncMock(return_value=("SCHD", "SCHD"))),
            patch.object(svc, "_find_match", AsyncMock(return_value=first)),
        ):
            await svc.apply_cash_events(db, account, [event], None)
        assert (first.amount, first.amount_usd) == (17500.0, 12.5)

    async def test_krw_dividend_added_to_usd_row_clears_usd_amount(self, make_account):
        """plans/269 A3 — 원화 배당이 달러 행에 더해지면 달러 금액은 합계 일부만 가리킨다 → 지운다."""
        account = make_account(tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        db = MagicMock()
        db.execute = AsyncMock(return_value=MagicMock(scalars=lambda: MagicMock(all=lambda: [])))
        db.flush = AsyncMock()
        db.add = MagicMock()
        first = MagicMock(source="BROKER", amount=14000.0, amount_usd=10.0, transaction_date=date(2026, 12, 3))
        event = _event(kind="DIVIDEND", currency="KRW", amount=3000.0, fx_rate=1.0, ticker="SCHD", broker_key="c")
        with (
            patch.object(svc, "today_kst", return_value=date(2026, 12, 8)),
            patch.object(svc, "resolve_dividend_ticker", AsyncMock(return_value=("SCHD", "SCHD"))),
            patch.object(svc, "_find_match", AsyncMock(return_value=first)),
        ):
            await svc.apply_cash_events(db, account, [event], None)
        assert (first.amount, first.amount_usd) == (17000.0, None)


class TestImportAccount:
    async def test_unsupported_broker_is_not_called(self, make_account):
        account = make_account(data_source="TOSS_API", tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        provider = MagicMock()
        provider.fetch_cash_events = AsyncMock()
        assert await svc.import_account_cash_events(account, provider, MagicMock(), None) is None
        provider.fetch_cash_events.assert_not_awaited()

    async def test_backfills_two_months_and_saves_cursor(self, make_account):
        account = make_account(data_source="MERITZ_API", tx_import_enabled=True, tx_import_since=date(2026, 9, 17))
        provider = MagicMock()
        provider.fetch_cash_events = AsyncMock(return_value=[])
        db = MagicMock()
        db.commit = AsyncMock()
        with (
            patch.object(svc, "today_kst", return_value=date(2026, 12, 20)),
            patch.object(svc, "get_durable", AsyncMock(return_value=None)),
            patch.object(svc, "set_durable", AsyncMock()) as set_cursor,
            patch.object(svc, "release_read_connection", AsyncMock()),
        ):
            await svc.import_account_cash_events(account, provider, db, None)
        windows = [c.args[3:] for c in provider.fetch_cash_events.await_args_list]
        assert windows == [(date(2026, 12, 1), date(2026, 12, 20)), (date(2026, 9, 17), date(2026, 10, 31))]
        assert set_cursor.await_args.args[1:] == (svc.backfill_cursor_key(account), "2026-11-01")
        db.commit.assert_awaited_once()

    async def test_apply_failure_rolls_back_and_raises(self, make_account):
        account = make_account(data_source="KIWOOM_API", tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        provider = MagicMock()
        provider.fetch_cash_events = AsyncMock(return_value=[_event()])
        db = MagicMock()
        db.rollback = AsyncMock()
        db.commit = AsyncMock()
        with (
            patch.object(svc, "apply_cash_events", AsyncMock(side_effect=RuntimeError("boom"))),
            patch.object(svc, "get_durable", AsyncMock(return_value=None)),
            patch.object(svc, "release_read_connection", AsyncMock()),
            pytest.raises(RuntimeError),
        ):
            await svc.import_account_cash_events(account, provider, db, None)
        db.rollback.assert_awaited_once()
        db.commit.assert_not_awaited()

    @pytest.mark.parametrize("dividends_changed", [True, False])
    async def test_invalidation_keeps_dividend_caches_unless_dividends_changed(self, make_account, dividends_changed):
        """이자·입출금만 바뀐 가져오기는 종목별 배당 캐시를 남긴다(plans/213 A3)."""
        account = make_account(data_source="KIWOOM_API", tx_import_enabled=True, tx_import_since=date(2026, 12, 1))
        provider = MagicMock()
        provider.fetch_cash_events = AsyncMock(return_value=[_event()])
        db = MagicMock()
        db.commit = AsyncMock()
        result = svc.ImportResult(updated=1, dividends_changed=dividends_changed)
        with (
            patch.object(svc, "today_kst", return_value=date(2026, 12, 8)),
            patch.object(svc, "apply_cash_events", AsyncMock(return_value=(result, {2026}))),
            patch.object(svc, "get_durable", AsyncMock(return_value=None)),
            patch.object(svc, "release_read_connection", AsyncMock()),
            patch.object(svc, "invalidate_transaction_caches", AsyncMock()) as invalidate,
        ):
            await svc.import_account_cash_events(account, provider, db, None)
        assert invalidate.await_args.args[2:] == (2026,)
        assert invalidate.await_args.kwargs == {"dividends_changed": dividends_changed}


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


class TestFindMatch:
    """대조 규칙의 분기(plans/212 D7) — SQL 자체는 test_real_db_upserts(실 DB)가 본다."""

    async def test_dividend_same_day_row_wins_without_window_query(self, mock_db, make_account):
        same_day = MagicMock()
        mock_db.scalar = AsyncMock(return_value=same_day)

        found = await svc._find_match(mock_db, make_account(), "DIVIDEND", 1000.0, date(2026, 12, 1), "005930")

        assert found is same_day
        assert mock_db.scalar.await_count == 1

    async def test_dividend_without_same_day_falls_back_to_manual_window(self, mock_db, make_account):
        manual = MagicMock()
        mock_db.scalar = AsyncMock(side_effect=[None, manual])

        found = await svc._find_match(mock_db, make_account(), "DIVIDEND", 1000.0, date(2026, 12, 1), "005930")

        assert found is manual
        window_stmt = str(mock_db.scalar.await_args_list[1].args[0])
        assert "transactions.source" in window_stmt
        assert "broker_transaction_imports" in window_stmt  # 이미 연결된 행 제외

    async def test_deposit_skips_same_day_lookup(self, mock_db, make_account):
        mock_db.scalar = AsyncMock(return_value=None)

        assert await svc._find_match(mock_db, make_account(), "DEPOSIT", 1000.0, date(2026, 12, 1), None) is None
        assert mock_db.scalar.await_count == 1


class TestCancel:
    async def test_missing_original_deletes_nothing(self, mock_db, make_account):
        mock_db.scalar = AsyncMock(return_value=None)

        year = await svc._cancel(mock_db, make_account(), _event(is_cancellation=True), 100.0)

        assert year is None
        mock_db.delete.assert_not_awaited()

    async def test_deletes_row_and_marks_ledger_deleted(self, mock_db, make_account):
        row = MagicMock(transaction_date=date(2025, 12, 30))
        ledger = MagicMock(status=svc.STATUS_IMPORTED, transaction_id=row.id)
        mock_db.scalar = AsyncMock(side_effect=[row, ledger])

        year = await svc._cancel(mock_db, make_account(), _event(is_cancellation=True), 100.0)

        assert year == 2025
        assert ledger.status == svc.STATUS_DELETED
        assert ledger.transaction_id is None
        mock_db.delete.assert_awaited_once_with(row)

    async def test_row_without_ledger_is_still_deleted(self, mock_db, make_account):
        row = MagicMock(transaction_date=date(2026, 1, 2))
        mock_db.scalar = AsyncMock(side_effect=[row, None])

        assert await svc._cancel(mock_db, make_account(), _event(is_cancellation=True), 100.0) == 2026
        mock_db.delete.assert_awaited_once_with(row)

    async def test_merged_dividend_cancel_subtracts_only_that_part(self, mock_db, make_account):
        """plans/273 — 합친 배당 행에서 한 줄만 취소되면 그 금액만 빼고, MATCHED 장부 하나를 지운다."""
        row = MagicMock(amount=17500.0, amount_usd=12.5, transaction_date=date(2026, 12, 3))
        matched = MagicMock(status=svc.STATUS_MATCHED, transaction_id=row.id)
        # 정확히 맞는 IMPORTED 행 없음 → 합친 행 → 그 행의 MATCHED 장부
        mock_db.scalar = AsyncMock(side_effect=[None, row, matched])
        event = _event(kind="DIVIDEND", currency="USD", amount=2.5, ticker="SCHD", is_cancellation=True)

        with patch.object(svc, "resolve_dividend_ticker", AsyncMock(return_value=("SCHD", "SCHD"))):
            year = await svc._cancel(mock_db, make_account(), event, 3500.0)

        assert year == 2026
        assert (row.amount, row.amount_usd) == (14000.0, 10.0)
        assert matched.status == svc.STATUS_DELETED
        assert matched.transaction_id is None
        mock_db.delete.assert_not_awaited()
        merged_stmt = str(mock_db.scalar.await_args_list[1].args[0])
        assert "transactions.ticker" in merged_stmt
        assert "broker_transaction_imports.status" in merged_stmt

    async def test_merged_lookup_only_for_dividends(self, mock_db, make_account):
        mock_db.scalar = AsyncMock(return_value=None)

        assert await svc._cancel(mock_db, make_account(), _event(is_cancellation=True), 100.0) is None
        assert mock_db.scalar.await_count == 1

    async def test_no_merged_row_deletes_nothing(self, mock_db, make_account):
        mock_db.scalar = AsyncMock(side_effect=[None, None])
        event = _event(kind="DIVIDEND", ticker="SCHD", is_cancellation=True)

        with patch.object(svc, "resolve_dividend_ticker", AsyncMock(return_value=("SCHD", "SCHD"))):
            assert await svc._cancel(mock_db, make_account(), event, 100.0) is None
        mock_db.delete.assert_not_awaited()

    async def test_dividend_cancel_without_ticker_skips_merged_lookup(self, mock_db, make_account):
        """plans/274 A1 — 종목 없는 취소는 합친 행의 한 줄일 수 없다. 다른 종목 합계에서 빼지 않는다."""
        mock_db.scalar = AsyncMock(return_value=None)
        event = _event(kind="DIVIDEND", ticker=None, is_cancellation=True)

        with patch.object(svc, "resolve_dividend_ticker", AsyncMock(return_value=(None, None))):
            assert await svc._cancel(mock_db, make_account(), event, 100.0) is None
        assert mock_db.scalar.await_count == 1
        mock_db.delete.assert_not_awaited()
        assert "transactions.ticker IS NULL" in str(mock_db.scalar.await_args_list[0].args[0])

    async def test_dividend_cancel_matches_only_same_ticker(self, mock_db, make_account):
        """plans/275 A1 — 같은 날 다른 종목 배당이 취소액과 같아도 그 행을 지우지 않는다."""
        mock_db.scalar = AsyncMock(side_effect=[None, None])
        event = _event(kind="DIVIDEND", ticker="SCHD", is_cancellation=True)

        with patch.object(svc, "resolve_dividend_ticker", AsyncMock(return_value=("SCHD", "SCHD"))):
            await svc._cancel(mock_db, make_account(), event, 100.0)

        first_stmt = mock_db.scalar.await_args_list[0].args[0]
        assert "transactions.ticker = " in str(first_stmt)
        assert "SCHD" in first_stmt.compile().params.values()

    async def test_deposit_cancel_has_no_ticker_condition(self, mock_db, make_account):
        mock_db.scalar = AsyncMock(return_value=None)

        with patch.object(svc, "resolve_dividend_ticker", AsyncMock()) as resolve:
            await svc._cancel(mock_db, make_account(), _event(is_cancellation=True), 100.0)

        resolve.assert_not_awaited()
        sql = str(mock_db.scalar.await_args_list[0].args[0])
        assert "transactions.ticker =" not in sql
        assert "transactions.ticker IS NULL" not in sql


class TestForgetDeletedTransaction:
    async def test_marks_every_linked_ledger_row_deleted(self, mock_db):
        rows = [MagicMock(status=svc.STATUS_IMPORTED), MagicMock(status=svc.STATUS_MATCHED)]
        mock_db.execute.return_value.scalars.return_value.all.return_value = rows

        await svc.forget_deleted_transaction(mock_db, MagicMock())

        assert all(r.status == svc.STATUS_DELETED and r.transaction_id is None for r in rows)
        mock_db.commit.assert_not_awaited()  # 커밋은 호출부
