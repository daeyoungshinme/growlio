"""스케줄러 하트비트·중단 구간 기록 (plans/158 A).

잡은 전부 웹 프로세스 안 APScheduler에서 돈다. Render 무료 플랜이 잠들면 AUTO 실행·알림이 함께 멈추는데,
지금까지는 그 사실이 어디에도 남지 않았다. 5분 잡(`jobs/scheduler_heartbeat.py`)이 마지막 실행 시각을 남기고,
직전 기록과의 간격이 `OUTAGE_THRESHOLD` 이상이면 그 사이를 중단 구간으로 기록한다.

조회(`get_scheduler_health`)는 마지막 하트비트가 이미 오래됐으면 "지금까지"를 진행 중 구간으로 더한다 —
깨어난 직후 첫 하트비트가 기록되기 전의 요청에서도 중단이 보이게 한다.
전역 상태(사용자 무관)라 `app_state` 키 두 개만 쓴다. 만료 없음 — `app_state_sweep` 대상이 아니다.
스케줄러는 환경과 무관하게 기동하므로, 운영이 아닌 환경(로컬 `.env`가 공유 Supabase를 가리킬 수 있다)은 키에
환경 이름을 붙인다 — 그러지 않으면 로컬 서버의 하트비트가 운영의 슬립 구간을 "정상"으로 가린다.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.utils.durable_state import get_durable, set_durable

logger = structlog.get_logger()

HEARTBEAT_KEY = "scheduler:heartbeat"
OUTAGES_KEY = "scheduler:outages"


def reads_production_record() -> bool:
    """이 서버가 보여 주는 하트비트·중단 기록이 운영 서버의 것인지.

    운영 + 하트비트를 쓰지 않는 로컬 서버(`SCHEDULER_SCOPE` broker·off)는 운영 기록을 읽는다. 환경별 키는 공유 DB를
    가리키는 로컬이 **하트비트를 쓸 때** 운영 슬립을 가리지 않으려는 것 — 쓰지 않는 로컬이 제 키를 읽으면 마지막 기록이
    끝없이 오래돼 로컬 화면에 "자동 실행 중단"이 상시 뜬다.
    """
    return settings.app_env == "production" or settings.scheduler_scope != "all"


def state_keys() -> tuple[str, str]:
    """(하트비트 키, 중단 구간 키). 운영 기록은 접미사 없는 키 — 이미 배포된 기록을 그대로 잇는다."""
    if reads_production_record():
        return HEARTBEAT_KEY, OUTAGES_KEY
    return f"{HEARTBEAT_KEY}:{settings.app_env}", f"{OUTAGES_KEY}:{settings.app_env}"


HEARTBEAT_INTERVAL_MINUTES = 5
# 하트비트 4번을 놓친 간격 — 재배포 재기동(수 분)은 중단으로 세지 않는다
OUTAGE_THRESHOLD = timedelta(minutes=20)
_RETENTION = timedelta(days=14)
_MAX_OUTAGES = 100
HEALTH_WINDOW_DAYS = 7


@dataclass(frozen=True)
class Outage:
    start: datetime
    end: datetime
    ongoing: bool = False

    @property
    def minutes(self) -> int:
        return max(0, int((self.end - self.start).total_seconds() // 60))


@dataclass(frozen=True)
class SchedulerHealth:
    last_heartbeat_at: datetime | None
    window_days: int
    outages: list[Outage]  # 최근 것부터, 조회 창 시작 이전 부분은 잘라 낸 값

    @property
    def outage_minutes(self) -> int:
        return sum(o.minutes for o in self.outages)


def _parse_dt(raw: str) -> datetime | None:
    try:
        value = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _load_outages(raw: str | None) -> list[Outage]:
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except ValueError:
        return []
    outages: list[Outage] = []
    if not isinstance(items, list):
        return outages
    for item in items:
        if not isinstance(item, list) or len(item) != 2:
            continue
        start, end = _parse_dt(item[0]), _parse_dt(item[1])
        if start is not None and end is not None and end > start:
            outages.append(Outage(start, end))
    return outages


def _dump_outages(outages: list[Outage]) -> str:
    return json.dumps([[o.start.isoformat(), o.end.isoformat()] for o in outages])


async def record_heartbeat(db: AsyncSession, now: datetime | None = None) -> Outage | None:
    """하트비트를 남기고, 직전 기록과 멀리 떨어져 있으면 그 사이를 중단 구간으로 저장한다. 새 구간을 돌려준다."""
    now = now or datetime.now(UTC)
    heartbeat_key, outages_key = state_keys()
    prev_raw = await get_durable(db, heartbeat_key, commit=False)
    prev = _parse_dt(prev_raw) if prev_raw else None
    outage: Outage | None = None
    if prev is not None and now - prev >= OUTAGE_THRESHOLD:
        outage = Outage(prev, now)
        kept = [o for o in _load_outages(await get_durable(db, outages_key, commit=False)) if o.end >= now - _RETENTION]
        kept.append(outage)
        await set_durable(db, outages_key, _dump_outages(kept[-_MAX_OUTAGES:]), commit=False)
    await set_durable(db, heartbeat_key, now.isoformat(), commit=False)
    await db.commit()
    if outage is not None:
        logger.warning(
            "scheduler_outage_detected",
            minutes=outage.minutes,
            start=outage.start.isoformat(),
            end=outage.end.isoformat(),
        )
    return outage


async def get_scheduler_health(
    db: AsyncSession, now: datetime | None = None, window_days: int = HEALTH_WINDOW_DAYS
) -> SchedulerHealth:
    """최근 `window_days`일 동안의 중단 구간(진행 중 구간 포함)과 마지막 하트비트."""
    now = now or datetime.now(UTC)
    window_start = now - timedelta(days=window_days)
    heartbeat_key, outages_key = state_keys()
    heartbeat_raw = await get_durable(db, heartbeat_key, commit=False)
    last = _parse_dt(heartbeat_raw) if heartbeat_raw else None
    outages = _load_outages(await get_durable(db, outages_key, commit=False))
    if last is not None and now - last >= OUTAGE_THRESHOLD:
        outages.append(Outage(last, now, ongoing=True))
    clipped = [Outage(max(o.start, window_start), o.end, ongoing=o.ongoing) for o in outages if o.end > window_start]
    clipped.sort(key=lambda o: o.end, reverse=True)
    return SchedulerHealth(last_heartbeat_at=last, window_days=window_days, outages=clipped)


# 운영 서버가 깨어 있는 시간(plans/168) — 평일 07:20부터 다음 날 01:00까지(KST). 나머지는 Render 무료 시간을 아끼려
# 일부러 재운다. `scripts/supabase_keepalive_cron.sql`의 조건, 프론트 `constants/serverSchedule.ts`와 함께 바꿀 것
AWAKE_FROM = time(7, 20)
AWAKE_UNTIL_NEXT_DAY = time(1, 0)
# 리포트 알림을 보낼 수 있는 가장 이른 시각(:00/:30 단위) — 프론트 `EARLIEST_NOTIFY_TIME`과 같게
EARLIEST_NOTIFY_TIME = "07:30"


def in_nightly_rest(t: datetime) -> bool:
    """예정된 새벽 휴식(01:00~07:20 KST) 안의 시각인지 — 그 시각에 걸린 주문은 나가지 않는다."""
    from app.utils.kst import KST

    return AWAKE_UNTIL_NEXT_DAY < t.astimezone(KST).time() < AWAKE_FROM


def outside_planned_rest(outages: list[Outage]) -> list[Outage]:
    """중단 구간에서 예정된 휴식을 뺀 나머지 — 화면 표시용.

    `missed_auto_run_days`에는 쓰지 않는다 — 쉬는 시간에 걸린 자동 실행도 실제로는 빠진 것이라 알려야 한다.
    남은 조각이 `OUTAGE_THRESHOLD`보다 짧으면(기상 호출 뒤 콜드 스타트 등) 버린다.
    """
    from app.utils.kst import KST

    kept: list[Outage] = []
    for outage in outages:
        # 전날 밤 구간이 다음 날 01:00까지 이어지므로 하루 전부터 본다
        day = outage.start.astimezone(KST).date() - timedelta(days=1)
        last = outage.end.astimezone(KST).date()
        while day <= last:
            if day.weekday() < 5:
                start = max(outage.start, datetime.combine(day, AWAKE_FROM, tzinfo=KST).astimezone(UTC))
                until = datetime.combine(day + timedelta(days=1), AWAKE_UNTIL_NEXT_DAY, tzinfo=KST).astimezone(UTC)
                end = min(outage.end, until)
                if end - start >= OUTAGE_THRESHOLD:
                    kept.append(Outage(start, end, ongoing=outage.ongoing and end == outage.end))
            day += timedelta(days=1)
    kept.sort(key=lambda o: o.end, reverse=True)
    return kept


_TICK = timedelta(minutes=5)  # `rebalancing_auto_execution_intraday`는 KST 매 5분(:00·:05…)


def _covered(t: datetime, outages: list[Outage]) -> bool:
    return any(o.start < t < o.end for o in outages)


def missed_auto_run_days(
    alert: Any,
    market_groups: Collection[str],
    outages: list[Outage],
    now: datetime,
    window_start: datetime,
) -> list[date]:
    """중단 구간 때문에 AUTO 실행 기회를 통째로 놓친 KST 날짜(plans/159 C5).

    잡이 그 알림을 평가했을 5분 tick을 `rebalancing_auto_execution`과 같은 조건으로 다시 세운다 — 장(국내·미국)
    열림(정기 적립은 무관), 실행 시각 ±4분(`is_alert_execution_time`) 또는 정기 적립의 늦은 창(그날 자정까지,
    plans/163 A1), 시각 미지정이면 포트폴리오 시장 열림, BOTH가 아니면 스케줄일(`_tick_eligible`).
    그날 tick이 하나 이상 있었는데 **전부** 중단 구간 안이면 놓친 것이다. 아직 tick이 남았을 수 있는 날은 보지
    않는다(시각 지정은 그 시각 창이 지났을 때, 미지정·정기 적립은 KST 하루가 끝났을 때).

    무료 플랜은 15분 무요청이면 잠들어 "7일 30분 이상 중단"은 거의 항상 참이다 — 그것만으로는 경고가 상시 떠서
    아무것도 알리지 못한다. 실제로 빠진 실행만 센다.

    AUTO가 켜지기 전 날짜(`auto_enabled_at`, 없으면 `created_at`)는 보지 않고, 창 시작(또는 AUTO 시작)이 하루
    중간에 걸친 날도 보지 않는다 — 그 전 tick이 돌았는지 모른 채 남은 tick만으로 "놓침"을 판정하게 된다
    (plans/160 B2·161 B).
    """
    from app.services.alerts.calculator import is_auto_schedule_day
    from app.services.rebalancing.plan_generation import is_dca_amount_mode
    from app.utils.kst import KST

    if not outages:
        return []
    execution_time = getattr(alert, "auto_execution_time", None)
    dca = execution_time is not None and is_dca_amount_mode(alert)
    every_day = (getattr(alert, "trigger_condition", None) or "DRIFT_ONLY") == "BOTH"
    last_tick = now - _TICK  # 지금 tick은 곧 돈다
    today = now.astimezone(KST).date()
    start = window_start
    # AUTO가 켜진 시각부터 — 없으면(plans/161 B 이전 행) 생성 시각
    enabled_at = getattr(alert, "auto_enabled_at", None)
    if not isinstance(enabled_at, datetime):
        enabled_at = getattr(alert, "created_at", None)
    if isinstance(enabled_at, datetime):
        start = max(start, enabled_at if enabled_at.tzinfo else enabled_at.replace(tzinfo=UTC))
    day = start.astimezone(KST).date()
    if datetime.combine(day, time(0, 0), tzinfo=KST) < start:
        day += timedelta(days=1)
    missed: list[date] = []
    while day <= today:
        if every_day or is_auto_schedule_day(alert, day):
            if execution_time is None and day >= today:
                break
            ticks: list[datetime] = []
            t = datetime.combine(day, time(0, 0), tzinfo=KST)
            end = t + timedelta(days=1)
            complete = True
            while t < end:
                if _tick_eligible(execution_time, dca, market_groups, t):
                    if t > last_tick:
                        complete = False
                        break
                    ticks.append(t)
                t += _TICK
            if complete and ticks and all(_covered(tick, outages) for tick in ticks):
                missed.append(day)
        day += timedelta(days=1)
    return missed


def portfolio_market_groups(portfolio: Any) -> set[str]:
    """포트폴리오 항목(지수 그룹 멤버 포함)의 시장 그룹 — `missed_auto_run_days`의 `market_groups` 인자."""
    from app.services.rebalancing.order_builder import market_group

    markets = {item.market for item in portfolio.items}
    markets |= {member.market for item in portfolio.items for member in getattr(item, "members", None) or []}
    return {market_group(m) for m in markets}


def _tick_eligible(execution_time: str | None, dca: bool, market_groups: Collection[str], t: datetime) -> bool:
    """`rebalancing_auto_execution._process_one_alert`가 이 tick에 알림을 평가했을지 — 잡과 같은 조건.

    실행 시각 ±4분 창이거나 정기 적립의 늦은 창(plans/163 A1)이어야 한다. 일반 AUTO는 장(국내·미국) 하나가 열려
    있어야 하고(잡 진입 조건), 시각 미지정은 포트폴리오 시장이 열려 있어야 평가된다. 정기 적립은 시장 조건이 없다 —
    닫힌 시장 몫의 leg는 다음 개장까지 기한을 미룬다(plans/165 A·169 A).
    """
    from app.utils.market_hours import (
        is_alert_execution_time,
        is_auto_execution_due,
        is_korean_market_open,
        is_us_market_open,
    )

    if not (dca or is_korean_market_open(t) or is_us_market_open(t)):
        return False
    in_window = is_alert_execution_time(execution_time, t)
    late = dca and not in_window and is_auto_execution_due(execution_time, t)
    if not (in_window or late):
        return False
    if execution_time is not None:
        return True
    return ("KR" in market_groups and is_korean_market_open(t)) or ("US" in market_groups and is_us_market_open(t))
