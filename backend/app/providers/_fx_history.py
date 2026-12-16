"""환전 내역을 이어 읽기(plans/230) — 오래된 내역은 `app_state`에 확정 저장하고 그 뒤만 증권사에 묻는다.

평균 환전 환율은 첫 환전부터의 전체 내역으로 낸다. 동기화마다 처음부터 읽으면 환전이 늘수록 느려지고
(메리츠 334건에 4초) 연속조회 상한에도 닿는다.

증권사가 오류 없이 일부만 돌려주면 그 상태가 저장돼 평균이 계속 틀린다. 그래서 저장분에 만료를 둬 주기적으로 처음부터
다시 읽는다(plans/231). 만료는 앱키를 다시 입력해 안 쓰게 된 저장분도 지운다(`app_state_sweep`).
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
# 처음부터 다시 읽는 주기. 확정분이 비었으면 잠시 빈 응답이 온 것일 수 있어 빨리 다시 읽는다
_FULL_READ_DAYS = 90
_EMPTY_KEEP_DAYS = 7


def _dump(through: date, full_read_on: date, conversions: list[FxConversion]) -> str:
    rows = [[c.side, c.usd, c.krw] for c in conversions]
    return json.dumps({"through": through.isoformat(), "full_read_on": full_read_on.isoformat(), "rows": rows})


def _load(raw: str | None) -> tuple[date, date, list[FxConversion]] | None:
    """(확정한 마지막 날, 처음부터 읽은 날, 그때까지의 환전). 읽은 날이 없는 옛 형식은 버리고 처음부터 다시 읽는다."""
    data = json.loads(raw) if raw else {}
    if "full_read_on" not in data:
        return None
    rows = [FxConversion(side=s, usd=u, krw=k) for s, u, k in data["rows"]]
    return date.fromisoformat(data["through"]), date.fromisoformat(data["full_read_on"]), rows


async def read_fx_history(
    db: AsyncSession, key: str, today: date, read: Callable[[date], Awaitable[list[DatedConversion]]]
) -> list[FxConversion]:
    """첫 환전부터 오늘까지(시간순). `read(start)`는 start부터 오늘까지의 환전을 시간순으로 준다."""
    stored = _load(await get_durable(db, key))
    await release_read_connection(db)  # 증권사 호출 동안 커넥션을 붙잡지 않는다 — 첫 조회는 수십 초 걸린다
    through, full_read_on, closed = stored or (None, today, [])
    recent = await read(through + timedelta(days=1) if through else FIRST_DAY)
    cutoff = today - timedelta(days=_SETTLE_DAYS)
    if through is None or (cutoff - through).days >= _SAVE_STEP_DAYS:
        settled = closed + [c for day, c in recent if day <= cutoff]
        keep_days = (_FULL_READ_DAYS if settled else _EMPTY_KEEP_DAYS) - (today - full_read_on).days
        await set_durable(db, key, _dump(cutoff, full_read_on, settled), ttl=max(keep_days, 1) * 86400)
    return closed + [c for _, c in recent]
