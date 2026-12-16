"""환전 내역 이어 읽기 — 확정 저장과 이어 조회(plans/230·231)."""

import json
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from app.providers._fx_history import FIRST_DAY, read_fx_history
from app.providers.base import FxConversion

_MOD = "app.providers._fx_history"
_TODAY = date(2026, 12, 16)
_OLD, _NEW = FxConversion("BUY", 100, 130_000), FxConversion("BUY", 50, 67_000)
_STORED = {"through": "2026-12-06", "full_read_on": "2026-12-16", "rows": [["BUY", 100, 130_000]]}


async def _read(stored, recent, today=_TODAY):
    read = AsyncMock(return_value=recent)
    with (
        patch(f"{_MOD}.get_durable", AsyncMock(return_value=stored and json.dumps(stored))),
        patch(f"{_MOD}.set_durable", AsyncMock()) as save,
        patch(f"{_MOD}.release_read_connection", AsyncMock()),
    ):
        result = await read_fx_history(AsyncMock(), "k", today, read)
    saved = json.loads(save.await_args.args[2]) if save.await_count else None
    ttl = save.await_args.kwargs["ttl"] if save.await_count else None
    return result, read.await_args.args[0], saved, ttl


async def test_first_read_takes_everything_and_settles_only_old_rows():
    result, start, saved, _ = await _read(None, [(date(2026, 12, 6), _OLD), (date(2026, 12, 7), _NEW)])
    assert (result, start) == ([_OLD, _NEW], FIRST_DAY)
    assert saved == _STORED


async def test_next_read_continues_after_settled_day_without_saving_each_time():
    result, start, saved, _ = await _read(_STORED, [(date(2026, 12, 7), _NEW)])
    assert (result, start, saved) == ([_OLD, _NEW], date(2026, 12, 7), None)


async def test_settled_part_grows_once_enough_days_pass():
    _, _, saved, _ = await _read(_STORED, [(date(2026, 12, 7), _NEW)], today=date(2027, 1, 15))
    assert (saved["through"], len(saved["rows"])) == ("2027-01-05", 2)


async def test_old_format_is_read_again_from_the_start():
    for old in ({"through": 2025, "rows": []}, {"through": "2026-12-06", "rows": []}):
        _, start, saved, _ = await _read(old, [])
        assert (start, saved["full_read_on"]) == (FIRST_DAY, "2026-12-16")


@pytest.mark.parametrize(
    ("stored", "recent", "today", "days"),
    [
        (None, [(date(2026, 1, 5), _OLD)], _TODAY, 90),
        # 빈 응답이 잠깐 온 것일 수 있다 — 확정분이 비면 빨리 다시 읽는다
        (None, [], _TODAY, 7),
        (None, [(date(2026, 12, 15), _NEW)], _TODAY, 7),
        # 이어 저장해도 처음부터 읽은 날로부터 90일은 늘어나지 않는다
        (_STORED, [(date(2026, 12, 7), _NEW)], date(2027, 1, 15), 60),
    ],
)
async def test_stored_part_expires_so_bad_reads_heal(stored, recent, today, days):
    _, _, _, ttl = await _read(stored, recent, today)
    assert ttl == days * 86400


async def test_rows_round_trip_equals_single_full_read():
    rows = [(date(2026, m, 1), FxConversion("BUY", 10 * m, 13_000 * m)) for m in range(1, 13)]
    full, _, saved, _ = await _read(None, rows)
    through = date.fromisoformat(saved["through"])
    again, _, _, _ = await _read(saved, [r for r in rows if r[0] > through])
    assert again == full
