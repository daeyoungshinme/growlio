"""키움 거래내역 → 입출금·배당·이자 분류(plans/203). 행 모양은 실계좌 응답(2026-12-08) 기준."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from app.kiwoom import history
from app.kiwoom.client import KiwoomApiError


def _kr(**kw):
    row = {
        "trde_dt": "20261201",
        "trde_no": "0001",
        "trde_kind_nm": "입출금",
        "rmrk_nm": "",
        "io_tp": "",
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


def _us(**kw):
    row = {
        "deal_dt": "20261115",
        "deal_no": "0001",
        "deal_kind_nm": "입출금",
        "rmrk_nm": "",
        "deal_amt": "0",
        "exct_amt": "0",
        "fc_deal_amt": "0",
        "fc_exct_amt": "0",
        "crnc_code": "USD",
        "stk_cd": "",
        "stk_nm": "",
        "fc_entra": "100.00",
    }
    row.update(kw)
    return row


class TestClassify:
    @pytest.mark.parametrize(
        ("remark", "io_tp", "expected"),
        [
            ("이체입금(지급결제)", "1", "DEPOSIT"),
            ("이체출금", "2", "WITHDRAWAL"),
            ("수익분배금입금", "1", "DIVIDEND"),
            ("배당금(외화)입금", "1", "DIVIDEND"),
            ("예탁금이용료(이자)입금", "1", "INTEREST"),
            ("주식배당입고", "1", None),
            ("무상입고", "1", None),
        ],
    )
    def test_remark_and_io_tp(self, remark, io_tp, expected):
        assert history.classify(remark, io_tp) == expected

    def test_trade_kind_cash_flow_label_never_decides_direction(self):
        """거래종류명 "입출금"에 "출금"이 들어 있다 — 입금이 출금이 되던 실버그."""
        assert history.classify("이체입금", "1", "입금") == "DEPOSIT"
        assert history.classify("이체입금") == "DEPOSIT"


class TestDomesticRows:
    def test_deposit_and_withdrawal_by_io_tp(self):
        rows = [
            _kr(rmrk_nm="이체입금(지급결제)", io_tp="1", io_tp_nm="입금", trde_amt="500000", exct_amt="500,000"),
            _kr(rmrk_nm="이체출금", io_tp="2", io_tp_nm="출금", trde_amt="200000", exct_amt="200000", trde_no="2"),
        ]
        out = history.parse_domestic_rows(rows)
        assert [(r.kind, r.amount) for r in out] == [("DEPOSIT", 500_000.0), ("WITHDRAWAL", 200_000.0)]
        assert all(r.currency == "KRW" and r.ticker is None for r in out)

    def test_distribution_uses_settled_amount_and_strips_ticker_prefix(self):
        row = _kr(
            rmrk_nm="수익분배금입금",
            io_tp="1",
            trde_amt="10000",
            exct_amt="8460",
            stk_cd="A360200",
            stk_nm="ACE 미국S&P500",
        )
        out = history.parse_domestic_rows([row])
        assert [(r.kind, r.amount, r.ticker, r.ticker_name) for r in out] == [
            ("DIVIDEND", 8460.0, "360200", "ACE 미국S&P500")
        ]

    def test_interest_is_after_tax(self):
        row = _kr(rmrk_nm="예탁금이용료(이자)입금", io_tp="1", trde_amt="5217", exct_amt="4417")
        assert [(r.kind, r.amount) for r in history.parse_domestic_rows([row])] == [("INTEREST", 4417.0)]

    def test_trades_stock_dividend_usd_and_zero_rows_are_skipped(self):
        rows = [
            _kr(trde_kind_nm="매매", rmrk_nm="장내매수", io_tp="2", io_tp_nm="매수", trde_amt="70000"),
            _kr(rmrk_nm="주식배당입고", io_tp="1", trde_amt="1"),
            _kr(rmrk_nm="배당금(외화)입금", io_tp="1", crnc_cd="USD", fc_exct_amt="5"),
            _kr(rmrk_nm="이체입금", io_tp="1", exct_amt="0", trde_amt="0"),
        ]
        assert history.parse_domestic_rows(rows) == []

    def test_same_day_same_amount_rows_get_different_keys(self):
        a = _kr(rmrk_nm="이체입금", io_tp="1", exct_amt="100000", trde_no="1", entra_remn="200000")
        b = _kr(rmrk_nm="이체입금", io_tp="1", exct_amt="100000", trde_no="2", entra_remn="300000")
        assert len({r.broker_key for r in history.parse_domestic_rows([a, b])}) == 2


class TestOverseasRows:
    def test_dividend_is_after_tax_usd_from_fc_fields(self):
        row = _us(
            rmrk_nm="배당금(외화)입금",
            fc_deal_amt="12.50",
            fc_exct_amt="10.63",
            stk_cd="VOO",
            stk_nm="VANGUARD S&P 500 ETF",
        )
        out = history.parse_overseas_rows([row])
        assert [(r.kind, r.amount, r.currency, r.ticker) for r in out] == [("DIVIDEND", 10.63, "USD", "VOO")]

    def test_falls_back_to_gross_when_net_missing(self):
        row = _us(rmrk_nm="배당금(외화)입금", fc_deal_amt="3.20", stk_cd="QQQ")
        assert [r.amount for r in history.parse_overseas_rows([row])] == [3.2]

    def test_deposit_withdrawal_and_unknown_rows(self):
        rows = [
            _us(rmrk_nm="외화이체입금", fc_exct_amt="100"),
            _us(rmrk_nm="외화이체출금", fc_exct_amt="50", deal_no="2"),
            _us(rmrk_nm="환전매수", fc_exct_amt="100", deal_no="3"),
        ]
        assert [r.kind for r in history.parse_overseas_rows(rows)] == ["DEPOSIT", "WITHDRAWAL"]


def test_chunks_split_long_ranges():
    chunks = history._chunks(date(2026, 1, 1), date(2026, 3, 5))
    assert chunks[0] == (date(2026, 1, 1), date(2026, 1, 31))
    assert chunks[-1][1] == date(2026, 3, 5)
    assert all(a <= b for a, b in chunks)


async def test_get_cash_rows_queries_cash_flow_only_with_required_us_param():
    deposit = _kr(rmrk_nm="이체입금", io_tp="1", exct_amt="1000")
    dividend = _us(rmrk_nm="배당금(외화)입금", fc_exct_amt="1.5", stk_cd="SPY")
    bodies: list[tuple[str, dict]] = []

    async def _pages(path, *, is_mock, headers, body, list_key):
        bodies.append((path, body))
        return {}, [deposit, deposit] if path == "/api/dostk/acnt" else [dividend]

    with patch.object(history, "_fetch_list_pages", side_effect=_pages):
        out = await history.get_cash_rows("tok", date(2026, 12, 1), date(2026, 12, 8), is_mock=False)
    assert sorted(r.kind for r in out) == ["DEPOSIT", "DIVIDEND"]  # 같은 키는 한 건
    assert [p for p, _ in bodies] == ["/api/dostk/acnt", "/api/us/acnt"]
    assert all(b["tp"] == "1" for _, b in bodies)
    assert bodies[1][1]["krw_repl_skip_yn"] == "N"


async def test_no_data_error_is_empty_list():
    pages = AsyncMock(side_effect=KiwoomApiError("20", "[2000](501724:조회자료가 없습니다)"))
    with patch.object(history, "_fetch_list_pages", pages):
        assert await history.get_cash_rows("tok", date(2026, 12, 1), date(2026, 12, 8), is_mock=False) == []


async def test_other_errors_are_raised():
    pages = AsyncMock(side_effect=KiwoomApiError("1", "권한 없음"))
    with patch.object(history, "_fetch_list_pages", pages), pytest.raises(KiwoomApiError):
        await history.get_cash_rows("tok", date(2026, 12, 1), date(2026, 12, 8), is_mock=False)


async def test_get_cash_rows_mock_account_skips_us_queries():
    pages = AsyncMock(return_value=({}, []))
    with patch.object(history, "_fetch_list_pages", pages):
        await history.get_cash_rows("tok", date(2026, 12, 1), date(2026, 12, 8), is_mock=True)
    assert pages.call_count == 1
