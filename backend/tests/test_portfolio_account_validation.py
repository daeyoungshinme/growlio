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


async def test_allow_inactive_accepts_owned_deleted_account_only():
    """지수 그룹 제안(읽기 전용)은 편집기가 보내는 삭제된 연결 계좌도 받는다 (plans/160 B1)."""
    deleted = uuid.uuid4()
    await validate_owned_account_ids(_db([(deleted, False)]), uuid.uuid4(), [deleted], allow_inactive=True)
    with pytest.raises(BadRequestError):
        await validate_owned_account_ids(_db([]), uuid.uuid4(), [uuid.uuid4()], allow_inactive=True)


def test_index_group_suggestions_route_accepts_deleted_linked_account():
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    from app.schemas.portfolio import IndexGroupSuggestionResponse
    from tests.api_helpers import make_mock_db, make_user, setup_app

    deleted = uuid.uuid4()
    db = make_mock_db()
    db.execute.return_value.all.return_value = [(deleted, False)]
    app = setup_app(make_user(), db)
    try:
        with patch(
            "app.api.v1.portfolios.get_index_group_suggestions",
            new=AsyncMock(return_value=IndexGroupSuggestionResponse(groups=[])),
        ):
            resp = TestClient(app).get(f"/api/v1/portfolios/index-group-suggestions?account_ids={deleted}")
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 200
