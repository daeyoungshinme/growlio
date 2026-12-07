"""배당 종목 값 정규화(resolve_dividend_ticker) — plans/186."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.dividend.ticker_label import resolve_dividend_ticker


def _db(rows):
    db = MagicMock()
    result = MagicMock()
    result.all.return_value = [SimpleNamespace(ticker=t, name=n) for t, n in rows]
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.parametrize(
    ("rows", "ticker", "name", "expected"),
    [
        # 종목명으로 보낸 구버전 앱 → 보유 종목 코드로 바꾸고 이름은 보존
        ([("005930", "삼성전자")], "삼성전자", None, ("005930", "삼성전자")),
        # 코드로 보냈고 이름이 없으면 보유 종목 이름으로 채움
        ([("005930", "삼성전자")], "005930", None, ("005930", "삼성전자")),
        # 보낸 이름이 있으면 그대로
        ([("005930", "삼성전자")], "005930", "삼성전자우", ("005930", "삼성전자우")),
        # 보유에 없는 값(판 종목·직접 입력)은 그대로
        ([], "SCHD", None, ("SCHD", None)),
        # 공백 처리
        ([], "  ", "이름", (None, None)),
        # 코드 일치가 이름 일치보다 우선
        ([("AAA", "BBB"), ("BBB", "다른 종목")], "BBB", None, ("BBB", "다른 종목")),
    ],
)
async def test_resolve(rows, ticker, name, expected):
    db = _db(rows)
    assert await resolve_dividend_ticker(db, uuid.uuid4(), uuid.uuid4(), ticker, name) == expected


async def test_empty_ticker_skips_query():
    db = _db([])
    assert await resolve_dividend_ticker(db, uuid.uuid4(), None, None, None) == (None, None)
    db.execute.assert_not_awaited()


async def test_without_account_limits_to_active_accounts():
    db = _db([])
    await resolve_dividend_ticker(db, uuid.uuid4(), None, "005930", None)
    sql = str(db.execute.await_args.args[0])
    assert "is_active" in sql
