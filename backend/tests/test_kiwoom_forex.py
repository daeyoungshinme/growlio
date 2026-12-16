"""키움 환전 내역 조회와 지난 해 저장(plans/229)."""

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from app.exceptions import BalanceResponseError
from app.kiwoom.forex import dump_closed, get_conversions, load_closed, parse_conversions
from app.providers.base import FxConversion
from app.services.fx_gain_service import supports_fx_history

_BUY = FxConversion("BUY", 236.5, 304_595)


def _row(day="20200416", label="외화매수", usd="236.50", krw="000000000304595", **over):
    row = {"trde_dt": day, "proc_tm": "07:55:16", "trde_no": "000000001", "crnc_cd": "USD"}
    return row | {"io_tp_nm": label, "rmrk_nm": f"원화주문 {label}", "fc_trde_amt": usd, "trde_amt": krw} | over


def test_parse_sorts_and_maps_side():
    rows = [_row("20200417", "외화매도", "5.02", "6540"), _row(), _row(crnc_cd="JPY")]
    assert parse_conversions(rows) == [_BUY, FxConversion("SELL", 5.02, 6540)]
    assert parse_conversions([_row(rmrk_nm="외화매수취소")])[0].side == "CANCEL"
    with pytest.raises(BalanceResponseError):
        parse_conversions([_row(label="기타")])


async def _get(today, through, closed=()):
    fetch = AsyncMock(side_effect=lambda _t, start, _e, **_k: [_row(f"{start.year}0105", usd="1", krw="1300")])
    with (
        patch("app.kiwoom.forex.fetch_domestic_rows", fetch),
        patch("app.kiwoom.forex.asyncio.sleep", AsyncMock()),
    ):
        return await get_conversions("t", today, through, closed), fetch


async def test_reads_one_year_per_call_and_settles_past_years():
    (everything, year, settled), fetch = await _get(date(2026, 12, 16), 2023, [_BUY])
    assert [c.args[1:] for c in fetch.await_args_list] == [
        (date(2024, 1, 1), date(2024, 12, 31)),
        (date(2025, 1, 1), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 12, 16)),
    ]
    assert (len(everything), year, len(settled)) == (4, 2025, 3)
    assert fetch.await_args.kwargs["tp"] == "F"


async def test_last_year_stays_open_right_after_new_year():
    (_, year, settled), fetch = await _get(date(2027, 1, 5), 2025)
    assert (year, settled, fetch.await_count) == (2025, [], 2)


def test_closed_years_round_trip():
    assert load_closed(dump_closed(2025, [_BUY])) == (2025, [_BUY])
    assert load_closed(None) == (2009, [])


@pytest.mark.parametrize(("settled_year", "saves"), [(2025, 1), (2024, 0)])
async def test_provider_saves_only_new_settled_years(make_account, mock_cache, settled_year, saves):
    from app.providers.kiwoom_provider import KiwoomProvider

    account = make_account(
        data_source="KIWOOM_API", is_mock_mode=False, kiwoom_app_key="k", kiwoom_app_secret="s", kiwoom_account_no="1"
    )
    mod = "app.providers.kiwoom_provider"
    with (
        patch(f"{mod}.decrypt", side_effect=lambda v: v),
        patch(f"{mod}.release_read_connection", AsyncMock()),
        patch(f"{mod}.get_durable", AsyncMock(return_value=dump_closed(2024, []))),
        patch(f"{mod}.set_durable", AsyncMock()) as save,
        patch("app.kiwoom.auth.get_access_token", AsyncMock(return_value="t")),
        patch("app.kiwoom.forex.get_conversions", AsyncMock(return_value=([_BUY], settled_year, [_BUY]))) as get,
    ):
        assert await KiwoomProvider().fetch_fx_conversions(account, AsyncMock(), mock_cache) == [_BUY]
    assert get.await_args.args[2] == 2024
    assert save.await_count == saves
    if saves:
        assert str(account.user_id) in save.await_args.args[1]  # 탈퇴 때 함께 지워지는 조건


async def test_mock_account_has_no_history(make_account):
    from app.providers.kiwoom_provider import KiwoomProvider

    account = make_account(data_source="KIWOOM_API", is_mock_mode=True)
    assert await KiwoomProvider().fetch_fx_conversions(account, AsyncMock(), None) == []


def test_supported_brokers():
    assert [supports_fx_history(s) for s in ("MERITZ_API", "KIWOOM_API", "KIS_API")] == [True, True, False]
