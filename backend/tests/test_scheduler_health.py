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
HB, OUT = svc.HEARTBEAT_KEY, svc.OUTAGES_KEY


@pytest.fixture(autouse=True)
def _production_env(monkeypatch):
    # 운영 키(접미사 없음) 기준으로 본다 — 환경별 분리는 test_state_keys_separate_non_production
    monkeypatch.setattr(svc.settings, "app_env", "production")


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
    assert store.data[HB] == NOW.isoformat()
    assert OUT not in store.data


@pytest.mark.asyncio
async def test_short_gap_is_not_an_outage():
    """재배포 재기동처럼 짧은 간격(20분 미만)은 중단으로 세지 않는다."""
    store = _Store({HB: (NOW - timedelta(minutes=15)).isoformat()})
    assert await _record(store, NOW) is None
    assert OUT not in store.data


@pytest.mark.asyncio
async def test_long_gap_records_outage_and_prunes_old():
    old = [(NOW - timedelta(days=20)).isoformat(), (NOW - timedelta(days=20) + timedelta(hours=1)).isoformat()]
    store = _Store(
        {
            HB: (NOW - timedelta(hours=6)).isoformat(),
            OUT: json.dumps([old]),
        }
    )
    outage = await _record(store, NOW)
    assert outage is not None
    assert outage.minutes == 360
    saved = json.loads(store.data[OUT])
    assert saved == [[(NOW - timedelta(hours=6)).isoformat(), NOW.isoformat()]]  # 14일 지난 구간은 지움
    assert store.data[HB] == NOW.isoformat()


@pytest.mark.asyncio
async def test_health_includes_ongoing_gap_and_clips_window():
    """마지막 하트비트가 오래됐으면 진행 중 구간을 더하고, 7일 창 밖 부분은 잘라 낸다."""
    straddling = [(NOW - timedelta(days=8)).isoformat(), (NOW - timedelta(days=7) + timedelta(minutes=30)).isoformat()]
    recent = [(NOW - timedelta(days=1)).isoformat(), (NOW - timedelta(days=1) + timedelta(minutes=90)).isoformat()]
    store = _Store(
        {
            HB: (NOW - timedelta(minutes=45)).isoformat(),
            OUT: json.dumps([straddling, recent]),
        }
    )
    health = await _health(store, NOW)
    assert [o.minutes for o in health.outages] == [45, 90, 30]  # 최근 것부터
    assert health.outages[0].ongoing is True
    assert health.outage_minutes == 165
    assert health.last_heartbeat_at == NOW - timedelta(minutes=45)


@pytest.mark.asyncio
async def test_health_ignores_corrupt_values():
    store = _Store({HB: "not-a-date", OUT: "{bad json"})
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


def test_state_keys_separate_non_production(monkeypatch):
    """로컬 서버가 공유 DB에 하트비트를 써서 운영 슬립 구간을 가리지 않게 — 운영만 접미사 없는 키."""
    monkeypatch.setattr(svc.settings, "app_env", "production")
    assert svc.state_keys() == ("scheduler:heartbeat", "scheduler:outages")
    monkeypatch.setattr(svc.settings, "app_env", "development")
    monkeypatch.setattr(svc.settings, "scheduler_scope", "all")
    assert svc.state_keys() == ("scheduler:heartbeat:development", "scheduler:outages:development")


@pytest.mark.parametrize("scope", ["broker", "off"])
def test_local_server_without_heartbeat_reads_production_record(monkeypatch, scope):
    """하트비트를 쓰지 않는 로컬 서버가 제 키를 읽으면 마지막 기록이 끝없이 오래돼 "중단"이 상시 뜬다(plans/182 A)."""
    monkeypatch.setattr(svc.settings, "app_env", "development")
    monkeypatch.setattr(svc.settings, "scheduler_scope", scope)
    assert svc.state_keys() == ("scheduler:heartbeat", "scheduler:outages")
    assert svc.reads_production_record() is True


@pytest.mark.parametrize(
    ("app_env", "scope", "expected"),
    [("production", "all", True), ("development", "all", False), ("development", "broker", True)],
)
def test_automation_health_endpoint(override_settings, monkeypatch, app_env, scope, expected):
    from app.api.deps import get_current_user
    from app.core.database import get_db

    health = svc.SchedulerHealth(
        last_heartbeat_at=NOW,
        window_days=7,
        # 11/26(목) 10:00~11:00 KST + 11/28(토) 낮 — 운영에서는 주말 구간을 세지 않는다(plans/168)
        outages=[
            svc.Outage(datetime(2026, 11, 28, 3, tzinfo=UTC), datetime(2026, 11, 28, 5, tzinfo=UTC)),
            svc.Outage(datetime(2026, 11, 26, 1, tzinfo=UTC), datetime(2026, 11, 26, 2, tzinfo=UTC)),
        ],
    )
    app = setup_app(make_user(), make_mock_db())
    monkeypatch.setattr(svc.settings, "app_env", app_env)
    monkeypatch.setattr(svc.settings, "scheduler_scope", scope)
    try:
        with (
            patch("app.api.v1.settings.get_scheduler_health", new=AsyncMock(return_value=health)),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            resp = client.get("/api/v1/settings/automation-health", headers={"Authorization": "Bearer fake"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["outage_count"] == (1 if expected else 2)
        assert data["outage_minutes"] == (60 if expected else 180)
        assert data["window_days"] == 7
        assert data["outages"][0]["ongoing"] is False
        assert data["is_production"] is expected
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)


# ── 예정된 휴식 제외 (plans/168) ────────────────────────────────────────────────


def _kst(month, day, hour, minute=0):
    from app.utils.kst import KST

    return datetime(2026, month, day, hour, minute, tzinfo=KST).astimezone(UTC)


def _spans(*outages):
    return [(o.start, o.end, o.ongoing) for o in svc.outside_planned_rest(list(outages))]


def test_planned_night_and_weekend_rest_not_counted():
    # 12/2(수) 밤, 12/4(금) 밤~12/7(월) 아침 — 기상 뒤 콜드 스타트 몇 분은 버린다
    assert _spans(svc.Outage(_kst(12, 3, 1, 8), _kst(12, 3, 7, 24))) == []
    assert _spans(svc.Outage(_kst(12, 5, 1, 8), _kst(12, 7, 7, 24))) == []


def test_real_outage_keeps_only_awake_part():
    # 금 22:00에 죽어 월 09:00에 복구 → 금 22:00~토 01:00, 월 07:20~09:00
    assert _spans(svc.Outage(_kst(12, 4, 22), _kst(12, 7, 9))) == [
        (_kst(12, 7, 7, 20), _kst(12, 7, 9), False),
        (_kst(12, 4, 22), _kst(12, 5, 1), False),
    ]


def test_ongoing_flag_only_when_awake_now():
    assert _spans(svc.Outage(_kst(12, 3, 10), _kst(12, 3, 11), ongoing=True))[0][2] is True
    # 토요일 낮에 앱을 열어 보는 경우 — 금요일 낮부터 죽어 있었어도 "지금까지"가 아니라 휴식 시작까지로 자른다
    assert _spans(svc.Outage(_kst(12, 4, 15), _kst(12, 5, 12), ongoing=True)) == [
        (_kst(12, 4, 15), _kst(12, 5, 1), False)
    ]


# ── 놓친 AUTO 실행 (plans/159 C5) ───────────────────────────────────────────────

_C5_NOW = datetime(2026, 11, 26, 0, 0, tzinfo=UTC)  # 11/26 09:00 KST
_C5_WINDOW = _C5_NOW - timedelta(days=7)


def _alert(
    execution_time="10:00", trigger="BOTH", schedule="DAILY", day_of_month=None, created_at=None, auto_enabled_at=None
):
    from types import SimpleNamespace

    return SimpleNamespace(
        created_at=created_at,
        auto_enabled_at=auto_enabled_at,
        auto_execution_time=execution_time,
        trigger_condition=trigger,
        schedule_type=schedule,
        schedule_day_of_month=day_of_month,
        schedule_day_of_week=None,
    )


def _utc(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


def test_missed_when_outage_covers_execution_time():
    # 11/24(화) 10:00 KST = 01:00Z가 중단 안
    outages = [svc.Outage(_utc(24, 0, 30), _utc(24, 1, 30))]
    days = svc.missed_auto_run_days(_alert(), {"KR"}, outages, _C5_NOW, _C5_WINDOW)
    assert [d.isoformat() for d in days] == ["2026-11-24"]


def test_not_missed_when_outage_avoids_execution_time():
    outages = [svc.Outage(_utc(24, 3), _utc(24, 4))]  # 12~13시 KST
    assert svc.missed_auto_run_days(_alert(), {"KR"}, outages, _C5_NOW, _C5_WINDOW) == []


def test_timeless_alert_missed_only_when_whole_session_slept():
    whole = [svc.Outage(_utc(23, 23, 50), _utc(24, 6, 40))]  # 08:50~15:40 KST
    assert svc.missed_auto_run_days(_alert(None), {"KR"}, whole, _C5_NOW, _C5_WINDOW)
    # 10:00 KST에 깨면 10:05 tick이 평가한다 — 빠지지 않는다
    morning = [svc.Outage(_utc(24, 0, 0), _utc(24, 1, 0))]
    assert svc.missed_auto_run_days(_alert(None), {"KR"}, morning, _C5_NOW, _C5_WINDOW) == []


def test_non_schedule_day_is_not_missed():
    # 매월 20일 SCHEDULE_ONLY — 11/24 중단은 실행일이 아니다
    outages = [svc.Outage(_utc(24, 0, 30), _utc(24, 1, 30))]
    alert = _alert(trigger="SCHEDULE_ONLY", schedule="MONTHLY", day_of_month=20)
    assert svc.missed_auto_run_days(alert, {"KR"}, outages, _C5_NOW, _C5_WINDOW) == []


def test_today_not_counted_until_execution_window_passes():
    # 지금 11/26 09:00 KST — 오늘 10:00 실행은 아직이다
    outages = [svc.Outage(_utc(25, 20), _C5_NOW)]
    assert svc.missed_auto_run_days(_alert(), {"KR"}, outages, _C5_NOW, _C5_WINDOW) == []


def test_days_before_alert_created_are_not_missed():
    """plans/160 B2 — 11/24 10:00 중단은 그날 오후에 만든 알림의 놓친 실행이 아니다."""
    outages = [svc.Outage(_utc(24, 0, 30), _utc(24, 1, 30))]
    created = _utc(24, 5)  # 11/24 14:00 KST
    assert svc.missed_auto_run_days(_alert(created_at=created), {"KR"}, outages, _C5_NOW, _C5_WINDOW) == []
    # 전날 만든 알림이면 센다
    before = _alert(created_at=_utc(22, 5))
    assert [d.isoformat() for d in svc.missed_auto_run_days(before, {"KR"}, outages, _C5_NOW, _C5_WINDOW)] == [
        "2026-11-24"
    ]


def test_days_before_auto_enabled_are_not_missed():
    """plans/161 B — 오래전 NOTIFY로 만든 알림을 11/24 오후 AUTO로 바꿨다. 그날 오전은 AUTO가 아니었다."""
    outages = [svc.Outage(_utc(24, 0, 30), _utc(24, 1, 30))]
    alert = _alert(created_at=_utc(1, 0), auto_enabled_at=_utc(24, 5))
    assert svc.missed_auto_run_days(alert, {"KR"}, outages, _C5_NOW, _C5_WINDOW) == []
    # AUTO가 전날 켜졌으면 센다
    earlier = _alert(created_at=_utc(1, 0), auto_enabled_at=_utc(22, 5))
    assert [d.isoformat() for d in svc.missed_auto_run_days(earlier, {"KR"}, outages, _C5_NOW, _C5_WINDOW)] == [
        "2026-11-24"
    ]


def test_partial_first_day_of_window_is_not_judged():
    """plans/160 B2 — 창 시작이 하루 중간이면 그날 앞쪽 tick이 돌았는지 모른다 — 판정하지 않는다."""
    window = _utc(24, 4)  # 11/24 13:00 KST — 10:00 실행은 창 밖
    outages = [svc.Outage(_utc(24, 0, 30), _utc(25, 2))]  # 11/24 09:30 ~ 11/25 11:00 KST
    # 이전엔 창 안 tick(13:00~15:30)만 보고 11/24를 놓쳤다고 셌다. 11/25는 11시 이후 tick이 돌았다
    assert svc.missed_auto_run_days(_alert(None), {"KR"}, outages, _C5_NOW, window) == []


def _dca_alert(execution_time="10:00", day_of_month=24):
    alert = _alert(execution_time, trigger="SCHEDULE_ONLY", schedule="MONTHLY", day_of_month=day_of_month)
    alert.mode = "AUTO"
    alert.strategy = "BUY_ONLY"
    alert.dca_amount_krw = 500_000
    return alert


def test_dca_not_missed_when_woken_later_same_day():
    """plans/163 A1 — 정기 적립은 10:00에 자고 있어도 그날 장중에 깨면 늦게 실행된다."""
    outages = [svc.Outage(_utc(24, 0, 30), _utc(24, 2))]  # 09:30~11:00 KST
    assert svc.missed_auto_run_days(_dca_alert(), {"KR"}, outages, _C5_NOW, _C5_WINDOW) == []
    # 일반 AUTO(±4분 창)는 같은 중단으로 놓친다
    assert svc.missed_auto_run_days(_alert(), {"KR"}, outages, _C5_NOW, _C5_WINDOW)


def test_dca_missed_when_slept_until_day_end():
    """늦은 적립은 그날 자정까지 — 미국장 tick까지 전부 잤어야 빠진 날이다."""
    outages = [svc.Outage(_utc(24, 0, 30), _utc(24, 15))]  # 09:30 KST ~ 다음 날 00:00 KST
    days = svc.missed_auto_run_days(_dca_alert(), {"KR"}, outages, _C5_NOW, _C5_WINDOW)
    assert [d.isoformat() for d in days] == ["2026-11-24"]


def test_dca_today_not_judged_until_day_ends():
    now = _utc(26, 6)  # 11/26 15:00 KST — 오늘 장이 아직 남았다
    outages = [svc.Outage(_utc(26, 0, 30), now)]
    assert svc.missed_auto_run_days(_dca_alert(day_of_month=26), {"KR"}, outages, now, _C5_WINDOW) == []


@pytest.mark.parametrize("groups", [{"KR"}, {"KR", "US"}])
def test_dca_with_korean_part_runs_late_in_us_session(groups):
    """plans/165 A — 국내 몫이 있어도 미국장 시간에 늦게 실행된다(국내 leg는 다음 국내 개장까지 기한을 미룬다).

    국내 장 내내 잤어도 밤 미국장 tick이 돌았으니 빠짐이 아니다. 164는 이 날을 빠짐으로 셌다.
    """
    outages = [svc.Outage(_utc(24, 0, 30), _utc(24, 7))]  # 09:30~16:00 KST
    assert svc.missed_auto_run_days(_dca_alert(), groups, outages, _C5_NOW, _C5_WINDOW) == []


def test_us_only_dca_runs_late_during_korean_session():
    """plans/164 A — 해외 전용 적립은 해외 leg가 다음 개장까지 기다리므로 낮에 깼으면 늦게 실행된다.

    지정 시각부터 밤까지(10:00 직전 ~ 11:00, 23:00 ~ 다음 날 01:00 KST) 잤어도 낮 tick이 돌았으니 빠짐이 아니다.
    """
    outages = [
        svc.Outage(_utc(24, 0, 50), _utc(24, 2)),
        svc.Outage(_utc(24, 14), _utc(24, 16)),
    ]
    assert svc.missed_auto_run_days(_dca_alert(), {"US"}, outages, _C5_NOW, _C5_WINDOW) == []


def test_dca_on_us_holiday_evening_is_judged():
    """plans/169 A — 11/26(목)은 추수감사절이라 23:35부터 자정까지 두 시장이 모두 닫혀 있다. 정액 적립은 그래도
    평가되므로(leg는 다음 개장까지 대기) 자고 있었으면 빠진 날이고, 깨어 있었으면 아니다. 일반 AUTO는 대상이 아니다."""
    now = _utc(27, 0)
    window = now - timedelta(days=7)
    asleep = [svc.Outage(_utc(26, 14), _utc(26, 15, 30))]  # 23:00~00:30 KST
    alert = _dca_alert("23:35", day_of_month=26)
    assert [d.isoformat() for d in svc.missed_auto_run_days(alert, {"US"}, asleep, now, window)] == ["2026-11-26"]
    earlier = [svc.Outage(_utc(26, 10), _utc(26, 11))]
    assert svc.missed_auto_run_days(alert, {"US"}, earlier, now, window) == []
    general = _alert("23:35", trigger="SCHEDULE_ONLY", schedule="MONTHLY", day_of_month=26)
    assert svc.missed_auto_run_days(general, {"US"}, asleep, now, window) == []


@pytest.mark.parametrize(
    ("kst", "expected"),
    [("00:59", False), ("01:00", False), ("01:30", True), ("07:19", True), ("07:20", False), ("23:40", False)],
)
def test_in_nightly_rest(kst, expected):
    from app.utils.kst import KST

    hour, minute = map(int, kst.split(":"))
    assert svc.in_nightly_rest(datetime(2026, 12, 4, hour, minute, tzinfo=KST).astimezone(UTC)) is expected
