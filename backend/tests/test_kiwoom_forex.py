"""키움 환전 내역 조회(plans/229)."""

from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from app.exceptions import BalanceResponseError
from app.kiwoom.forex import get_conversions, parse_conversions
from app.providers.base import FxConversion
from app.services.fx_gain_service import supports_fx_history

_BUY = FxConversion("BUY", 236.5, 304_595)


_STORED = '{"through": "2025-12-31", "full_read_on": "2026-01-10", "rows": []}'


def _row(day="20200416", label="외화매수", usd="236.50", krw="000000000304595", **over):
    row = {"trde_dt": day, "proc_tm": "07:55:16", "trde_no": "000000001", "crnc_cd": "USD"}
    return row | {"io_tp_nm": label, "rmrk_nm": f"원화주문 {label}", "fc_trde_amt": usd, "trde_amt": krw} | over


def test_parse_sorts_and_maps_side():
    rows = [_row("20200417", "외화매도", "5.02", "6540"), _row(), _row(crnc_cd="JPY")]
    assert parse_conversions(rows) == [
        (date(2020, 4, 16), _BUY),
        (date(2020, 4, 17), FxConversion("SELL", 5.02, 6540)),
    ]
    assert parse_conversions([_row(rmrk_nm="외화매수취소")])[0][1].side == "CANCEL"
    with pytest.raises(BalanceResponseError):
        parse_conversions([_row(label="기타")])


async def test_splits_period_within_a_year_without_gap():
    fetch, sleep = AsyncMock(return_value=[_row()]), AsyncMock()
    with patch("app.kiwoom.forex.fetch_domestic_rows", fetch), patch("app.kiwoom.forex.asyncio.sleep", sleep):
        result = await get_conversions("t", date(2024, 1, 1), date(2026, 12, 16))
    spans = [c.args[1:] for c in fetch.await_args_list]
    assert (spans[0][0], spans[-1][1]) == (date(2024, 1, 1), date(2026, 12, 16))
    assert all((end - start).days < 365 for start, end in spans)
    assert all(b[0] == a[1] + timedelta(days=1) for a, b in zip(spans, spans[1:], strict=False))
    assert (len(result), sleep.await_count) == (len(spans), len(spans) - 1)
    assert fetch.await_args.kwargs["tp"] == "F"


async def test_provider_reads_after_settled_day(make_account, mock_cache):
    from app.providers.kiwoom_provider import KiwoomProvider

    account = make_account(
        data_source="KIWOOM_API", is_mock_mode=False, kiwoom_app_key="k", kiwoom_app_secret="s", kiwoom_account_no="1"
    )
    with (
        patch("app.providers.kiwoom_provider.decrypt", side_effect=lambda v: v),
        patch("app.providers._fx_history.release_read_connection", AsyncMock()),
        patch("app.providers._fx_history.get_durable", AsyncMock(return_value=_STORED)),
        patch("app.providers._fx_history.set_durable", AsyncMock()),
        patch("app.kiwoom.auth.get_access_token", AsyncMock(return_value="t")),
        patch("app.kiwoom.forex.get_conversions", AsyncMock(return_value=[(date(2026, 4, 12), _BUY)])) as get,
    ):
        assert await KiwoomProvider().fetch_fx_conversions(account, AsyncMock(), mock_cache) == [_BUY]
    assert get.await_args.args[:2] == ("t", date(2026, 1, 1))


async def test_mock_account_has_no_history(make_account):
    from app.providers.kiwoom_provider import KiwoomProvider

    account = make_account(data_source="KIWOOM_API", is_mock_mode=True)
    assert await KiwoomProvider().fetch_fx_conversions(account, AsyncMock(), None) == []


def test_supported_brokers():
    assert [supports_fx_history(s) for s in ("MERITZ_API", "KIWOOM_API", "KIS_API")] == [True, True, False]
