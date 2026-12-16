"""키움 환전 내역 조회(plans/229) — 평균 환전 환율 계산용. 환전 주문은 하지 않는다.

국내 거래내역 kt00015의 `tp=F`(환전). 실계좌로 확인한 사실(2026-12-16):

- 조회 기간은 **1년 이내**(넘으면 501058). 같은 TR을 연달아 부르면 429라 해마다 1초씩 띄운다.
- 방향은 `io_tp_nm`("외화매수"·"외화매도"). 적요는 "원화주문 외화매수"처럼 앞말이 붙는다(이것도 환전이다).
- 달러는 `fc_trde_amt`, 원화는 `trde_amt`. `trde_unit`이 적용 환율이다.
- 미국 거래내역(ust21100)에는 환전이 오지 않는다.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from app.exceptions import BalanceResponseError
from app.kiwoom.balance import _parse_num
from app.kiwoom.history import fetch_domestic_rows
from app.providers.base import FxConversion

_FX_TP = "F"
# 키움 온라인 해외주식 이용자의 첫 환전보다 앞이면 된다 — 지난 해는 한 번만 읽고 저장한다
_FIRST_YEAR = 2010
_CALL_GAP_SECONDS = 1.0
# 연말 거래가 늦게 올라올 수 있어, 해가 바뀌고 이만큼 지나야 그 해를 확정으로 본다
_SETTLE_DAYS = 10
_SIDES = {"외화매수": "BUY", "외화매도": "SELL"}


def _text(row: dict[str, Any], key: str) -> str:
    return str(row.get(key) or "").strip()


def parse_conversions(rows: list[dict[str, Any]]) -> list[FxConversion]:
    """달러 환전만 시간순으로. 모르는 구분은 평균을 조용히 틀리게 하므로 raise."""
    ordered: list[tuple[tuple[str, str, str], FxConversion]] = []
    for row in rows:
        if _text(row, "crnc_cd").upper() != "USD":
            continue
        label = _text(row, "io_tp_nm")
        side = "CANCEL" if "취소" in label or "취소" in _text(row, "rmrk_nm") else _SIDES.get(label)
        if side is None:
            raise BalanceResponseError(f"키움 환전 구분을 알 수 없습니다: {label!r}")
        order = (_text(row, "trde_dt"), _text(row, "proc_tm"), _text(row, "trde_no"))
        usd, krw = abs(_parse_num(row.get("fc_trde_amt"))), abs(_parse_num(row.get("trde_amt")))
        ordered.append((order, FxConversion(side=side, usd=usd, krw=krw)))
    return [conversion for _, conversion in sorted(ordered, key=lambda item: item[0])]


def dump_closed(through_year: int, conversions: Sequence[FxConversion]) -> str:
    return json.dumps({"through": through_year, "rows": [[c.side, c.usd, c.krw] for c in conversions]})


def load_closed(raw: str | None) -> tuple[int, list[FxConversion]]:
    """저장해 둔 (확정한 마지막 해, 그때까지의 환전). 없으면 처음부터 읽게 한다."""
    if not raw:
        return _FIRST_YEAR - 1, []
    data = json.loads(raw)
    return int(data["through"]), [FxConversion(side=s, usd=u, krw=k) for s, u, k in data["rows"]]


async def get_conversions(
    access_token: str, today: date, through_year: int, closed: Sequence[FxConversion]
) -> tuple[list[FxConversion], int, list[FxConversion]]:
    """(전체 환전, 새로 확정한 마지막 해, 그 해까지의 환전). 이미 확정한 해는 다시 부르지 않는다."""
    everything, settled = list(closed), list(closed)
    settled_year = through_year
    for year in range(through_year + 1, today.year + 1):
        if year > through_year + 1:
            await asyncio.sleep(_CALL_GAP_SECONDS)
        end = date(year, 12, 31)
        rows = await fetch_domestic_rows(access_token, date(year, 1, 1), min(end, today), tp=_FX_TP, is_mock=False)
        everything += parse_conversions(rows)
        if today > end + timedelta(days=_SETTLE_DAYS):
            settled_year, settled = year, list(everything)
    return everything, settled_year, settled
