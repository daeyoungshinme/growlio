from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import AssetAccount


async def get_owned_account(account_id: UUID, user_id: UUID, db: AsyncSession) -> AssetAccount:
    account = await db.scalar(
        select(AssetAccount).where(
            AssetAccount.id == account_id,
            AssetAccount.user_id == user_id,
            AssetAccount.is_active == True,
        )
    )
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="계좌를 찾을 수 없습니다")
    return account


async def check_optional_account(account_id: UUID | None, user_id: UUID, db: AsyncSession) -> None:
    """선택 `account_id` 필터 검사 — 지정했으면 내 활성 계좌여야 한다(남의·없는 계좌는 404).

    서비스 SQL이 user_id로 걸러 데이터는 새지 않지만, 빈 결과 대신 404로 맞추고 임의 UUID마다 캐시 키가
    늘지 않게 한다. None(전체 통합)은 통과."""
    if account_id is not None:
        await get_owned_account(account_id, user_id, db)
