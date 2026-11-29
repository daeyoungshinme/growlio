"""화면 사용 횟수 일 집계 (plans/158 C) — 저장과 기간 요약. 외부로 보내지 않는다."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.usage import UsageDaily
from app.utils.kst import today_kst

# 사용자·하루당 화면 키 수 상한 — 실제 화면·도구는 수십 개다. 넘는 새 키는 버리고 이미 있는 키는 계속 센다(plans/159 C4)
MAX_SCREENS_PER_DAY = 200


async def record_usage(db: AsyncSession, user_id: uuid.UUID, counts: dict[str, int], day: date | None = None) -> None:
    """화면별 횟수를 그날 행에 더한다. 같은 키를 동시에 올려도 행 잠금 순서가 같도록 키 순으로 넣는다."""
    if not counts:
        return
    day = day or today_kst()
    existing = set(
        (
            await db.execute(select(UsageDaily.screen).where(UsageDaily.user_id == user_id, UsageDaily.day == day))
        ).scalars()
    )
    room = MAX_SCREENS_PER_DAY - len(existing)
    kept: dict[str, int] = {}
    for screen in sorted(counts):
        if screen in existing:
            kept[screen] = counts[screen]
        elif room > 0:
            kept[screen] = counts[screen]
            room -= 1
    counts = kept
    if not counts:
        return
    rows = [{"user_id": user_id, "day": day, "screen": screen, "count": n} for screen, n in sorted(counts.items())]
    stmt = insert(UsageDaily).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[UsageDaily.user_id, UsageDaily.day, UsageDaily.screen],
        set_={"count": UsageDaily.count + stmt.excluded.count},
    )
    await db.execute(stmt)
    await db.commit()


async def summarize_usage(db: AsyncSession, user_id: uuid.UUID, days: int) -> list[tuple[str, int, int, date]]:
    """최근 `days`일 화면별 (화면, 합계, 사용한 날 수, 마지막 날) — 합계 내림차순."""
    since = today_kst() - timedelta(days=days - 1)
    total = func.sum(UsageDaily.count)
    rows = (
        await db.execute(
            select(UsageDaily.screen, total, func.count(), func.max(UsageDaily.day))
            .where(UsageDaily.user_id == user_id, UsageDaily.day >= since)
            .group_by(UsageDaily.screen)
            .order_by(total.desc(), UsageDaily.screen)
        )
    ).all()
    return [(screen, int(t), int(d), last) for screen, t, d, last in rows]
