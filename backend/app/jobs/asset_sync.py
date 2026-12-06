import structlog
from sqlalchemy import select

from app.constants import BROKER_API_DATA_SOURCES
from app.core.database import AsyncSessionLocal
from app.enums import DataSource
from app.jobs._job_helpers import peak_rss_mb
from app.models.asset import AssetAccount
from app.services.accounts.broker_api_gate import scheduled_sync_data_sources
from app.services.accounts.sync_all_service import sync_accounts
from app.services.rebalancing.plan_gates import last_accepted_order_at, needs_sync_after_order

logger = structlog.get_logger()


async def run_daily_asset_sync() -> None:
    """매일 18:00 KST — 모든 활성 계좌의 스냅샷을 저장."""
    async with AsyncSessionLocal() as db:
        sources = scheduled_sync_data_sources(DataSource)
        result = await db.execute(
            select(AssetAccount).where(AssetAccount.is_active == True, AssetAccount.data_source.in_(sources))
        )
        accounts = result.scalars().all()

    logger.info("daily_asset_sync_start", account_count=len(accounts), peak_rss_mb=peak_rss_mb())
    await sync_accounts(list(accounts), "daily_sync")
    logger.info("daily_asset_sync_done", peak_rss_mb=peak_rss_mb())


async def run_post_execution_sync() -> None:
    """평일 07:50 KST — 마지막 접수 주문이 마지막 동기화보다 뒤인 증권사 계좌만 동기화(plans/169 C1).

    AUTO 플랜은 주문이 스냅샷에 반영되기 전이면 만들지 않는다(`plan_gates`). 밤 미국장에서 체결된 계좌는 15:30
    동기화까지 막혀 오전 자동 실행이 조용히 빠졌고, 주말 동기화가 없어진 뒤로는 월요일 오전도 그랬다.
    """
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(AssetAccount).where(
                AssetAccount.is_active == True,
                AssetAccount.data_source.in_(scheduled_sync_data_sources(BROKER_API_DATA_SOURCES)),
            )
        )
        accounts = result.scalars().all()
        executed_at = await last_accepted_order_at(db, [a.id for a in accounts]) if accounts else {}

    targets = [a for a in accounts if needs_sync_after_order(executed_at.get(str(a.id)), a.last_synced_at)]
    if not targets:
        return
    logger.info("post_execution_sync_start", account_count=len(targets))
    await sync_accounts(targets, "post_execution_sync")


async def run_intraday_asset_sync() -> None:
    """매일 15:30 KST — 장 마감 직후 증권사 API(KIS/키움/토스/메리츠) 주식 계좌만 스냅샷 저장."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(AssetAccount).where(
                AssetAccount.is_active == True,
                AssetAccount.data_source.in_(scheduled_sync_data_sources(BROKER_API_DATA_SOURCES)),
            )
        )
        accounts = result.scalars().all()

    logger.info("intraday_asset_sync_start", account_count=len(accounts), peak_rss_mb=peak_rss_mb())
    await sync_accounts(list(accounts), "intraday_sync")
    logger.info("intraday_asset_sync_done", peak_rss_mb=peak_rss_mb())
