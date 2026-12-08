"""키움 거래내역 → 입출금·배당·이자 분류(plans/203)."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

from app.kiwoom import history


def _kr(**kw):
    row = {
        "trde_dt": "20261201",
        "trde_kind_nm": "",
        "rmrk_nm": "",
        "io_tp_nm": "",
        "trde_amt": "0",
        "exct_amt": "0",
        "entra_remn": "1000000",
        "stk_cd": "",
        "stk_nm": "",
        "crnc_cd": "KRW",
    }
    row.update(kw)
    return row


class TestDomesticRows:
    def test_deposit_and_withdrawal_from_cash_flow_query(self):
        rows = [
            _kr(rmrk_nm="이체입금", io_tp_nm="입금", trde_amt="500,000", entra_remn="1500000"),
            _kr(rmrk_nm="이체출금", io_tp_nm="출금", trde_amt="200000", entra_remn="1300000"),
        ]
        out = history.parse_domestic_rows(rows, cash_flow_only=True)
        assert [(r.kind, r.amount) for r in out] == [("DEPOSIT", 500_000.0), ("WITHDRAWAL", 200_000.0)]
        assert all(r.currency == "KRW" and r.ticker is None for r in out)

    def test_dividend_uses_settled_amount_and_strips_ticker_prefix(self):
        row = _kr(
            trde_kind_nm="배당금입금",
            io_tp_nm="입금",
            trde_amt="10000",
            exct_amt="8460",
            stk_cd="A005930",
            stk_nm="삼성전자",
        )
        out = history.parse_domestic_rows([row], cash_flow_only=False)
        assert len(out) == 1
        assert (out[0].kind, out[0].amount, out[0].ticker, out[0].ticker_name) == (
            "DIVIDEND",
            8460.0,
            "005930",
            "삼성전자",
        )

    def test_cash_flow_query_drops_dividend_and_all_query_drops_deposit(self):
        dividend = _kr(rmrk_nm="ETF분배금입금", io_tp_nm="입금", trde_amt="3000")
        deposit = _kr(rmrk_nm="이체입금", io_tp_nm="입금", trde_amt="3000", entra_remn="9")
        assert [r.kind for r in history.parse_domestic_rows([dividend, deposit], cash_flow_only=True)] == ["DEPOSIT"]
        assert [r.kind for r in history.parse_domestic_rows([dividend, deposit], cash_flow_only=False)] == ["DIVIDEND"]

    def test_interest_trades_stock_dividend_and_foreign_rows_are_skipped(self):
        rows = [
            _kr(rmrk_nm="예탁금이용료", io_tp_nm="입금", trde_amt="120"),
            _kr(trde_kind_nm="매수", trde_amt="70000"),
            _kr(rmrk_nm="주식배당입고", trde_amt="1"),
            _kr(rmrk_nm="배당금입금", trde_amt="5", crnc_cd="USD"),
            _kr(rmrk_nm="배당금입금", trde_amt="0"),
        ]
        out = history.parse_domestic_rows(rows, cash_flow_only=False)
        assert [r.kind for r in out] == ["INTEREST"]

    def test_same_day_same_amount_rows_get_different_keys(self):
        a = _kr(rmrk_nm="이체입금", io_tp_nm="입금", trde_amt="100000", entra_remn="200000")
        b = _kr(rmrk_nm="이체입금", io_tp_nm="입금", trde_amt="100000", entra_remn="300000")
        keys = {r.broker_key for r in history.parse_domestic_rows([a, b], cash_flow_only=True)}
        assert len(keys) == 2


class TestOverseasRows:
    def test_dividend_query_rows_are_dividends_in_usd(self):
        row = {"deal_dt": "20261115", "deal_kind_nm": "배당금입금", "deal_amt": "12.50", "exct_amt": "10.63"}
        row |= {"stk_cd": "SCHD", "stk_nm": "SCHWAB US DIVIDEND", "entra_remn": "100.00"}
        out = history.parse_overseas_rows([row], dividend=True)
        assert (out[0].kind, out[0].amount, out[0].currency, out[0].ticker) == ("DIVIDEND", 10.63, "USD", "SCHD")

    def test_cash_flow_query_keeps_only_deposits_and_withdrawals(self):
        rows = [
            {"deal_dt": "20261115", "deal_kind_nm": "외화입금", "deal_amt": "100"},
            {"deal_dt": "20261115", "deal_kind_nm": "환전매수", "deal_amt": "100"},
        ]
        assert [r.kind for r in history.parse_overseas_rows(rows, dividend=False)] == ["DEPOSIT"]


def test_chunks_split_long_ranges():
    chunks = history._chunks(date(2026, 1, 1), date(2026, 3, 5))
    assert chunks[0] == (date(2026, 1, 1), date(2026, 1, 31))
    assert chunks[-1][1] == date(2026, 3, 5)
    assert all(a <= b for a, b in chunks)


async def test_get_cash_rows_merges_queries_without_duplicates():
    deposit = _kr(rmrk_nm="이체입금", io_tp_nm="입금", trde_amt="1000")
    dividend = _kr(rmrk_nm="배당금입금", io_tp_nm="입금", trde_amt="50", stk_cd="005930")

    async def _pages(path, *, is_mock, headers, body, list_key):
        if path == "/api/dostk/acnt":
            # tp=0(전체)에도 입금 행이 같이 온다 — 같은 키라 한 건만 남아야 한다
            return {}, [deposit] if body["tp"] == "1" else [deposit, dividend]
        return {}, []

    with patch.object(history, "_fetch_list_pages", side_effect=_pages) as pages:
        out = await history.get_cash_rows("tok", date(2026, 12, 1), date(2026, 12, 8), is_mock=False)
    assert sorted(r.kind for r in out) == ["DEPOSIT", "DIVIDEND"]
    assert pages.call_count == 4  # 국내 2 + 미국 2


async def test_get_cash_rows_mock_account_skips_us_queries():
    pages = AsyncMock(return_value=({}, []))
    with patch.object(history, "_fetch_list_pages", pages):
        await history.get_cash_rows("tok", date(2026, 12, 1), date(2026, 12, 8), is_mock=True)
    assert pages.call_count == 2
