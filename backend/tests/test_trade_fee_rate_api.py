"""PATCH /assets/{id}/trade-fee-rate — 계좌별 매매 수수료율(plans/236)."""

import uuid
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from tests.api_helpers import make_mock_db, make_user, setup_app


async def _patch(db, body, account_id=None):
    app = setup_app(make_user(), db)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.patch(f"/api/v1/assets/{account_id or uuid.uuid4()}/trade-fee-rate", json=body)
    finally:
        app.dependency_overrides.clear()


def _db_with(account):
    db = make_mock_db()
    db.scalar = AsyncMock(return_value=account)
    return db


@pytest.fixture
def account(make_account):
    return make_account(trade_fee_pct_domestic=0.015, trade_fee_pct_overseas=0.25)


async def test_saves_only_that_region_and_clears(account):
    db = _db_with(account)
    res = await _patch(db, {"region": "DOMESTIC", "pct": 0.0140527})
    assert res.status_code == 200, res.text
    assert (res.json()["trade_fee_pct_domestic"], res.json()["trade_fee_pct_overseas"]) == (0.0140527, 0.25)
    db.commit.assert_awaited_once()
    res = await _patch(db, {"region": "OVERSEAS", "pct": None})
    assert (res.json()["trade_fee_pct_domestic"], res.json()["trade_fee_pct_overseas"]) == (0.0140527, None)


@pytest.mark.parametrize(
    "body", [{"region": "DOMESTIC", "pct": 5.1}, {"region": "DOMESTIC", "pct": -1}, {"region": "KR"}]
)
async def test_rejects_bad_input(account, body):
    assert (await _patch(_db_with(account), body)).status_code == 422


async def test_foreign_account_is_404():
    assert (await _patch(make_mock_db(), {"region": "DOMESTIC", "pct": 0.1})).status_code == 404


async def test_non_stock_account_is_400(account):
    account.asset_type = "BANK_ACCOUNT"
    db = _db_with(account)
    assert (await _patch(db, {"region": "DOMESTIC", "pct": 0.1})).status_code == 400
    db.commit.assert_not_awaited()
