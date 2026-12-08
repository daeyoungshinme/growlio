"""메리츠 거래내역 → 입출금·배당·이자 분류(plans/203). 행 모양은 실계좌 응답(2026-12-08) 기준."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from app.meritz import history
from app.meritz.client import MeritzApiError


def _row(**kw):
    row = {
        "tr_date": "20261201",
        "tran_srno": 1,
        "rcpy_srno": 0,
        "smcd": "",
        "smcd_name": "",
        "io_cls_code": "1",
        "tr_type_code": "01",
        "iscd": "",
        "kor_isnm": "",
        "tr_amt": 0,
        "frcr_tr_amt": "0.000",
        "if_fee_excl_amt": "0",
        "cncl_yn": "N",
        "cnft_acnm": "은행/계좌번호/이름",
    }
    row.update(kw)
    return row


class TestClassify:
    @pytest.mark.parametrize(
        ("name", "io", "expected"),
        [
            ("전자계좌입금", "1", "DEPOSIT"),
            ("전자계좌출금", "2", "WITHDRAWAL"),
            ("외화이체출금", "2", "WITHDRAWAL"),
            ("배당금", "1", "DIVIDEND"),
            ("예탁금이용료", "1", "INTEREST"),
            ("외화예탁금이용료", "1", "INTEREST"),
            ("해외주식 매수", "2", None),
            ("환전외화매수(자체)", "2", None),
            ("슈퍼365-RP매도", "1", None),
            ("슈퍼365-USDRP매수", "2", None),
        ],
    )
    def test_names(self, name, io, expected):
        assert history.classify(name, io) == expected


class TestParseRows:
    def test_krw_deposit_and_withdrawal(self):
        rows = [
            _row(smcd_name="전자계좌입금", tr_amt=9_000_000, rcpy_srno=1),
            _row(smcd_name="전자계좌입금", tr_amt=9_000_000, rcpy_srno=2, tran_srno=2),
            _row(smcd_name="전자계좌출금", io_cls_code="2", tr_amt=500_000, tran_srno=3),
        ]
        out = history.parse_rows(rows)
        assert [(r.kind, r.amount, r.currency) for r in out] == [
            ("DEPOSIT", 9_000_000.0, "KRW"),
            ("DEPOSIT", 9_000_000.0, "KRW"),
            ("WITHDRAWAL", 500_000.0, "KRW"),
        ]
        assert len({r.broker_key for r in out}) == 3  # 같은 날 같은 금액도 다른 거래

    def test_krw_interest_is_after_tax(self):
        out = history.parse_rows([_row(smcd_name="예탁금이용료", tr_amt=5917, if_fee_excl_amt="900")])
        assert [(r.kind, r.amount, r.currency) for r in out] == [("INTEREST", 5017.0, "KRW")]

    def test_usd_dividend_after_tax_with_broker_rate(self):
        row = _row(
            smcd_name="배당금",
            iscd="SCHD.AX",
            kor_isnm="SCHWAB US DIVIDEND EQUITY",
            tr_amt=2176,
            frcr_tr_amt="1.600",
            if_fee_excl_amt="0.24",
        )
        [r] = history.parse_rows([row])
        assert (r.kind, r.amount, r.currency, r.fx_rate, r.ticker) == ("DIVIDEND", 1.36, "USD", 1360.0, "SCHD")

    def test_usd_withdrawal_keeps_gross(self):
        row = _row(smcd_name="외화이체출금", io_cls_code="2", iscd="USD", tr_amt=13_823_355, frcr_tr_amt="10286.000")
        [r] = history.parse_rows([row])
        assert (r.kind, r.amount, r.currency, r.ticker) == ("WITHDRAWAL", 10286.0, "USD", None)
        assert r.fx_rate == pytest.approx(1343.9, abs=0.1)

    def test_domestic_dividend_ticker(self):
        [r] = history.parse_rows([_row(smcd_name="배당금", iscd="A005930", kor_isnm="삼성전자", tr_amt=1000)])
        assert (r.ticker, r.ticker_name) == ("005930", "삼성전자")

    def test_cancelled_row_is_cancellation_with_its_own_key(self):
        base = history.parse_rows([_row(smcd_name="전자계좌입금", tr_amt=100)])[0]
        cancel = history.parse_rows([_row(smcd_name="전자계좌입금", tr_amt=100, cncl_yn="Y")])[0]
        assert cancel.is_cancellation
        assert not base.is_cancellation
        assert cancel.broker_key != base.broker_key


def test_chunks_are_a_week():
    chunks = history._chunks(date(2026, 12, 1), date(2026, 12, 20))
    assert chunks == [
        (date(2026, 12, 1), date(2026, 12, 7)),
        (date(2026, 12, 8), date(2026, 12, 14)),
        (date(2026, 12, 15), date(2026, 12, 20)),
    ]


async def test_get_cash_rows_queries_each_chunk_and_skips_no_data():
    calls = []

    async def _pages(token, path, params, *, max_pages):
        calls.append(params)
        if params["from"] == "20261208":
            raise MeritzApiError("5820", "조회할 자료가 없습니다")
        return [_row(smcd_name="전자계좌입금", tr_amt=100, tr_date=params["from"])]

    with patch.object(history, "fetch_all_pages", side_effect=_pages):
        out = await history.get_cash_rows("tok", date(2026, 12, 1), date(2026, 12, 14))
    assert [c["from"] for c in calls] == ["20261201", "20261208"]
    assert [r.day for r in out] == [date(2026, 12, 1)]


async def test_other_errors_raise():
    with (
        patch.object(history, "fetch_all_pages", AsyncMock(side_effect=MeritzApiError("5018", "입력값 오류"))),
        pytest.raises(MeritzApiError),
    ):
        await history.get_cash_rows("tok", date(2026, 12, 1), date(2026, 12, 2))
