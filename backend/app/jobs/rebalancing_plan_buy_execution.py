"""리밸런싱 대기 플랜 실행 Job — 1분 간격, 대기시간이 지난 BUY leg와 승인만 기록된(APPROVED) leg를 실행한다."""

from __future__ import annotations

import structlog

from app.core.cache_store import get_cache_store
from app.core.database import AsyncSessionLocal
from app.services.rebalancing.plan_service import execute_approved_legs, execute_due_buy_legs
from app.utils.cache_keys import TTL_JOB_LOCK_REBALANCING_PLAN_BUY
from app.utils.inproc_lock import inproc_lock

logger = structlog.get_logger()


async def run_rebalancing_plan_buy_execution() -> None:
    """1분 간격 실행 — deadline_at이 지난 PENDING 매수 leg를 실행한다.

    buy_wait_minutes가 최소 1분까지 허용되므로, 5분 간격 잡이면 약속한 대기시간보다
    최대 5분 더 늦어질 수 있어 1분 간격으로 촘촘히 확인한다. 시장(KR/US) 개장 여부는
    leg별로 `execute_due_buy_legs()` 내부에서 판단한다 — 여기서 일괄 차단하지 않는다.
    """
    cache = await get_cache_store()
    async with inproc_lock(
        cache, "rebalancing_plan_buy_execution_lock", ttl=TTL_JOB_LOCK_REBALANCING_PLAN_BUY
    ) as acquired:
        if not acquired:
            return
        async with AsyncSessionLocal() as db:
            count = await execute_due_buy_legs(db, cache)
            if count:
                logger.info("rebalancing_plan_buy_execution_done", count=count)
            # 운영에서 승인만 기록된 키움 leg(plans/174 A) — 키움을 부를 수 있는 서버가 실행한다
            approved = await execute_approved_legs(db, cache)
            if approved:
                logger.info("rebalancing_plan_approved_execution_done", count=approved)
