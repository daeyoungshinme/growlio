"""메리츠 환전 내역 파싱과 평균 환전 환율(plans/228)."""

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from app.exceptions import BalanceResponseError
from app.meritz.client import MeritzApiError
from app.meritz.forex import fetch_history_rows, parse_conversions
from app.providers.base import FxConversion
from app.services.fx_gain_service import UnmatchedCancellationError, average_rate


def _row(day="20260810", side="1", usd="100.000", krw=140000, **over):
    row = {"tr_date": day, "aplt_date": day, "aplt_hour": "130401", "aplt_srno": 1, "mnec_clcd": side}
    return row | {"frcr_tr_amt": usd, "tr_amt": krw, "crcd": "USD", "rspn_cntt": "정상"} | over


def _c(side, usd, krw):
    return FxConversion(side=side, usd=usd, krw=krw)


def test_parse_sorts_by_time_and_skips_other_currency_and_failed():
    rows = [
        _row("20260820", usd="300.000", krw=422775),
        _row("20260810", side="2"),
        _row(crcd="JPY"),
        _row(rspn_cntt="오류"),
    ]
    assert parse_conversions(rows) == [
        (date(2026, 8, 10), _c("SELL", 100.0, 140000.0)),
        (date(2026, 8, 20), _c("BUY", 300.0, 422775.0)),
    ]


def test_parse_unknown_side_raises():
    with pytest.raises(BalanceResponseError):
        parse_conversions([_row(side="9")])


@pytest.mark.parametrize(
    ("conversions", "expected"),
    [
        ([], None),
        ([_c("SELL", 100, 140000)], None),
        ([_c("BUY", 100, 130000), _c("BUY", 300, 420000)], 1375.0),
        # 일부 매도는 평균을 바꾸지 않고 잔량만 줄인다
        ([_c("BUY", 200, 260000), _c("SELL", 100, 150000), _c("BUY", 100, 140000)], 1350.0),
        # 다 판 뒤 다시 사면 새 평균, 안 사면 마지막 평균
        ([_c("BUY", 100, 130000), _c("SELL", 150, 210000), _c("BUY", 100, 140000)], 1400.0),
        ([_c("BUY", 100, 130000), _c("SELL", 100, 140000)], 1300.0),
        ([_c("BUY", 100, 130000), _c("BUY", 100, 150000), _c("CANCEL", 100, 150000)], 1300.0),
    ],
)
def test_average_rate(conversions, expected):
    assert average_rate(conversions) == expected


def test_unmatched_cancellation_raises():
    with pytest.raises(UnmatchedCancellationError):
        average_rate([_c("BUY", 100, 130000), _c("CANCEL", 50, 65000)])


async def test_no_data_code_is_empty():
    with patch("app.meritz.forex.fetch_all_pages", AsyncMock(side_effect=MeritzApiError("5820", "자료 없음"))):
        assert await fetch_history_rows("t", date(2026, 1, 1), date(2026, 12, 16)) == []
