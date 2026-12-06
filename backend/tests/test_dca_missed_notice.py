"""정기 적립 자동매수 빠짐 알림 잡(plans/163 A2)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.jobs import dca_missed_notice as job
from app.services import scheduler_health_service as health_svc


def _dca_alert(**kwargs):
    defaults = {
        "id": uuid4(),
        "user_id": uuid4(),
        "auto_execution_time": "10:00",
        "schedule_type": "MONTHLY",
        "schedule_day_of_month": 24,
        "schedule_day_of_week": None,
        "trigger_condition": "SCHEDULE_ONLY",
        "mode": "AUTO",
        "strategy": "BUY_ONLY",
        "dca_amount_krw": 500_000,
        "created_at": datetime(2026, 10, 1, tzinfo=UTC),
        "auto_enabled_at": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _portfolio():
    return SimpleNamespace(id=uuid4(), name="나스닥 적립", items=[SimpleNamespace(market="KOSPI", members=[])])


def _db(rows):
    db = MagicMock()
    result = MagicMock()
    result.all.return_value = rows
    db.execute = AsyncMock(return_value=result)
    return db


def _session_factory():
    def _make():
        cm = MagicMock()
        session = MagicMock()
        session.rollback = AsyncMock()
        cm.__aenter__ = AsyncMock(return_value=session)
        cm.__aexit__ = AsyncMock(return_value=False)
        return cm

    return MagicMock(side_effect=_make)


_NOW = datetime(2026, 11, 25, 0, 0, tzinfo=UTC)  # 11/25 09:00 KST
# 11/24 08:00 KST ~ 자정 — 늦은 적립은 밤 미국장 tick까지 돌 수 있어(plans/165) 자정까지 자야 빠진 날
_SLEPT_ALL_DAY = [
    health_svc.Outage(datetime(2026, 11, 23, 23, 0, tzinfo=UTC), datetime(2026, 11, 24, 15, 0, tzinfo=UTC))
]


async def _run(rows, *, outages=_SLEPT_ALL_DAY, claimed=True, dispatch=None, release=None, today=date(2026, 11, 25)):
    dispatch = dispatch or AsyncMock(return_value=True)
    health = health_svc.SchedulerHealth(last_heartbeat_at=_NOW, window_days=7, outages=list(outages))
    with (
        patch.object(job, "get_scheduler_health", new=AsyncMock(return_value=health)),
        patch.object(job, "release_read_connection", new=AsyncMock()),
        patch.object(job, "AsyncSessionLocal", new=_session_factory()),
        patch.object(job, "today_kst", return_value=today),
        patch.object(job, "datetime", wraps=datetime) as dt,
        patch.object(job, "claim_durable", new=AsyncMock(return_value=claimed)),
        patch.object(job, "delete_durable", new=release or AsyncMock()),
        patch.object(job, "dispatch_dual_channel_alert", new=dispatch),
    ):
        dt.now.return_value = _NOW
        await job._run(_db(rows), MagicMock())
    return dispatch


@pytest.mark.asyncio
async def test_notifies_missed_dca_day():
    alert, portfolio = _dca_alert(), _portfolio()
    dispatch = await _run([(alert, portfolio, "a@b.c", None, "tok")])
    dispatch.assert_awaited_once()
    kwargs = dispatch.await_args.kwargs
    assert kwargs["alert_type"] == "DCA_MISSED"
    assert kwargs["push_type"] == "DCA_MISSED"
    assert kwargs["push_data"] == {"portfolio_id": str(portfolio.id)}
    assert "11월 24일(화)" in kwargs["push_body"]


@pytest.mark.asyncio
async def test_no_notice_when_woken_during_session():
    """11:00에 깨어나 늦은 실행이 가능했던 날은 빠짐이 아니다."""
    outages = [health_svc.Outage(datetime(2026, 11, 23, 23, 0, tzinfo=UTC), datetime(2026, 11, 24, 2, 0, tzinfo=UTC))]
    dispatch = await _run([(_dca_alert(), _portfolio(), "a@b.c", None, None)], outages=outages)
    dispatch.assert_not_awaited()


@pytest.mark.asyncio
async def test_regular_auto_alert_is_not_notified():
    alert = _dca_alert(dca_amount_krw=None)
    dispatch = await _run([(alert, _portfolio(), "a@b.c", None, None)])
    dispatch.assert_not_awaited()


@pytest.mark.asyncio
async def test_old_missed_day_is_not_notified():
    dispatch = await _run([(_dca_alert(), _portfolio(), "a@b.c", None, None)], today=date(2026, 11, 28))
    dispatch.assert_not_awaited()


@pytest.mark.asyncio
async def test_claim_held_skips_and_failed_send_releases():
    rows = [(_dca_alert(), _portfolio(), "a@b.c", None, None)]
    dispatch = await _run(rows, claimed=False)
    dispatch.assert_not_awaited()

    release = AsyncMock()
    await _run(rows, dispatch=AsyncMock(return_value=False), release=release)
    release.assert_awaited_once()
    assert release.await_args.args[1] == job.dedup_key(rows[0][0].id, date(2026, 11, 24))


@pytest.mark.asyncio
async def test_no_outages_skips_query():
    db = _db([])
    health = health_svc.SchedulerHealth(last_heartbeat_at=_NOW, window_days=7, outages=[])
    with patch.object(job, "get_scheduler_health", new=AsyncMock(return_value=health)):
        await job._run(db, MagicMock())
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_job_skips_outside_notice_hours():
    with (
        patch.object(job, "within_kst_hours", return_value=False),
        patch.object(job, "run_alert_job", new=AsyncMock()) as run,
    ):
        await job.run_dca_missed_notice()
    run.assert_not_awaited()


@pytest.mark.asyncio
async def test_sent_notice_keeps_claim_even_if_history_commit_fails():
    """발송은 됐는데 이력 커밋이 실패해도 선점을 풀지 않는다 — 풀면 30분 뒤 같은 알림이 또 간다."""
    rows = [(_dca_alert(), _portfolio(), "a@b.c", None, None)]
    release = AsyncMock()
    dispatch = await _run(rows, release=release)
    assert dispatch.await_args.kwargs["commit"] is False  # 커밋은 commit_after_send가 따로
    release.assert_not_awaited()


@pytest.mark.asyncio
async def test_commit_after_send_swallows_commit_failure():
    from app.services.alerts import _dispatch

    db = MagicMock()
    db.commit = AsyncMock(side_effect=RuntimeError("connection reset"))
    db.rollback = AsyncMock()
    with patch.object(_dispatch, "report_handled_failure") as report:
        await _dispatch.commit_after_send(db, "x_history_commit_failed", alert_id="a")
    db.rollback.assert_awaited_once()
    report.assert_called_once()
    assert report.call_args.args[0] == "x_history_commit_failed"
