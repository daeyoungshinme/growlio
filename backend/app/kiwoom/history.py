"""키움 거래내역 조회 — 입출금·배당·이자만 골라낸다(plans/203).

실계좌 응답으로 확인한 사실(2026-12-08, scripts/probe_broker_transactions.py):

- 국내 kt00015(위탁종합거래내역, /api/dostk/acnt) `tp=1`(입출금) 한 번에 입금·출금·이자·배당·분배금이 다 온다.
  `trde_kind_nm`은 전부 "입출금"이라 유형은 적요 `rmrk_nm`("이체입금(지급결제)", "수익분배금입금",
  "예탁금이용료(이자)입금"…)으로, 방향은 `io_tp`(1 입금·2 출금)로 가른다. "입출금"에 "출금"이 들어 있어
  거래종류명으로 방향을 보면 입금이 출금이 된다. 금액 `exct_amt`는 세후(이자 5,217 → 4,417).
  달러 행(`crnc_cd=USD`)도 섞여 오는데 원화 칸은 0이다 — 미국 조회에서 가져오므로 버린다.
  `tp=0`(전체)은 매매까지 섞여 연속조회 상한에 닿을 수 있어 쓰지 않는다.
- 미국 ust21100(미국주식 거래내역, /api/us/acnt): `krw_repl_skip_yn` 필수. `tp=1`에 배당("배당금(외화)입금")도
  온다. 달러 금액은 `fc_exct_amt`(세후, 원천징수 `frgn_pay_txam`을 뺀 값)·`fc_deal_amt`(세전), 원화 칸은 0.
  통화 필드는 `crnc_code`.
- 기간에 내역이 없으면 오류(return_code 20, 501724 "조회자료·관련자료가 없습니다")로 온다 — 빈 목록으로 본다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import structlog

from app.kiwoom.balance import _fetch_list_pages, _parse_num, _strip_ticker_prefix
from app.kiwoom.client import KiwoomApiError, auth_headers

logger = structlog.get_logger()

API_ID_DOMESTIC_TRANSACTIONS = "kt00015"  # 위탁종합거래내역요청
API_ID_OVERSEAS_TRANSACTIONS = "ust21100"  # 미국주식 거래내역

_DOMESTIC_PATH = "/api/dostk/acnt"
_OVERSEAS_PATH = "/api/us/acnt"
_DOMESTIC_LIST_KEY = "trst_ovrl_trde_prps_array"
_OVERSEAS_LIST_KEY = "result_list"
_CASH_FLOW_TP = "1"  # 입출금
_NO_DATA_MARKERS = ("501724", "자료가 없습니다")  # "조회자료·관련자료가 없습니다" 둘 다 온다

# 한 번에 조회하는 최대 기간 — 연속조회 상한(20쪽)에 닿지 않게 긴 기간은 나눠 부른다
_CHUNK_DAYS = 31

_DIVIDEND_WORDS = ("배당", "분배금")
_INTEREST_WORDS = ("이용료", "이자")
# 돈이 아니라 주식이 들어오는 권리(주식배당·무상)와 증권 입출고는 입출금·배당이 아니다
_NON_CASH_WORDS = ("주식배당", "무상", "입고", "출고")
# 매매 행은 io_tp가 2(출금)로 와도 입출금이 아니다 — tp=1 조회엔 안 오지만 섞여도 출금으로 세지 않게
_TRADE_WORDS = ("매수", "매도")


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


def classify(remark: str, io_tp: str = "", io_label: str = "") -> str | None:
    """적요(`rmrk_nm`)와 입출 구분으로 유형을 고른다. 고르지 못하면 None(버린다).

    방향은 io_tp(1 입금·2 출금) → io_tp_nm → 적요 순으로 본다. 거래종류명("입출금")은 보지 않는다.
    """
    if _has(remark, _NON_CASH_WORDS) or _has(io_label, _TRADE_WORDS):
        return None
    if _has(remark, _DIVIDEND_WORDS):
        return "DIVIDEND"
    if _has(remark, _INTEREST_WORDS):
        return "INTEREST"
    io_tp = io_tp.strip()
    if io_tp == "1":
        return "DEPOSIT"
    if io_tp == "2":
        return "WITHDRAWAL"
    for text in (io_label, remark):
        if "출금" in text:
            return "WITHDRAWAL"
        if "입금" in text:
            return "DEPOSIT"
    return None


def _amount(row: dict[str, Any], *fields: str) -> float:
    """정산금액(세금·수수료를 뺀 실제 입금액)을 먼저 쓰고, 없으면 거래금액."""
    for f in fields:
        value = abs(_parse_num(row.get(f)))
        if value > 0:
            return value
    return 0.0


def _text(row: dict[str, Any], key: str) -> str:
    return str(row.get(key) or "").strip()


def parse_domestic_rows(rows: list[dict[str, Any]]) -> list[KiwoomCashRow]:
    """kt00015 `tp=1` 행 → 분류 결과. 원화 행만(달러 행은 미국 조회에서)."""
    out: list[KiwoomCashRow] = []
    for row in rows:
        if (_text(row, "crnc_cd") or "KRW") != "KRW":
            continue
        day = _parse_day(row.get("trde_dt"))
        kind = classify(_text(row, "rmrk_nm"), _text(row, "io_tp"), _text(row, "io_tp_nm"))
        amount = _amount(row, "exct_amt", "trde_amt")
        if day is None or kind is None or amount <= 0:
            continue
        is_dividend = kind == "DIVIDEND"
        out.append(
            KiwoomCashRow(
                kind=kind,
                day=day,
                amount=amount,
                currency="KRW",
                ticker=(_strip_ticker_prefix(_text(row, "stk_cd")) or None) if is_dividend else None,
                ticker_name=(_text(row, "stk_nm") or None) if is_dividend else None,
                broker_key=_key(
                    "kiwoom-kr",
                    row.get("trde_dt"),
                    row.get("trde_no"),
                    row.get("proc_tm"),
                    row.get("rmrk_nm"),
                    row.get("exct_amt"),
                    row.get("entra_remn"),
                    row.get("stk_cd"),
                ),
            )
        )
    return out


def parse_overseas_rows(rows: list[dict[str, Any]]) -> list[KiwoomCashRow]:
    """ust21100 `tp=1` 행 → 분류 결과. 달러는 fc_* 칸, 원화 행이면 원화 칸."""
    out: list[KiwoomCashRow] = []
    for row in rows:
        day = _parse_day(row.get("deal_dt"))
        kind = classify(_text(row, "rmrk_nm"))
        currency = _text(row, "crnc_code") or "USD"
        amount = (
            _amount(row, "exct_amt", "deal_amt") if currency == "KRW" else _amount(row, "fc_exct_amt", "fc_deal_amt")
        )
        if day is None or kind is None or amount <= 0:
            continue
        is_dividend = kind == "DIVIDEND"
        out.append(
            KiwoomCashRow(
                kind=kind,
                day=day,
                amount=amount,
                currency=currency,
                ticker=(_text(row, "stk_cd") or None) if is_dividend else None,
                ticker_name=(_text(row, "stk_nm") or None) if is_dividend else None,
                broker_key=_key(
                    "kiwoom-us",
                    row.get("deal_dt"),
                    row.get("deal_no"),
                    row.get("proc_time"),
                    row.get("rmrk_nm"),
                    row.get("fc_exct_amt"),
                    row.get("exct_amt"),
                    row.get("fc_entra"),
                    row.get("stk_cd"),
                ),
            )
        )
    return out


async def _rows(path: str, api_id: str, body: dict[str, Any], list_key: str, access_token: str, *, is_mock: bool):
    try:
        _first, rows = await _fetch_list_pages(
            path, is_mock=is_mock, headers=auth_headers(access_token, api_id), body=body, list_key=list_key
        )
    except KiwoomApiError as e:
        if _has(e.msg, _NO_DATA_MARKERS):
            return []
        raise
    return rows


async def fetch_domestic_rows(access_token: str, start: date, end: date, *, tp: str, is_mock: bool):
    """국내 거래내역 kt00015 원본 행. `tp`는 조회 구분(1 입출금·F 환전)."""
    return await _rows(
        _DOMESTIC_PATH,
        API_ID_DOMESTIC_TRANSACTIONS,
        {
            "strt_dt": start.strftime("%Y%m%d"),
            "end_dt": end.strftime("%Y%m%d"),
            "tp": tp,
            "stk_cd": "",
            "crnc_cd": "",
            "gds_tp": "0",
            "frgn_stex_code": "",
            "dmst_stex_tp": "%",
        },
        _DOMESTIC_LIST_KEY,
        access_token,
        is_mock=is_mock,
    )


async def get_cash_rows(access_token: str, start: date, end: date, *, is_mock: bool) -> list[KiwoomCashRow]:
    """기간 안의 국내·미국 입출금·배당·이자. 같은 증권사 거래는 같은 broker_key라 한 건만 남긴다.

    순차 호출한다 — 키움은 초당 호출 제한이 있어(rate limiter) 병렬로 불러도 빨라지지 않는다.
    """
    found: dict[str, KiwoomCashRow] = {}
    for chunk_start, chunk_end in _chunks(start, end):
        s, e = chunk_start.strftime("%Y%m%d"), chunk_end.strftime("%Y%m%d")
        domestic = await fetch_domestic_rows(access_token, chunk_start, chunk_end, tp=_CASH_FLOW_TP, is_mock=is_mock)
        batch = parse_domestic_rows(domestic)
        if not is_mock:  # 모의투자 도메인은 KRX 종목만 지원한다
            overseas = await _rows(
                _OVERSEAS_PATH,
                API_ID_OVERSEAS_TRANSACTIONS,
                {"strt_dt": s, "end_dt": e, "tp": _CASH_FLOW_TP, "krw_repl_skip_yn": "N"},
                _OVERSEAS_LIST_KEY,
                access_token,
                is_mock=is_mock,
            )
            batch += parse_overseas_rows(overseas)
        for row in batch:
            found.setdefault(row.broker_key, row)
    logger.info("kiwoom_cash_rows_fetched", start=start.isoformat(), end=end.isoformat(), count=len(found))
    return list(found.values())
