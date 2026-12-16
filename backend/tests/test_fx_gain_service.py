"""환차손익 집계·평균 환율 갱신·API(plans/228)."""

import uuid
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.providers._fx_history import FIRST_DAY
from app.providers.base import FxConversion
from app.services import fx_gain_service as svc
from tests.api_helpers import make_mock_db, make_user, setup_app

_SVC = "app.services.fx_gain_service"


def _db(accounts, costs):
    first, second = MagicMock(), MagicMock()
    first.scalars.return_value.all.return_value = accounts
    second.all.return_value = list(costs.items())
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[first, second])
    return db


async def _gain(accounts, costs, rate=(1400.0, True), account_id=None):
    with (
        patch(f"{_SVC}.get_live_or_cached_usd_krw", AsyncMock(return_value=rate)),
        patch(f"{_SVC}.release_read_connection", AsyncMock()),
    ):
        return await svc.get_fx_gain(uuid.uuid4(), _db(accounts, costs), None, account_id)


async def test_splits_deposit_and_stock_and_weights_average(make_account):
    a = make_account(deposit_usd=100, fx_avg_rate=1300, fx_avg_rate_source="BROKER")
    b = make_account(deposit_usd=0, fx_avg_rate=1500, fx_avg_rate_source="MANUAL")
    result = await _gain([a, b], {a.id: 200.0, b.id: 100.0})
    assert result["avg_rate"] == 1350.0
    assert (result["deposit_gain_krw"], result["stock_gain_krw"], result["total_gain_krw"]) == (10_000, 10_000, 20_000)
    assert result["gain_pct"] == 3.7
    assert [r["source"] for r in result["accounts"]] == ["BROKER", "MANUAL"]


async def test_missing_rate_and_excluded_accounts_are_not_in_total(make_account):
    known = make_account(deposit_usd=10, fx_avg_rate=1300)
    missing = make_account(deposit_usd=50)
    excluded = make_account(deposit_usd=1000, fx_avg_rate=1000, include_in_total=False)
    no_usd = make_account(deposit_usd=None)
    accounts = [known, missing, excluded, no_usd]
    result = await _gain(accounts, {})
    assert result["total_gain_krw"] == 1000
    assert (result["missing_rate_count"], result["missing_rate_usd"]) == (1, 50)
    assert [r["in_total"] for r in result["accounts"]] == [True, True, False]

    single = await _gain([excluded], {}, account_id=excluded.id)
    assert single["total_gain_krw"] == 400_000


async def test_fallback_rate_gives_no_gain(make_account):
    result = await _gain([make_account(deposit_usd=10, fx_avg_rate=1350)], {}, rate=(1300.0, False))
    assert result["current_rate"] is None
    assert result["total_gain_krw"] is None
    assert result["deposit_gain_krw"] is None
    assert result["avg_rate"] == 1350.0


def _provider(conversions):
    provider = MagicMock()
    provider.fetch_fx_conversions = AsyncMock(return_value=conversions)
    return provider


async def _refresh(account, conversions):
    db, provider = AsyncMock(), _provider(conversions)
    with patch(f"{_SVC}.release_read_connection", AsyncMock()):
        await svc.refresh_account_fx_rate(account, provider, db, None)
    return db, provider


async def test_refresh_stores_average_but_guards_manual_in_sql(make_account):
    account = make_account(data_source="MERITZ_API", asset_type="STOCK_MERITZ", deposit_usd=100)
    db, _ = await _refresh(account, [FxConversion("BUY", 100, 135_000)])
    sql = db.execute.await_args.args[0].compile()
    assert sql.params["fx_avg_rate"] == 1350.0
    assert sql.params["fx_avg_rate_source"] == "BROKER"
    assert "fx_avg_rate_source !=" in str(sql)
    db.commit.assert_awaited_once()


@pytest.mark.parametrize(
    "kwargs",
    [{"data_source": "KIS_API"}, {"data_source": "MERITZ_API", "fx_avg_rate_source": "MANUAL"}],
)
async def test_refresh_skips_unsupported_and_manual(make_account, kwargs):
    db, provider = await _refresh(make_account(**kwargs), [])
    provider.fetch_fx_conversions.assert_not_awaited()
    db.execute.assert_not_awaited()


async def test_refresh_keeps_average_when_history_comes_back_empty(make_account):
    """평균이 있는데 전체 내역이 비면 잠깐 온 빈 응답이다 — 평균은 두고 저장분만 지워 다음에 다시 읽는다(plans/232)."""
    account = make_account(data_source="MERITZ_API", fx_avg_rate=1350, fx_avg_rate_source="BROKER", deposit_usd=100)
    db, _ = await _refresh(account, [])
    assert "DELETE FROM app_state" in str(db.execute.await_args.args[0])
    db.execute.assert_awaited_once()
    db.commit.assert_awaited_once()


@pytest.mark.parametrize(("stock_usd", "reads"), [(0.0, 0), (500.0, 1)])
async def test_refresh_reads_only_accounts_with_dollars(make_account, stock_usd, reads):
    account = make_account(data_source="KIWOOM_API", deposit_usd=0)
    with patch(f"{_SVC}._stock_cost_usd", AsyncMock(return_value={account.id: stock_usd})):
        _, provider = await _refresh(account, [])
    assert provider.fetch_fx_conversions.await_count == reads


async def test_refresh_keeps_old_rate_on_unmatched_cancellation(make_account):
    db, _ = await _refresh(make_account(data_source="MERITZ_API", deposit_usd=1), [FxConversion("CANCEL", 1, 1300)])
    db.execute.assert_not_awaited()


async def test_refresh_failure_does_not_fail_sync(make_account):
    from app.services.accounts import asset_service

    with (
        patch.object(asset_service, "refresh_account_fx_rate", AsyncMock(side_effect=RuntimeError("down"))),
        patch.object(asset_service, "report_handled_failure") as report,
    ):
        await asset_service._refresh_fx_rate_safely(make_account(), MagicMock(), AsyncMock(), None)
    report.assert_called_once()


async def test_meritz_provider_fetches_conversions(make_account, mock_cache):
    from app.providers.meritz_provider import MeritzProvider

    account = make_account(data_source="MERITZ_API", meritz_app_key="k", meritz_app_secret="s")
    expected = [FxConversion("BUY", 1, 1300)]
    with (
        patch("app.providers.meritz_provider.decrypt", side_effect=lambda v: v),
        patch("app.meritz.auth.get_access_token", AsyncMock(return_value="t")),
        patch("app.providers._fx_history.get_durable", AsyncMock(return_value=None)),
        patch("app.providers._fx_history.set_durable", AsyncMock()) as save,
        patch("app.providers._fx_history.release_read_connection", AsyncMock()),
        patch("app.meritz.forex.get_conversions", AsyncMock(return_value=[(date(2026, 1, 15), expected[0])])) as get,
    ):
        assert await MeritzProvider().fetch_fx_conversions(account, AsyncMock(), mock_cache) == expected
    assert get.await_args.args[:2] == ("t", FIRST_DAY)
    assert str(account.user_id) in save.await_args.args[1]  # 탈퇴 때 함께 지워지는 조건


async def _request(method, path, db, **kwargs):
    app = setup_app(make_user(), db)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, path, **kwargs)
    finally:
        app.dependency_overrides.clear()


async def test_api_foreign_account_is_404():
    missing = uuid.uuid4()
    assert (await _request("GET", f"/api/v1/invest/fx-gain?account_id={missing}", make_mock_db())).status_code == 404
    path = f"/api/v1/assets/{missing}/fx-avg-rate"
    assert (await _request("PATCH", path, make_mock_db(), json={"rate": 1350})).status_code == 404


async def test_api_empty_gain():
    with patch(f"{_SVC}.get_live_or_cached_usd_krw", AsyncMock(return_value=(1335.7, True))):
        res = await _request("GET", "/api/v1/invest/fx-gain", make_mock_db())
    assert res.status_code == 200
    assert res.json()["total_gain_krw"] is None
    assert res.json()["accounts"] == []


@pytest.mark.parametrize("rate", [499, 3001, "x"])
async def test_api_rate_range(rate):
    res = await _request("PATCH", f"/api/v1/assets/{uuid.uuid4()}/fx-avg-rate", make_mock_db(), json={"rate": rate})
    assert res.status_code == 422


async def test_api_set_and_clear_manual_rate(make_account):
    account = make_account(asset_type="STOCK_KIS")
    db = make_mock_db()
    db.scalar = AsyncMock(return_value=account)
    path = f"/api/v1/assets/{account.id}/fx-avg-rate"
    res = await _request("PATCH", path, db, json={"rate": 1380.5})
    assert res.status_code == 200
    assert (res.json()["fx_avg_rate"], res.json()["fx_avg_rate_source"]) == (1380.5, "MANUAL")
    assert res.json()["fx_history_supported"] is False
    db.execute.assert_not_awaited()
    res = await _request("PATCH", path, db, json={"rate": None})
    # 되돌리면 저장한 환전 내역도 지워 처음부터 다시 읽는다
    stmt = db.execute.await_args.args[0].compile()
    assert "DELETE FROM app_state" in str(stmt)
    assert any(str(account.id) in str(v) for v in stmt.params.values())
    assert (res.json()["fx_avg_rate"], res.json()["fx_avg_rate_source"]) == (None, None)

    account.asset_type = "BANK_ACCOUNT"
    assert (await _request("PATCH", path, db, json={"rate": 1380.5})).status_code == 400
