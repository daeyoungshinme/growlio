"""KIS 국내 배당·분배금 — 기간별계좌권리현황조회(plans/203 배치 D).

KIS에는 입출금 내역 TR이 없고, 해외 배당도 계좌 단위로 조회하는 TR이 없다(해외 "기간별권리조회"는 종목 시세 API).
그래서 국내 배당·ETF 분배금만 가져온다. 실계좌 확인(2026-12-08, `scripts/probe_broker_transactions.py`):

- `GET /uapi/domestic-stock/v1/trading/period-rights`, TR `CTRGA011R`. 조회구분 `INQR_DVSN`은 `03`만 받고
  (00·04~06은 "query 오류", 01·02는 빈 목록) 기간은 **권리 기준일**(`bass_dt`)로 거른다 — 지급일이 아니다.
  기준일 9/30 → 지급 11/27, 연말 결산 배당은 4월 지급이라, 기준일을 지급 구간보다 `_RECORD_LOOKBACK_DAYS` 앞부터 읽는다.
- 권리유형 `rght_type_cd`: `03` 배당, `32` ETF 분배금(실계좌에서 본 값). 금액 `last_alct_amt`(세전)·`tax_amt`
  (원천징수, 원천징수가 없는 행은 비어 온다) — 세후는 둘의 차이. 지급일 `cash_dfrm_dt`를 거래일로 쓴다.
- 모의투자는 이 TR을 지원하는지 확인하지 않았다 — 모의 계좌는 부르지 않는다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import structlog

from app.kis.balance import _fetch_balance_pages
from app.kis.client import auth_headers, split_account_no

logger = structlog.get_logger()

PERIOD_RIGHTS_PATH = "/uapi/domestic-stock/v1/trading/period-rights"
TR_PERIOD_RIGHTS = "CTRGA011R"
# 기준일이 지급일보다 이만큼 앞설 수 있다 — 12월 결산 배당이 이듬해 4월에 지급된다
_RECORD_LOOKBACK_DAYS = 150
_DIVIDEND_TYPES = frozenset({"03", "32"})


@dataclass(frozen=True)
class KisDividendRow:
    day: date  # 지급일
    amount: float  # 원화 세후
    ticker: str | None
    ticker_name: str | None
    broker_key: str


def _num(value: Any) -> float:
    try:
        return float(str(value or "0").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _day(value: Any) -> date | None:
    text = str(value or "").strip()
    try:
        return datetime.strptime(text[:8], "%Y%m%d").date()
    except ValueError:
        return None


def parse_rows(rows: list[dict[str, Any]]) -> list[KisDividendRow]:
    out: list[KisDividendRow] = []
    for row in rows:
        kind = str(row.get("rght_type_cd") or "").strip()
        gross = _num(row.get("last_alct_amt"))
        if kind not in _DIVIDEND_TYPES:
            if gross > 0:  # 다른 현금 권리(상환·단수주 대금 등)가 보이면 유형을 확인해 넣는다
                logger.info("kis_rights_type_skipped", rght_type_cd=kind)
            continue
        pay_day = _day(row.get("cash_dfrm_dt"))
        amount = round(gross - _num(row.get("tax_amt")), 2)
        if pay_day is None or amount <= 0:
            continue
        ticker = str(row.get("shtn_pdno") or "").strip() or str(row.get("pdno") or "").strip()[-6:] or None
        out.append(
            KisDividendRow(
                day=pay_day,
                amount=amount,
                ticker=ticker,
                ticker_name=str(row.get("prdt_name") or "").strip() or None,
                # 금액은 넣지 않는다 — 지급 전 배정금액이 고쳐져도 같은 권리로 본다
                broker_key=hashlib.sha256(
                    "|".join(
                        str(row.get(k) or "").strip()
                        for k in ("bass_dt", "pdno", "rght_type_cd", "rght_cblc_type_cd", "cash_dfrm_dt")
                    ).encode()
                ).hexdigest(),
            )
        )
    return out


async def get_dividend_rows(
    app_key: str, app_secret: str, access_token: str, account_no: str, start: date, end: date
) -> list[KisDividendRow]:
    """지급일이 [start, end]인 배당·분배금. 기준일로만 조회되므로 앞을 넉넉히 읽고 지급일로 거른다."""
    cano, acnt_prdt_cd = split_account_no(account_no)
    pages = await _fetch_balance_pages(
        PERIOD_RIGHTS_PATH,
        is_mock=False,
        headers=auth_headers(app_key, app_secret, access_token, TR_PERIOD_RIGHTS),
        params={
            "INQR_DVSN": "03",
            "CANO": cano,
            "ACNT_PRDT_CD": acnt_prdt_cd,
            "INQR_STRT_DT": (start - timedelta(days=_RECORD_LOOKBACK_DAYS)).strftime("%Y%m%d"),
            "INQR_END_DT": end.strftime("%Y%m%d"),
            "CUST_RNCNO25": "",
            "HMID": "",
            "RGHT_TYPE_CD": "",
            "PDNO": "",
            "PRDT_TYPE_CD": "",
        },
        ctx_size=100,
    )
    rows = [row for page in pages for row in (page.get("output") or []) if isinstance(row, dict)]
    found = {r.broker_key: r for r in parse_rows(rows) if start <= r.day <= end}
    logger.info("kis_dividend_rows_fetched", start=start.isoformat(), end=end.isoformat(), count=len(found))
    return list(found.values())
