"""키움 거래내역 조회 — 입출금·배당·이자만 골라낸다(plans/203).

- 국내 kt00015(위탁종합거래내역, /api/dostk/acnt): `tp=1` 입출금, `tp=0` 전체에서 배당·이자를 적요로 판별한다.
  배당 전용 구분 코드가 없어서다. 원화 행만 쓴다 — 해외 상품 행은 미국 전용 조회(ust21100)와 겹친다.
- 미국 ust21100(미국주식 거래내역, /api/us/acnt): `tp=1` 입출금, `tp=8` 배당금입금.

요청·응답 필드는 키움 공식 예제(Kiwoom-Securities/Kiwoom-REST-API, examples/국내주식/계좌·미국주식/계좌) 기준이다.
실계좌 응답은 scripts/probe_broker_transactions.py로 확인한다 — 판별 문자열이 다르면 여기만 고친다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import structlog

from app.kiwoom.balance import _fetch_list_pages, _parse_num, _strip_ticker_prefix
from app.kiwoom.client import auth_headers

logger = structlog.get_logger()

API_ID_DOMESTIC_TRANSACTIONS = "kt00015"  # 위탁종합거래내역요청
API_ID_OVERSEAS_TRANSACTIONS = "ust21100"  # 미국주식 거래내역

_DOMESTIC_PATH = "/api/dostk/acnt"
_OVERSEAS_PATH = "/api/us/acnt"
_DOMESTIC_LIST_KEY = "trst_ovrl_trde_prps_array"
_OVERSEAS_LIST_KEY = "result_list"

# 한 번에 조회하는 최대 기간 — 연속조회 상한(20쪽)에 닿지 않게 긴 기간은 나눠 부른다
_CHUNK_DAYS = 31

_DIVIDEND_WORDS = ("배당", "분배금")
_INTEREST_WORDS = ("이용료", "이자")
# 돈이 아니라 주식이 들어오는 권리(주식배당·무상)는 입출금·배당이 아니다
_NON_CASH_WORDS = ("주식배당", "무상", "입고", "출고")


@dataclass(frozen=True)
class KiwoomCashRow:
    """키움 거래내역 한 줄을 입출금·배당·이자로 분류한 결과. amount는 원래 통화, 항상 양수."""

    kind: str  # DEPOSIT | WITHDRAWAL | DIVIDEND | INTEREST
    day: date
    amount: float
    currency: str  # KRW | USD
    ticker: str | None
    ticker_name: str | None
    broker_key: str


def _chunks(start: date, end: date) -> list[tuple[date, date]]:
    out: list[tuple[date, date]] = []
    cur = start
    while cur <= end:
        last = min(cur + timedelta(days=_CHUNK_DAYS - 1), end)
        out.append((cur, last))
        cur = last + timedelta(days=1)
    return out


def _parse_day(raw: Any) -> date | None:
    text = str(raw or "").strip()
    try:
        return datetime.strptime(text[:8], "%Y%m%d").date()
    except ValueError:
        return None


def _key(*parts: Any) -> str:
    return hashlib.sha256("|".join(str(p or "").strip() for p in parts).encode()).hexdigest()


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def _classify(label: str, io_label: str) -> str | None:
    """적요·거래종류 문자열과 입출 구분으로 유형을 고른다. 고르지 못하면 None(버린다)."""
    if _has(label, _NON_CASH_WORDS):
        return None
    if _has(label, _DIVIDEND_WORDS):
        return "DIVIDEND"
    if _has(label, _INTEREST_WORDS):
        return "INTEREST"
    if "출금" in io_label or "출금" in label:
        return "WITHDRAWAL"
    if "입금" in io_label or "입금" in label:
        return "DEPOSIT"
    return None


def _amount(row: dict[str, Any], *fields: str) -> float:
    """정산금액(세금·수수료를 뺀 실제 입금액)을 먼저 쓰고, 없으면 거래금액."""
    for f in fields:
        value = abs(_parse_num(row.get(f)))
        if value > 0:
            return value
    return 0.0


def parse_domestic_rows(rows: list[dict[str, Any]], *, cash_flow_only: bool) -> list[KiwoomCashRow]:
    """kt00015 행 → 분류 결과.

    cash_flow_only=True(`tp=1` 조회): 입출금 행. 배당·이자처럼 보이는 행은 버린다 — `tp=0` 조회에서 따로 잡는다.
    cash_flow_only=False(`tp=0` 조회): 배당·이자만 고른다.
    """
    out: list[KiwoomCashRow] = []
    for row in rows:
        currency = str(row.get("crnc_cd") or "KRW").strip() or "KRW"
        if currency != "KRW":
            continue  # 해외 상품 행 — ust21100에서 가져온다
        day = _parse_day(row.get("trde_dt"))
        label = f"{row.get('trde_kind_nm') or ''} {row.get('rmrk_nm') or ''}"
        kind = _classify(label, str(row.get("io_tp_nm") or ""))
        if day is None or kind is None:
            continue
        if cash_flow_only != (kind in ("DEPOSIT", "WITHDRAWAL")):
            continue
        amount = _amount(row, "exct_amt", "trde_amt")
        if amount <= 0:
            continue
        stk_cd = _strip_ticker_prefix(str(row.get("stk_cd") or "").strip()) or None
        out.append(
            KiwoomCashRow(
                kind=kind,
                day=day,
                amount=amount,
                currency="KRW",
                ticker=stk_cd if kind == "DIVIDEND" else None,
                ticker_name=(str(row.get("stk_nm") or "").strip() or None) if kind == "DIVIDEND" else None,
                # 예수금잔고(entra_remn)가 같은 날 같은 금액 두 건을 가른다 — 두 조회(tp=0·1)에서 같은 키가 나온다
                broker_key=_key(
                    "kiwoom-kr",
                    row.get("trde_dt"),
                    row.get("trde_kind_nm"),
                    row.get("rmrk_nm"),
                    row.get("trde_amt"),
                    row.get("exct_amt"),
                    row.get("entra_remn"),
                    row.get("stk_cd"),
                ),
            )
        )
    return out


def parse_overseas_rows(rows: list[dict[str, Any]], *, dividend: bool) -> list[KiwoomCashRow]:
    """ust21100 행 → 분류 결과. dividend=True면 `tp=8`(배당금입금) 조회 결과다."""
    out: list[KiwoomCashRow] = []
    for row in rows:
        day = _parse_day(row.get("deal_dt"))
        label = str(row.get("deal_kind_nm") or "")
        if day is None:
            continue
        classified = "DIVIDEND" if dividend else _classify(label, label)
        if classified is None or (not dividend and classified not in ("DEPOSIT", "WITHDRAWAL")):
            continue
        kind: str = classified
        amount = _amount(row, "exct_amt", "deal_amt")
        if amount <= 0:
            continue
        ticker = str(row.get("stk_cd") or "").strip() or None
        name = str(row.get("stk_nm") or "").strip() or None
        out.append(
            KiwoomCashRow(
                kind=kind,
                day=day,
                amount=amount,
                currency=str(row.get("crnc_cd") or "USD").strip() or "USD",
                ticker=(ticker or name) if kind == "DIVIDEND" else None,
                ticker_name=name if kind == "DIVIDEND" else None,
                broker_key=_key(
                    "kiwoom-us",
                    row.get("deal_dt"),
                    label,
                    row.get("deal_amt"),
                    row.get("exct_amt"),
                    row.get("entra_remn"),
                    row.get("stk_nm"),
                ),
            )
        )
    return out


async def _domestic(access_token: str, start: date, end: date, tp: str, *, is_mock: bool) -> list[dict[str, Any]]:
    _first, rows = await _fetch_list_pages(
        _DOMESTIC_PATH,
        is_mock=is_mock,
        headers=auth_headers(access_token, API_ID_DOMESTIC_TRANSACTIONS),
        body={
            "strt_dt": start.strftime("%Y%m%d"),
            "end_dt": end.strftime("%Y%m%d"),
            "tp": tp,
            "stk_cd": "",
            "crnc_cd": "",
            "gds_tp": "0",
            "frgn_stex_code": "",
            "dmst_stex_tp": "%",
        },
        list_key=_DOMESTIC_LIST_KEY,
    )
    return rows


async def _overseas(access_token: str, start: date, end: date, tp: str, *, is_mock: bool) -> list[dict[str, Any]]:
    _first, rows = await _fetch_list_pages(
        _OVERSEAS_PATH,
        is_mock=is_mock,
        headers=auth_headers(access_token, API_ID_OVERSEAS_TRANSACTIONS),
        body={"strt_dt": start.strftime("%Y%m%d"), "end_dt": end.strftime("%Y%m%d"), "tp": tp},
        list_key=_OVERSEAS_LIST_KEY,
    )
    return rows


async def get_cash_rows(access_token: str, start: date, end: date, *, is_mock: bool) -> list[KiwoomCashRow]:
    """기간 안의 국내·미국 입출금·배당·이자. 같은 증권사 거래는 같은 broker_key라 두 조회에서 겹쳐도 하나만 남긴다.

    순차 호출한다 — 키움은 초당 호출 제한이 있어(rate limiter) 병렬로 불러도 빨라지지 않는다.
    """
    found: dict[str, KiwoomCashRow] = {}
    for chunk_start, chunk_end in _chunks(start, end):
        batches = [
            parse_domestic_rows(
                await _domestic(access_token, chunk_start, chunk_end, "1", is_mock=is_mock), cash_flow_only=True
            ),
            parse_domestic_rows(
                await _domestic(access_token, chunk_start, chunk_end, "0", is_mock=is_mock), cash_flow_only=False
            ),
        ]
        if not is_mock:  # 모의투자 도메인은 KRX 종목만 지원한다
            batches.append(
                parse_overseas_rows(
                    await _overseas(access_token, chunk_start, chunk_end, "1", is_mock=is_mock), dividend=False
                )
            )
            batches.append(
                parse_overseas_rows(
                    await _overseas(access_token, chunk_start, chunk_end, "8", is_mock=is_mock), dividend=True
                )
            )
        for batch in batches:
            for row in batch:
                found.setdefault(row.broker_key, row)
    logger.info("kiwoom_cash_rows_fetched", start=start.isoformat(), end=end.isoformat(), count=len(found))
    return list(found.values())
