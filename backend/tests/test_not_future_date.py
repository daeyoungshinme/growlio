"""입출금·매매·nestlio 입출금의 미래 날짜 거부 (plans/159 A4)."""

from __future__ import annotations

import uuid
from datetime import date
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.schemas.external import ExternalTransactionCreate
from app.schemas.transaction import TransactionCreate, TransactionUpdate

_TODAY = date(2026, 11, 29)


@pytest.fixture(autouse=True)
def _fixed_today():
    with patch("app.schemas._validators.today_kst", return_value=_TODAY):
        yield


def _create(day: date) -> dict:
    return {"transaction_type": "DEPOSIT", "amount": 10_000, "transaction_date": day.isoformat()}


def test_transaction_create_accepts_today_rejects_tomorrow():
    assert TransactionCreate(**_create(_TODAY)).transaction_date == _TODAY
    with pytest.raises(ValidationError, match="미래 날짜"):
        TransactionCreate(**_create(date(2026, 11, 30)))


def test_transaction_update_rejects_future_but_allows_omitted():
    assert TransactionUpdate(amount=5000).transaction_date is None
    with pytest.raises(ValidationError, match="미래 날짜"):
        TransactionUpdate(transaction_date=date(2062, 1, 1))


def test_external_transaction_rejects_future():
    with pytest.raises(ValidationError, match="미래 날짜"):
        ExternalTransactionCreate(account_id=uuid.uuid4(), **_create(date(2026, 12, 1)))
