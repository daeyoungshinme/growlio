"""알림 수신함(plans/261 D) — 발송 이력 + "새 알림" 판정.

읽음은 행마다 두지 않고 사용자별 마지막 확인 시각(`UserSettings.alerts_seen_at`) 하나로 판정한다 —
그보다 늦게 저장된 이력이 새 알림이다. 확인 기록이 없는 사용자는 최근 `UNSEEN_DEFAULT_DAYS`일만 새 알림으로
센다(기능을 켠 날 옛 이력 전체에 점이 뜨지 않게).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.alert import AlertHistory
from app.models.user import UserSettings
from app.services._settings_queries import get_or_create_settings

UNSEEN_DEFAULT_DAYS = 7
# 미확인 수는 배지용이라 이만큼까지만 센다("99+")
UNREAD_COUNT_CAP = 100


async def _seen_since(db: AsyncSession, user_id: uuid.UUID) -> datetime:
    seen_at = await db.scalar(select(UserSettings.alerts_seen_at).where(UserSettings.user_id == user_id))
    return seen_at or datetime.now(UTC) - timedelta(days=UNSEEN_DEFAULT_DAYS)


async def list_inbox(
    user_id: uuid.UUID,
    db: AsyncSession,
    *,
    skip: int = 0,
    limit: int = 50,
    alert_type: str | None = None,
) -> list[dict[str, Any]]:
    """발송 이력(최신순)과 행마다 `unread` — 화면이 링크는 `push_type`(없으면 `alert_type`)·`push_data`로 해석한다."""
    since = await _seen_since(db, user_id)
    rows = (
        (
            await db.execute(
                select(AlertHistory)
                .where(
                    AlertHistory.user_id == user_id,
                    *([AlertHistory.alert_type == alert_type] if alert_type else []),
                )
                .order_by(AlertHistory.created_at.desc())
                .offset(skip)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": r.id,
            "alert_type": r.alert_type,
            "message": r.message,
            "created_at": r.created_at,
            "push_type": r.push_type,
            "push_data": r.push_data,
            "unread": r.created_at > since,
        }
        for r in rows
    ]


async def count_unread(user_id: uuid.UUID, db: AsyncSession) -> int:
    """새 알림 수(최대 `UNREAD_COUNT_CAP`) — 인덱스 (user_id, created_at)만 읽는다."""
    since = await _seen_since(db, user_id)
    capped = (
        select(AlertHistory.id)
        .where(AlertHistory.user_id == user_id, AlertHistory.created_at > since)
        .limit(UNREAD_COUNT_CAP)
        .subquery()
    )
    return int(await db.scalar(select(func.count()).select_from(capped)) or 0)


async def mark_seen(user_id: uuid.UUID, db: AsyncSession) -> datetime:
    """지금까지 온 알림을 모두 확인한 것으로 — 여러 번 불러도 같다(시각만 앞으로)."""
    row = await get_or_create_settings(db, user_id)
    now = datetime.now(UTC)
    if row.alerts_seen_at is None or row.alerts_seen_at < now:
        row.alerts_seen_at = now
    await db.commit()
    return row.alerts_seen_at
