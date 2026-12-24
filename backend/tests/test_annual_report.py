"""연간 투자 결산 (plans/261 E)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.services.portfolio.annual_report_service import (
    FlowEvent,
    build_annual_report,
    get_annual_report,
    modified_dietz,
)
from tests.api_helpers import make_mock_db, make_user, setup_app

AUTH = {"Authorization": "Bearer fake"}
NO_SELLS = {"sold_amount_krw": 0.0, "realized_pnl_krw": None, "unknown_pnl_count": 0}


def test_full_past_year_splits_change_into_deposits_and_market():
    totals = {"2025-12": 1000.0, "2026-01": 1100.0, "2026-06": 1500.0, "2026-12": 2000.0}
    flows = [
        FlowEvent(date(2026, 1, 10), 50.0),
        FlowEvent(date(2026, 6, 1), 300.0),
        FlowEvent(date(2026, 9, 1), -100.0),
    ]
    income = {"2026-03": {"DIVIDEND": 30.0}, "2026-07": {"INTEREST": 5.0}}
    r = build_annual_report(2026, date(2027, 1, 5), totals, flows, income, NO_SELLS)

    assert r["is_partial"] is False
    assert (r["start_month"], r["end_month"]) == ("2025-12", "2026-12")
    assert r["net_deposit_krw"] == 250.0
    assert r["market_gain_krw"] == 750.0  # 2000 − 1000 − 250
    assert r["dividend_krw"] == 30.0
    assert r["interest_krw"] == 5.0
    assert len(r["months"]) == 12
    jan = r["months"][0]
    assert jan["market_gain_krw"] == 50.0  # 1100 − 1000 − 50
    # 기록 없는 달은 전월이 없어 시장 손익을 계산하지 않는다(0으로 꾸미지 않음)
    assert r["months"][1]["total_krw"] is None
    assert r["months"][1]["market_gain_krw"] is None
    assert r["months"][6]["market_gain_krw"] is None  # 7월: 6월은 있지만 7월 값이 없음
    assert r["best_month"] == "2026-01"
    assert r["worst_month"] == "2026-01"
    assert r["return_pct"] is not None
    assert r["return_pct"] > 0


def test_first_year_uses_first_recorded_month_as_opening():
    """전년 12월 기록이 없으면 그해 첫 기록 달이 기초 — 그 달까지의 입금은 기초에 이미 들어 있어 빼지 않는다."""
    totals = {"2026-03": 500.0, "2026-12": 900.0}
    flows = [FlowEvent(date(2026, 3, 2), 500.0), FlowEvent(date(2026, 5, 1), 200.0)]
    r = build_annual_report(2026, date(2027, 1, 5), totals, flows, {}, NO_SELLS)

    assert r["start_month"] == "2026-03"
    assert r["net_deposit_krw"] == 200.0
    assert r["market_gain_krw"] == 200.0  # 900 − 500 − 200


def test_current_year_stops_at_this_month():
    totals = {"2025-12": 1000.0, "2026-04": 1200.0}
    r = build_annual_report(2026, date(2026, 4, 15), totals, [], {}, NO_SELLS)

    assert r["is_partial"] is True
    assert [m["month"] for m in r["months"]] == ["2026-01", "2026-02", "2026-03", "2026-04"]
    assert r["end_month"] == "2026-04"
    assert r["market_gain_krw"] == 200.0
    assert r["return_pct"] == 20.0


def test_no_snapshots_returns_empty_summary():
    r = build_annual_report(2026, date(2027, 1, 5), {}, [], {}, NO_SELLS)

    assert r["start_total_krw"] is None
    assert r["end_total_krw"] is None
    assert r["market_gain_krw"] is None
    assert r["return_pct"] is None
    assert r["best_month"] is None


def test_single_recorded_month_has_no_market_gain():
    r = build_annual_report(2026, date(2027, 1, 5), {"2026-08": 700.0}, [], {}, NO_SELLS)

    assert r["start_month"] == r["end_month"] == "2026-08"
    assert r["market_gain_krw"] is None


def test_sell_summary_is_passed_through():
    sells = {"sold_amount_krw": 1234.0, "realized_pnl_krw": -10.0, "unknown_pnl_count": 2}
    r = build_annual_report(2026, date(2027, 1, 5), {}, [], {}, sells)

    assert (r["sold_amount_krw"], r["realized_pnl_krw"], r["unknown_pnl_count"]) == (1234.0, -10.0, 2)


def test_modified_dietz_weights_late_deposits_less():
    start, end = date(2025, 12, 31), date(2026, 12, 31)
    early = modified_dietz(1000.0, 2100.0, [FlowEvent(date(2026, 1, 1), 1000.0)], start, end)
    late = modified_dietz(1000.0, 2100.0, [FlowEvent(date(2026, 12, 30), 1000.0)], start, end)
    assert early is not None
    assert late is not None
    assert late > early  # 늦게 넣은 돈은 투입 자본으로 덜 잡혀 같은 이익의 수익률이 높다
    assert modified_dietz(0.0, 0.0, [], start, end) is None


@pytest.mark.asyncio
async def test_get_annual_report_loads_and_caches():
    rows_totals = [
        SimpleNamespace(month=date(2025, 12, 1), total_krw=100),
        SimpleNamespace(month=date(2026, 12, 1), total_krw=150),
    ]
    rows_tx = [
        SimpleNamespace(on_date=date(2026, 2, 1), kind="DEPOSIT", amount=20),
        SimpleNamespace(on_date=date(2026, 3, 1), kind="WITHDRAWAL", amount=5),
        SimpleNamespace(on_date=date(2026, 4, 1), kind="DIVIDEND", amount=3),
    ]
    db = MagicMock()
    db.execute = AsyncMock(side_effect=[rows_totals, rows_tx])
    cache = AsyncMock()
    with (
        patch("app.services.portfolio.annual_report_service.get_cached_json", new=AsyncMock(return_value=None)),
        patch("app.services.portfolio.annual_report_service.set_cached_json", new=AsyncMock()) as setter,
        patch(
            "app.services.portfolio.annual_report_service.get_period_purchases",
            new=AsyncMock(return_value={"sell_summary": NO_SELLS}),
        ),
        patch("app.services.portfolio.annual_report_service.today_kst", return_value=date(2027, 1, 3)),
    ):
        r = await get_annual_report(make_user().id, 2026, db, cache)

    assert r["net_deposit_krw"] == 15.0
    assert r["market_gain_krw"] == 35.0
    assert r["dividend_krw"] == 3.0
    assert setter.await_args.args[3] == 3600  # 지난해는 긴 수명


@pytest.mark.asyncio
async def test_get_annual_report_returns_cached():
    cached = {"year": 2026}
    with patch("app.services.portfolio.annual_report_service.get_cached_json", new=AsyncMock(return_value=cached)):
        assert await get_annual_report(make_user().id, 2026, MagicMock(), AsyncMock()) is cached


@pytest.fixture
def client(override_settings):
    from app.api.deps import get_current_user
    from app.core.database import get_db

    app = setup_app(make_user(), make_mock_db())
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)


def test_api_rejects_future_and_missing_year(client):
    with patch("app.api.v1.reports.today_kst", return_value=date(2026, 12, 24)):
        assert client.get("/api/v1/reports/annual?year=2027", headers=AUTH).status_code == 400
    assert client.get("/api/v1/reports/annual", headers=AUTH).status_code == 422
    assert client.get("/api/v1/reports/annual?year=1999", headers=AUTH).status_code == 422


def test_api_returns_report(client):
    report = build_annual_report(2026, date(2026, 12, 24), {"2025-12": 1.0, "2026-12": 2.0}, [], {}, NO_SELLS)
    with (
        patch("app.api.v1.reports.today_kst", return_value=date(2026, 12, 24)),
        patch("app.api.v1.reports.get_annual_report", new=AsyncMock(return_value=report)),
    ):
        resp = client.get("/api/v1/reports/annual?year=2026", headers=AUTH)
    assert resp.status_code == 200
    body = resp.json()
    assert body["market_gain_krw"] == 1.0
    assert len(body["months"]) == 12
