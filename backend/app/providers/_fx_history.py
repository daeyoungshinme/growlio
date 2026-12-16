"""환전 내역을 이어 읽기(plans/230) — 오래된 내역은 `app_state`에 확정 저장하고 그 뒤만 증권사에 묻는다.

평균 환전 환율은 첫 환전부터의 전체 내역으로 낸다. 동기화마다 처음부터 읽으면 환전이 늘수록 느려지고
(메리츠 334건에 4초) 연속조회 상한에도 닿는다.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import release_read_connection
from app.providers.base import FxConversion
from app.utils.durable_state import get_durable, set_durable

type DatedConversion = tuple[date, FxConversion]

# 온라인 해외주식 이용자의 첫 환전보다 앞이면 된다
FIRST_DAY = date(2010, 1, 1)
# 늦게 올라오거나 바뀌는 행이 있을 수 있어 이만큼 지나야 확정으로 본다
_SETTLE_DAYS = 10
# 확정 저장은 이만큼 쌓였을 때만 — 동기화마다 쓰지 않는다
_SAVE_STEP_DAYS = 30


def _dump(through: date, conversions: list[FxConversion]) -> str:
    return json.dumps({"through": through.isoformat(), "rows": [[c.side, c.usd, c.krw] for c in conversions]})


def _load(raw: str | None) -> tuple[date | None, list[FxConversion]]:
    if not raw:
        return None, []
    data = json.loads(raw)
    through = data["through"]
    # plans/229가 저장한 키움 값은 해(정수) 단위다
    day = date(through, 12, 31) if isinstance(through, int) else date.fromisoformat(through)
    return day, [FxConversion(side=s, usd=u, krw=k) for s, u, k in data["rows"]]


async def read_fx_history(
    db: AsyncSession, key: str, today: date, read: Callable[[date], Awaitable[list[DatedConversion]]]
) -> list[FxConversion]:
    """첫 환전부터 오늘까지(시간순). `read(start)`는 start부터 오늘까지의 환전을 시간순으로 준다."""
    through, closed = _load(await get_durable(db, key))
    await release_read_connection(db)  # 증권사 호출 동안 커넥션을 붙잡지 않는다 — 첫 조회는 수십 초 걸린다
    recent = await read(through + timedelta(days=1) if through else FIRST_DAY)
    cutoff = today - timedelta(days=_SETTLE_DAYS)
    if through is None or (cutoff - through).days >= _SAVE_STEP_DAYS:
        await set_durable(db, key, _dump(cutoff, closed + [c for day, c in recent if day <= cutoff]))
    return closed + [c for _, c in recent]
