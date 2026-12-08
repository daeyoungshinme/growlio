"""메리츠 거래내역 조회 — 입출금·배당·이자만 골라낸다(plans/203).

`GET /accounts/v1/me/transactions`(obrtp_tran_001r, `from`·`to` YYYYMMDD, 한 페이지 10건). 실계좌 확인(2026-12-08):

- 한 목록에 매매·환전·RP·입출금·배당·이자가 다 온다. 유형은 적요명 `smcd_name`("전자계좌입금"·"전자계좌출금"·
  "외화이체출금"·"배당금"·"예탁금이용료"·"외화예탁금이용료"), 방향은 `io_cls_code`(1 입금·2 출금).
- 금액: 원화 행은 `tr_amt`, 달러 행은 `frcr_tr_amt`(세전 USD, 이때 `tr_amt`는 원화 환산액). 세금은 같은 행 통화로
  `if_fee_excl_amt`(이름과 달리 원천징수 합계 — 이자 5,917원에 900원 = 소득세 820 + 주민세 80)라 세후는 둘의 차이.
  달러 행의 원화 환산 환율은 `tr_amt / frcr_tr_amt`.
- 슈퍼365 계좌는 원화·달러 예탁금 이용료가 매일 들어오고 RP 매수·매도도 매일 생겨 한 주에 수십 건이다 —
  기간을 잘게 나눠 부른다. RP 매도 행의 이자 칸(`frcr_int_amt`)은 뜻이 확인되지 않아 가져오지 않는다.
- 자료가 없는 기간은 오류가 아니라 빈 `data`로 온다(명세의 5820·5822도 빈 목록으로 본다).
- `cnft_acnm`(상대 계좌명)에 은행 계좌번호·이름이 들어 있다 — 읽지도 저장하지도 않는다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import structlog

from app.meritz.balance import fetch_all_pages, parse_num
from app.meritz.client import MeritzApiError

logger = structlog.get_logger()

MERITZ_TRANSACTIONS_PATH = "/accounts/v1/me/transactions"
# 한 번에 부르는 기간과 그 기간의 페이지 상한 — 실계좌 하루 평균 8건, 한 주 60건 안팎
_CHUNK_DAYS = 7
_MAX_PAGES_PER_CHUNK = 40
_NO_DATA_CODES = frozenset({"5820", "5822"})

_DIVIDEND_WORDS = ("배당", "분배금")
_INTEREST_WORDS = ("이용료", "이자")
# 매매·환전·RP·주식 권리는 입출금이 아니다
_NON_CASH_WORDS = ("매수", "매도", "환전", "RP", "주식배당", "무상", "입고", "출고")


@dataclass(frozen=True)
class MeritzCashRow:
    """메리츠 거래내역 한 줄을 입출금·배당·이자로 분류한 결과. amount는 원래 통화 세후, 항상 양수."""

    kind: str  # DEPOSIT | WITHDRAWAL | DIVIDEND | INTEREST
    day: date
    amount: float
    currency: str  # KRW | USD
    fx_rate: float | None
    ticker: str | None
    ticker_name: str | None
    broker_key: str
    is_cancellation: bool


def _chunks(start: date, end: date) -> list[tuple[date, date]]:
    out: list[tuple[date, date]] = []
    cur = start
    while cur <= end:
        last = min(cur + timedelta(days=_CHUNK_DAYS - 1), end)
        out.append((cur, last))
        cur = last + timedelta(days=1)
    return out


def _text(row: dict[str, Any], key: str) -> str:
    return str(row.get(key) or "").strip()


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def classify(name: str, io_cls_code: str) -> str | None:
    """적요명과 입출 구분 → 유형. 고르지 못하면 None(버린다)."""
    if _has(name, _NON_CASH_WORDS):
        return None
    if _has(name, _DIVIDEND_WORDS):
        return "DIVIDEND"
    if _has(name, _INTEREST_WORDS):
        return "INTEREST"
    if "입금" not in name and "출금" not in name:
        return None  # 수수료·세금 정산 같은 다른 출납은 입출금이 아니다
    if io_cls_code == "1":
        return "DEPOSIT"
    if io_cls_code == "2":
        return "WITHDRAWAL"
    return "WITHDRAWAL" if "출금" in name else "DEPOSIT"


def _ticker(iscd: str) -> str | None:
    """ "A005930" → "005930", "VOO.AX" → "VOO". 종목과 무관한 행("", "ENTR", "USD")은 None."""
    code = iscd.split(".")[0]
    if len(code) == 7 and code[0] == "A" and code[1:].isdigit():
        return code[1:]
    if not code or code in {"ENTR", "USD"}:
        return None
    return code


def parse_rows(rows: list[dict[str, Any]]) -> list[MeritzCashRow]:
    out: list[MeritzCashRow] = []
    for row in rows:
        name = _text(row, "smcd_name")
        kind = classify(name, _text(row, "io_cls_code"))
        try:
            day = datetime.strptime(_text(row, "tr_date")[:8], "%Y%m%d").date()
        except ValueError:
            day = None
        if kind is None or day is None:
            continue
        gross_usd = abs(parse_num(row.get("frcr_tr_amt")))
        gross_krw = abs(parse_num(row.get("tr_amt")))
        tax = abs(parse_num(row.get("if_fee_excl_amt")))
        if gross_usd > 0:
            currency, gross = "USD", gross_usd
            fx_rate = round(gross_krw / gross_usd, 4) if gross_krw > 0 else None
        else:
            currency, gross, fx_rate = "KRW", gross_krw, None
        amount = round(gross - tax, 2) if kind in ("DIVIDEND", "INTEREST") else gross
        if amount <= 0:
            continue
        is_dividend = kind == "DIVIDEND"
        out.append(
            MeritzCashRow(
                kind=kind,
                day=day,
                amount=amount,
                currency=currency,
                fx_rate=fx_rate,
                ticker=_ticker(_text(row, "iscd")) if is_dividend else None,
                ticker_name=(_text(row, "kor_isnm") or None) if is_dividend else None,
                broker_key=hashlib.sha256(
                    "|".join(
                        _text(row, k)
                        for k in ("tr_date", "tran_srno", "rcpy_srno", "smcd", "tr_amt", "frcr_tr_amt", "cncl_yn")
                    ).encode()
                ).hexdigest(),
                is_cancellation=_text(row, "cncl_yn") == "Y",
            )
        )
    return out


async def get_cash_rows(access_token: str, start: date, end: date) -> list[MeritzCashRow]:
    """기간 안의 입출금·배당·이자. 기간을 7일씩 나눠 부른다 — 이자·RP 행이 많아 연속조회 상한에 닿지 않게."""
    found: dict[str, MeritzCashRow] = {}
    for chunk_start, chunk_end in _chunks(start, end):
        params = {"from": chunk_start.strftime("%Y%m%d"), "to": chunk_end.strftime("%Y%m%d"), "sort": "ASC"}
        try:
            rows = await fetch_all_pages(access_token, MERITZ_TRANSACTIONS_PATH, params, max_pages=_MAX_PAGES_PER_CHUNK)
        except MeritzApiError as e:
            if e.code in _NO_DATA_CODES:
                continue
            raise
        for row in parse_rows(rows):
            found.setdefault(row.broker_key, row)
    logger.info("meritz_cash_rows_fetched", start=start.isoformat(), end=end.isoformat(), count=len(found))
    return list(found.values())
