"""환전 내역 이어 읽기 — 확정 저장과 이어 조회(plans/230)."""

import json
from datetime import date
from unittest.mock import AsyncMock, patch

from app.providers._fx_history import FIRST_DAY, read_fx_history
from app.providers.base import FxConversion

_MOD = "app.providers._fx_history"
_TODAY = date(2026, 12, 16)
_OLD, _NEW = FxConversion("BUY", 100, 130_000), FxConversion("BUY", 50, 67_000)


async def _read(stored, recent, today=_TODAY):
    read = AsyncMock(return_value=recent)
    with (
        patch(f"{_MOD}.get_durable", AsyncMock(return_value=stored and json.dumps(stored))),
        patch(f"{_MOD}.set_durable", AsyncMock()) as save,
        patch(f"{_MOD}.release_read_connection", AsyncMock()),
    ):
        result = await read_fx_history(AsyncMock(), "k", today, read)
    saved = json.loads(save.await_args.args[2]) if save.await_count else None
    return result, read.await_args.args[0], saved


async def test_first_read_takes_everything_and_settles_only_old_rows():
    result, start, saved = await _read(None, [(date(2026, 12, 6), _OLD), (date(2026, 12, 7), _NEW)])
    assert (result, start) == ([_OLD, _NEW], FIRST_DAY)
    assert saved == {"through": "2026-12-06", "rows": [["BUY", 100, 130_000]]}


async def test_next_read_continues_after_settled_day_without_saving_each_time():
    stored = {"through": "2026-12-06", "rows": [["BUY", 100, 130_000]]}
    result, start, saved = await _read(stored, [(date(2026, 12, 7), _NEW)])
    assert (result, start, saved) == ([_OLD, _NEW], date(2026, 12, 7), None)


async def test_settled_part_grows_once_enough_days_pass():
    stored = {"through": "2026-12-06", "rows": [["BUY", 100, 130_000]]}
    _, _, saved = await _read(stored, [(date(2026, 12, 7), _NEW)], today=date(2027, 1, 15))
    assert (saved["through"], len(saved["rows"])) == ("2027-01-05", 2)


async def test_reads_year_unit_saved_by_plan_229():
    result, start, _ = await _read({"through": 2025, "rows": [["BUY", 100, 130_000]]}, [])
    assert (result, start) == ([_OLD], date(2026, 1, 1))


async def test_rows_round_trip_equals_single_full_read():
    rows = [(date(2026, m, 1), FxConversion("BUY", 10 * m, 13_000 * m)) for m in range(1, 13)]
    full, _, saved = await _read(None, rows)
    through = date.fromisoformat(saved["through"])
    again, _, _ = await _read(saved, [r for r in rows if r[0] > through])
    assert again == full
