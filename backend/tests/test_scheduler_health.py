"""스케줄러 하트비트·중단 구간 (plans/158 A)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.services import scheduler_health_service as svc
from tests.api_helpers import make_mock_db, make_user, setup_app

NOW = datetime(2026, 11, 29, 3, 0, tzinfo=UTC)


class _Store:
    """get_durable/set_durable 대역 — 키→값 dict."""

    def __init__(self, initial: dict[str, str] | None = None):
        self.data = dict(initial or {})

    async def get(self, db, key, *, commit=True):
        return self.data.get(key)

    async def set(self, db, key, value, ttl=None, *, commit=True):
        self.data[key] = value


def _patched(store: _Store):
    return (
        patch.object(svc, "get_durable", new=store.get),
        patch.object(svc, "set_durable", new=store.set),
    )


def _db():
    db = MagicMock()
    db.commit = AsyncMock()
    return db


async def _record(store: _Store, now: datetime):
    g, s = _patched(store)
    with g, s:
        return await svc.record_heartbeat(_db(), now=now)


async def _health(store: _Store, now: datetime):
    g, s = _patched(store)
    with g, s:
        return await svc.get_scheduler_health(_db(), now=now)


@pytest.mark.asyncio
async def test_first_heartbeat_records_no_outage():
    store = _Store()
    assert await _record(store, NOW) is None
    assert store.data[svc.HEARTBEAT_KEY] == NOW.isoformat()
    assert svc.OUTAGES_KEY not in store.data


@pytest.mark.asyncio
async def test_short_gap_is_not_an_outage():
    """재배포 재기동처럼 짧은 간격(20분 미만)은 중단으로 세지 않는다."""
    store = _Store({svc.HEARTBEAT_KEY: (NOW - timedelta(minutes=15)).isoformat()})
    assert await _record(store, NOW) is None
    assert svc.OUTAGES_KEY not in store.data


@pytest.mark.asyncio
async def test_long_gap_records_outage_and_prunes_old():
    old = [(NOW - timedelta(days=20)).isoformat(), (NOW - timedelta(days=20) + timedelta(hours=1)).isoformat()]
    store = _Store(
        {
            svc.HEARTBEAT_KEY: (NOW - timedelta(hours=6)).isoformat(),
            svc.OUTAGES_KEY: json.dumps([old]),
        }
    )
    outage = await _record(store, NOW)
    assert outage is not None
    assert outage.minutes == 360
    saved = json.loads(store.data[svc.OUTAGES_KEY])
    assert saved == [[(NOW - timedelta(hours=6)).isoformat(), NOW.isoformat()]]  # 14일 지난 구간은 지움
    assert store.data[svc.HEARTBEAT_KEY] == NOW.isoformat()


@pytest.mark.asyncio
async def test_health_includes_ongoing_gap_and_clips_window():
    """마지막 하트비트가 오래됐으면 진행 중 구간을 더하고, 7일 창 밖 부분은 잘라 낸다."""
    straddling = [(NOW - timedelta(days=8)).isoformat(), (NOW - timedelta(days=7) + timedelta(minutes=30)).isoformat()]
    recent = [(NOW - timedelta(days=1)).isoformat(), (NOW - timedelta(days=1) + timedelta(minutes=90)).isoformat()]
    store = _Store(
        {
            svc.HEARTBEAT_KEY: (NOW - timedelta(minutes=45)).isoformat(),
            svc.OUTAGES_KEY: json.dumps([straddling, recent]),
        }
    )
    health = await _health(store, NOW)
    assert [o.minutes for o in health.outages] == [45, 90, 30]  # 최근 것부터
    assert health.outages[0].ongoing is True
    assert health.outage_minutes == 165
    assert health.last_heartbeat_at == NOW - timedelta(minutes=45)


@pytest.mark.asyncio
async def test_health_ignores_corrupt_values():
    store = _Store({svc.HEARTBEAT_KEY: "not-a-date", svc.OUTAGES_KEY: "{bad json"})
    health = await _health(store, NOW)
    assert health.outages == []
    assert health.last_heartbeat_at is None


@pytest.mark.asyncio
async def test_job_reports_failure_without_raising():
    from app.jobs import scheduler_heartbeat as job

    with (
        patch.object(job, "AsyncSessionLocal", side_effect=RuntimeError("db down")),
        patch.object(job, "report_job_failure") as report,
    ):
        await job.run_scheduler_heartbeat()
    report.assert_called_once()


def test_automation_health_endpoint(override_settings):
    from app.api.deps import get_current_user
    from app.core.database import get_db

    health = svc.SchedulerHealth(
        last_heartbeat_at=NOW,
        window_days=7,
        outages=[svc.Outage(NOW - timedelta(hours=2), NOW - timedelta(hours=1))],
    )
    app = setup_app(make_user(), make_mock_db())
    try:
        with (
            patch("app.api.v1.settings.get_scheduler_health", new=AsyncMock(return_value=health)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/settings/automation-health", headers={"Authorization": "Bearer fake"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["outage_count"] == 1
        assert data["outage_minutes"] == 60
        assert data["window_days"] == 7
        assert data["outages"][0]["ongoing"] is False
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
