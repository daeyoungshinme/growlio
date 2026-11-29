"""스케줄러 하트비트 — 5분마다 마지막 실행 시각을 남기고 중단 구간을 기록한다 (plans/158 A).

판정·저장은 `services/scheduler_health_service.py`. 기동 직후에도 1회 돌아 슬립 구간을 바로 기록한다.
"""

from __future__ import annotations

from app.core.database import AsyncSessionLocal
from app.core.job_runner import report_job_failure
from app.services.scheduler_health_service import record_heartbeat


async def run_scheduler_heartbeat() -> None:
    try:
        async with AsyncSessionLocal() as db:
            await record_heartbeat(db)
    except Exception as e:
        report_job_failure("scheduler_heartbeat_failed", e)
