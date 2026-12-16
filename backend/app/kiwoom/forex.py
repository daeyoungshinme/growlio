"""키움 환전 내역 조회(plans/229) — 평균 환전 환율 계산용. 환전 주문은 하지 않는다.

국내 거래내역 kt00015의 `tp=F`(환전). 실계좌로 확인한 사실(2026-12-16):

- 조회 기간은 **1년 이내**(넘으면 501058). 같은 TR을 연달아 부르면 429라 1초씩 띄운다.
- 방향은 `io_tp_nm`("외화매수"·"외화매도"). 적요는 "원화주문 외화매수"처럼 앞말이 붙는다(이것도 환전이다).
- 달러는 `fc_trde_amt`, 원화는 `trde_amt`. `trde_unit`이 적용 환율이다.
- 미국 거래내역(ust21100)에는 환전이 오지 않는다.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import Any

from app.exceptions import BalanceResponseError
from app.kiwoom.balance import _parse_num
from app.kiwoom.history import fetch_domestic_rows
from app.providers._fx_history import DatedConversion
from app.providers.base import FxConversion

_FX_TP = "F"
_MAX_SPAN_DAYS = 365
_CALL_GAP_SECONDS = 1.0
_SIDES = {"외화매수": "BUY", "외화매도": "SELL"}


def _text(row: dict[str, Any], key: str) -> str:
    return str(row.get(key) or "").strip()


def parse_conversions(rows: list[dict[str, Any]]) -> list[DatedConversion]:
    """달러 환전만 시간순으로. 모르는 구분은 평균을 조용히 틀리게 하므로 raise."""
    ordered: list[tuple[tuple[str, str, str], DatedConversion]] = []
    for row in rows:
        if _text(row, "crnc_cd").upper() != "USD":
            continue
        label = _text(row, "io_tp_nm")
        side = "CANCEL" if "취소" in label or "취소" in _text(row, "rmrk_nm") else _SIDES.get(label)
        if side is None:
            raise BalanceResponseError(f"키움 환전 구분을 알 수 없습니다: {label!r}")
        order = (_text(row, "trde_dt"), _text(row, "proc_tm"), _text(row, "trde_no"))
        usd, krw = abs(_parse_num(row.get("fc_trde_amt"))), abs(_parse_num(row.get("trde_amt")))
        day = datetime.strptime(order[0], "%Y%m%d").date()
        ordered.append((order, (day, FxConversion(side=side, usd=usd, krw=krw))))
    return [dated for _, dated in sorted(ordered, key=lambda item: item[0])]


async def get_conversions(access_token: str, start: date, today: date) -> list[DatedConversion]:
    """start부터 오늘까지의 환전. 조회 기간 상한 때문에 1년 이내씩 나눠 부른다."""
    rows: list[dict[str, Any]] = []
    while start <= today:
        end = min(start + timedelta(days=_MAX_SPAN_DAYS - 1), today)
        rows += await fetch_domestic_rows(access_token, start, end, tp=_FX_TP, is_mock=False)
        start = end + timedelta(days=1)
        if start <= today:
            await asyncio.sleep(_CALL_GAP_SECONDS)
    return parse_conversions(rows)
