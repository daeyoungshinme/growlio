"""KIS 기간별계좌권리현황 → 국내 배당·분배금(plans/203 배치 D). 행 모양은 실계좌 응답(2026-12-08) 기준."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

from app.kis import rights


def _row(**kw):
    row = {
        "rght_type_cd": "03",
        "bass_dt": "20260930",
        "rght_cblc_type_cd": "01",
        "pdno": "00000A005935",
        "shtn_pdno": "005935",
        "prdt_name": "삼성전자우",
        "last_alct_amt": "50611",
        "tax_amt": "7780",
        "cash_dfrm_dt": "20261127",
    }
    row.update(kw)
    return row


class TestParseRows:
    def test_dividend_is_after_tax_on_payment_day(self):
        [r] = rights.parse_rows([_row()])
        assert (r.day, r.amount, r.ticker, r.ticker_name) == (date(2026, 11, 27), 42_831.0, "005935", "삼성전자우")

    def test_etf_distribution_without_tax(self):
        row = _row(rght_type_cd="32", shtn_pdno="402970", prdt_name="ACE 미국배당다우존스", last_alct_amt="5814")
        row.pop("tax_amt")
        [r] = rights.parse_rows([row])
        assert (r.amount, r.ticker) == (5814.0, "402970")

    def test_other_rights_and_unpaid_rows_are_skipped(self):
        rows = [
            _row(rght_type_cd="01"),  # 유상
            _row(cash_dfrm_dt=""),  # 지급일 미정
            _row(last_alct_amt="0"),
        ]
        assert rights.parse_rows(rows) == []

    def test_key_ignores_amount_correction(self):
        a = rights.parse_rows([_row()])[0]
        b = rights.parse_rows([_row(last_alct_amt="50700")])[0]
        assert a.broker_key == b.broker_key


async def test_queries_record_dates_before_window_and_filters_by_payment_day():
    pages = AsyncMock(
        return_value=[
            {"output": [_row(), _row(bass_dt="20261130", cash_dfrm_dt="20270115", pdno="X", shtn_pdno="000001")]}
        ]
    )
    with patch.object(rights, "_fetch_balance_pages", pages):
        out = await rights.get_dividend_rows("k", "s", "tok", "12345678-01", date(2026, 11, 1), date(2026, 12, 8))
    assert [r.ticker for r in out] == ["005935"]  # 지급일이 구간 밖인 행은 뺀다
    params = pages.await_args.kwargs["params"]
    assert params["INQR_DVSN"] == "03"
    assert params["INQR_STRT_DT"] == "20260604"  # 11/1 − 150일
    assert params["INQR_END_DT"] == "20261208"
    assert pages.await_args.kwargs["is_mock"] is False
