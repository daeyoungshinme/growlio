"""배당 내역 종목 값 정규화 — ticker는 종목코드, 표시용 이름은 ticker_name(plans/186).

구버전 앱·다른 입력 경로가 종목명을 ticker로 보내도 같은 계좌(계좌 미지정이면 사용자의 활성 계좌) 현재 보유 종목과
이름이 맞으면 코드로 바꾼다. 보유에 없는 값(판 종목·직접 입력)은 보낸 그대로 둔다.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import AssetAccount, Position


async def resolve_dividend_ticker(
    db: AsyncSession,
    user_id: uuid.UUID,
    account_id: uuid.UUID | None,
    ticker: str | None,
    ticker_name: str | None,
) -> tuple[str | None, str | None]:
    """(종목코드, 종목명)을 돌려준다. 코드가 보유 종목이면 이름이 비었을 때 보유 이름으로 채운다."""
    value = (ticker or "").strip()
    name = (ticker_name or "").strip() or None
    if not value:
        return None, None

    stmt = (
        select(Position.ticker, Position.name)
        .join(AssetAccount, AssetAccount.id == Position.account_id)
        .where(
            AssetAccount.user_id == user_id,
            Position.snapshot_id.is_(None),
            (Position.ticker == value) | (Position.name == value),
        )
        .order_by(Position.ticker)
    )
    if account_id is not None:
        stmt = stmt.where(Position.account_id == account_id)
    else:
        stmt = stmt.where(AssetAccount.is_active == True)
    rows = (await db.execute(stmt)).all()

    by_code = next((r for r in rows if r.ticker == value), None)
    if by_code is not None:
        return value, name or (by_code.name or None)
    by_name = next((r for r in rows if r.name == value), None)
    if by_name is not None:
        return by_name.ticker, name or value
    return value, name
