"""화면 사용 기록 API (plans/158 C)."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from tests.api_helpers import make_mock_db, make_user, setup_app

AUTH = {"Authorization": "Bearer fake"}


@pytest.fixture
def client(override_settings):
    from app.api.deps import get_current_user
    from app.core.database import get_db

    user = make_user()
    app = setup_app(user, make_mock_db())
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            yield c, user
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)


def test_report_merges_duplicate_screens(client):
    c, user = client
    with patch("app.api.v1.usage.record_usage", new=AsyncMock()) as record:
        resp = c.post(
            "/api/v1/usage",
            json={
                "events": [
                    {"screen": "rebalancing:진단", "count": 2},
                    {"screen": "tool:백테스트", "count": 1},
                    {"screen": "rebalancing:진단", "count": 3},
                ]
            },
            headers=AUTH,
        )
    assert resp.status_code == 204
    record.assert_awaited_once()
    assert record.await_args.args[1] == user.id
    assert record.await_args.args[2] == {"rebalancing:진단": 5, "tool:백테스트": 1}


@pytest.mark.parametrize(
    "event",
    [
        {"screen": "x" * 61, "count": 1},  # 너무 긴 키
        {"screen": "<script>", "count": 1},  # 허용 안 된 문자
        {"screen": "random-key-42", "count": 1},  # 정해진 접두사 밖(plans/159 C4)
        {"screen": "tool:" + "x" * 56, "count": 1},
        {"screen": "home", "count": 0},
        {"screen": "home", "count": 1001},
    ],
)
def test_report_rejects_invalid_events(client, event):
    c, _ = client
    with patch("app.api.v1.usage.record_usage", new=AsyncMock()) as record:
        resp = c.post("/api/v1/usage", json={"events": [event]}, headers=AUTH)
    assert resp.status_code == 422
    record.assert_not_awaited()


def test_report_rejects_empty_batch(client):
    c, _ = client
    resp = c.post("/api/v1/usage", json={"events": []}, headers=AUTH)
    assert resp.status_code == 422


def test_summary_returns_items(client):
    c, user = client
    rows = [("rebalancing:진단", 12, 5, date(2026, 11, 28)), ("tool:백테스트", 1, 1, date(2026, 11, 2))]
    with patch("app.api.v1.usage.summarize_usage", new=AsyncMock(return_value=rows)) as summarize:
        resp = c.get("/api/v1/usage/summary?days=30", headers=AUTH)
    assert resp.status_code == 200
    assert summarize.await_args.args[1:] == (user.id, 30)
    data = resp.json()
    assert data["days"] == 30
    assert data["items"][0] == {"screen": "rebalancing:진단", "total": 12, "days_used": 5, "last_day": "2026-11-28"}


def test_summary_days_bounds(client):
    c, _ = client
    assert c.get("/api/v1/usage/summary?days=0", headers=AUTH).status_code == 422
    assert c.get("/api/v1/usage/summary?days=366", headers=AUTH).status_code == 422


@pytest.mark.asyncio
async def test_record_usage_skips_empty():
    from app.services.usage_service import record_usage

    db = AsyncMock()
    await record_usage(db, make_user().id, {})
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_record_usage_caps_new_screens_per_day():
    """plans/159 C4 — 하루 키 수 상한을 넘는 새 키는 버리고, 이미 있는 키는 계속 센다."""
    from unittest.mock import MagicMock

    from app.services import usage_service

    existing = [f"tool:t{i}" for i in range(usage_service.MAX_SCREENS_PER_DAY)]
    db = AsyncMock()
    selected = MagicMock()
    selected.scalars.return_value = iter(existing)
    db.execute = AsyncMock(side_effect=[selected, MagicMock()])
    await usage_service.record_usage(db, make_user().id, {"tool:t0": 2, "tool:new": 1})
    insert_stmt = db.execute.await_args_list[1].args[0]
    params = insert_stmt.compile().params
    assert "tool:t0" in params.values()
    assert "tool:new" not in params.values()


@pytest.mark.asyncio
async def test_record_usage_all_new_over_cap_writes_nothing():
    from unittest.mock import MagicMock

    from app.services import usage_service

    db = AsyncMock()
    selected = MagicMock()
    selected.scalars.return_value = iter([f"tool:t{i}" for i in range(usage_service.MAX_SCREENS_PER_DAY)])
    db.execute = AsyncMock(return_value=selected)
    await usage_service.record_usage(db, make_user().id, {"tool:new": 1})
    assert db.execute.await_count == 1
    db.commit.assert_not_awaited()
