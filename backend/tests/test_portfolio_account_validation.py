"""포트폴리오 계좌 검증 — 삭제(비활성) 계좌는 새로 연결하지 못한다 (plans/159 A5)."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.exceptions import BadRequestError
from app.services.portfolio.portfolio_crud_service import validate_owned_account_ids


def _db(rows: list[tuple[uuid.UUID, bool]]) -> AsyncMock:
    db = AsyncMock()
    result = MagicMock()
    result.all.return_value = rows
    db.execute = AsyncMock(return_value=result)
    return db


async def test_active_owned_accounts_pass():
    aid = uuid.uuid4()
    await validate_owned_account_ids(_db([(aid, True)]), uuid.uuid4(), [aid])


async def test_inactive_account_is_rejected():
    aid = uuid.uuid4()
    with pytest.raises(BadRequestError, match=str(aid)):
        await validate_owned_account_ids(_db([(aid, False)]), uuid.uuid4(), [aid])


async def test_inactive_but_already_linked_account_does_not_block_save():
    # 소프트 삭제라 기존 연결이 남는다 — 편집기가 다시 보내도 저장은 된다(빼면 범위가 전체 계좌로 넓어질 수 있음)
    kept, other = uuid.uuid4(), uuid.uuid4()
    await validate_owned_account_ids(
        _db([(kept, False), (other, True)]), uuid.uuid4(), [kept, other], already_linked={kept}
    )


async def test_unowned_account_is_rejected():
    with pytest.raises(BadRequestError):
        await validate_owned_account_ids(_db([]), uuid.uuid4(), [uuid.uuid4()])
