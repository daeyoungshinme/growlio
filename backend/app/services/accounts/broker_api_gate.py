"""이 서버가 호출하지 않는 증권사 API 판정 — DB가 아니라 서버 설정이라 같은 계좌도 서버마다 다르다.

키움은 등록한 IP에서만 호출된다(8050). 고정 IP가 없는 운영(Render)은 `KIWOOM_SYNC_ENABLED=false`로 두고,
같은 DB를 쓰는 로컬 PC 서버가 키움 동기화·주문을 맡는다. 운영이 키움을 부르면 실패가 기록되고 실패 알림이 나가며,
AUTO leg는 어느 서버가 먼저 잡느냐에 따라 성공·실패가 갈린다 — 동기화·주문·취소·잔고·키 확인 모두 여기서 거른다.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.exceptions import ConflictError
from app.models.asset import AssetAccount

BROKER_ORDER_PAUSED_MESSAGE = "이 서버에서는 키움 주문을 할 수 없어요(IP 미등록). 로컬 PC에서 실행해 주세요."
BROKER_QUERY_PAUSED_MESSAGE = "이 서버에서는 키움 계좌를 조회할 수 없어요(IP 미등록). 로컬 PC에서 확인해 주세요."
BROKER_VERIFY_PAUSED_MESSAGE = "이 서버에서는 키움 키를 확인할 수 없어요(IP 미등록). 로컬 PC에서 확인해 주세요."


# 운영이 부르지 않아 로컬 PC 서버가 맡는 연동 방식 — `SCHEDULER_SCOPE=broker` 서버의 정기 동기화 대상
LOCAL_ONLY_DATA_SOURCES = frozenset({"KIWOOM_API"})


def _paused_data_sources() -> frozenset[str]:
    return frozenset() if settings.kiwoom_sync_enabled else LOCAL_ONLY_DATA_SOURCES


def scheduled_sync_data_sources(sources: Iterable[str]) -> frozenset[str]:
    """정기 동기화 잡이 이 서버에서 동기화할 연동 방식. `broker` 범위(로컬 PC)는 운영이 못 부르는 것만 —
    나머지는 운영이 이미 동기화한다(같은 계좌를 두 서버가 동기화하면 토큰 발급·스냅샷 쓰기만 겹친다)."""
    allowed = frozenset(sources)
    return allowed & LOCAL_ONLY_DATA_SOURCES if settings.scheduler_scope == "broker" else allowed


def broker_api_pause_active() -> bool:
    """이 서버가 부르지 않는 증권사가 하나라도 있는지 — 없으면 계좌 조회 없이 넘어가는 빠른 판정."""
    return bool(_paused_data_sources())


def is_data_source_paused(data_source: str) -> bool:
    """이 서버가 이 연동 방식(`data_source`)의 증권사 API를 부르지 않는지 — 계좌가 없는 키 확인용."""
    return data_source in _paused_data_sources()


def is_broker_api_paused(account: AssetAccount) -> bool:
    """이 서버가 이 계좌의 증권사 API를 부르지 않는지."""
    return broker_api_pause_active() and is_data_source_paused(account.data_source)


def ensure_broker_api_available(account: AssetAccount, message: str = BROKER_ORDER_PAUSED_MESSAGE) -> None:
    """이 서버가 부르지 않는 계좌면 409 — 증권사 호출·토큰 발급 전에 부른다."""
    if is_broker_api_paused(account):
        raise ConflictError(detail=message)


async def any_broker_api_paused(
    db: AsyncSession, user_id: uuid.UUID, account_ids: Iterable[uuid.UUID | str | None]
) -> bool:
    """사용자의 주어진 계좌 중 이 서버가 부르지 않는 계좌가 있는지. 설정이 모두 허용이면 DB를 조회하지 않는다.

    `user_id`로 한정한다 — 남의 계좌 id로 "키움 계좌인지"를 알아낼 수 없게(소유 검증은 호출부의 다음 단계).
    """
    sources = _paused_data_sources()
    if not sources:
        return False
    ids: set[uuid.UUID] = set()
    for raw in account_ids:
        if raw is None:
            continue
        try:
            ids.add(raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw)))
        except ValueError:
            continue
    if not ids:
        return False
    count = await db.scalar(
        select(func.count())
        .select_from(AssetAccount)
        .where(
            AssetAccount.id.in_(ids),
            AssetAccount.user_id == user_id,
            AssetAccount.data_source.in_(sources),
        )
    )
    return bool(count)
