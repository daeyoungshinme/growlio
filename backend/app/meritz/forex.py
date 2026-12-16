"""메리츠 환전 내역 조회(plans/228) — 평균 환전 환율 계산용. 환전 주문은 하지 않는다.

`GET /forex/v1/exchanges/history`(obtsd_fbnk_203r). 조회 기간은 거래일(`tr_date`) 기준이고 상한이 없다.
방향은 `mnec_clcd`(1 외화 매수·2 외화 매도·3 환전 취소), 처리 결과는 `rspn_cntt`("정상").
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.exceptions import BalanceResponseError
from app.meritz.balance import fetch_all_pages, parse_num
from app.meritz.client import MeritzApiError
from app.providers._fx_history import DatedConversion
from app.providers.base import FxConversion

MERITZ_FX_HISTORY_PATH = "/forex/v1/exchanges/history"
# 한 페이지 30건 — 첫 조회는 전체 내역이라(실계좌 11개월에 334건) 잔고용 상한(20)을 넘을 수 있다
_MAX_PAGES = 100
_NO_DATA_CODES = frozenset({"5820", "5822"})
_SIDES = {"1": "BUY", "2": "SELL", "3": "CANCEL"}


def _text(row: dict[str, Any], key: str) -> str:
    return str(row.get(key) or "").strip()


def parse_conversions(rows: list[dict[str, Any]]) -> list[DatedConversion]:
    """정상 처리된 달러 환전만 신청 순서대로. 모르는 구분 코드는 평균을 조용히 틀리게 하므로 raise."""
    ordered: list[tuple[tuple[str, str, float], DatedConversion]] = []
    for row in rows:
        if _text(row, "crcd").upper() != "USD" or _text(row, "rspn_cntt") != "정상":
            continue
        side = _SIDES.get(_text(row, "mnec_clcd"))
        if side is None:
            raise BalanceResponseError(f"메리츠 환전구분코드를 알 수 없습니다: {_text(row, 'mnec_clcd')!r}")
        order = (
            _text(row, "aplt_date") or _text(row, "tr_date"),
            _text(row, "aplt_hour"),
            parse_num(row.get("aplt_srno")),
        )
        usd, krw = abs(parse_num(row.get("frcr_tr_amt"))), abs(parse_num(row.get("tr_amt")))
        day = datetime.strptime(_text(row, "tr_date"), "%Y%m%d").date()
        ordered.append((order, (day, FxConversion(side=side, usd=usd, krw=krw))))
    return [dated for _, dated in sorted(ordered, key=lambda item: item[0])]


async def fetch_history_rows(access_token: str, start: date, end: date) -> list[dict[str, Any]]:
    """기간 안 환전 내역의 원본 행."""
    params = {"iqry_sta_date": start.strftime("%Y%m%d"), "iqry_fin_date": end.strftime("%Y%m%d")}
    try:
        return await fetch_all_pages(access_token, MERITZ_FX_HISTORY_PATH, params, max_pages=_MAX_PAGES)
    except MeritzApiError as e:
        if e.code in _NO_DATA_CODES:
            return []
        raise


async def get_conversions(access_token: str, start: date, today: date) -> list[DatedConversion]:
    return parse_conversions(await fetch_history_rows(access_token, start, today))
