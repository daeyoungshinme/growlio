"""메리츠증권 Open API 잔고·보유종목·예수금 조회.

- 국내: `GET /accounts/v1/me/holdings`는 국내·해외 보유를 한 목록으로 준다(해외 행 `pros_trgt_cls_code=J`).
  해외 행은 티커가 `QQQ.OQ` 형태이고 거래소·통화 정보가 없어 버리고, 해외는 전용 API로 읽는다.
- 해외: `GET /accounts/v1/me/overseas/holdings`(티커·거래소 벤더 코드·통화·소수 수량).
- 원화 예수금: `GET /accounts/v1/me/deposit`의 `d2_aft_tfam`(D+2 정산 후) — `tfam`(D+0)은 매도 대금이 빠진다.
- 달러 예수금: `GET /accounts/v1/me/overseas/currencies` USD 행 `estm_frcr_amt`(정산 반영 추정 외화).
  `frcr_amt`(현재 외화예수금)는 결제 전 매도 대금이 빠져 자산평가 합계(`aset_vltn_amt`)와 어긋난다(실측).
- 숫자는 정수·문자열("704.35")이 섞여 온다.
"""

from __future__ import annotations

import asyncio
from typing import Any

import structlog

from app.exceptions import BalancePaginationError, BalanceResponseError
from app.meritz.client import meritz_request
from app.meritz.constants import (
    MERITZ_DEPOSIT_PATH,
    MERITZ_HOLDINGS_PATH,
    MERITZ_MAX_PAGES,
    MERITZ_MORE_PAGES_CODE,
    MERITZ_OVERSEAS_CURRENCIES_PATH,
    MERITZ_OVERSEAS_ESTIMATE_PATH,
    MERITZ_OVERSEAS_HOLDINGS_PATH,
    OVERSEAS_EXCHANGE_MARKETS,
    OVERSEAS_ROW_FLAG,
)

logger = structlog.get_logger()


def parse_num(value: Any) -> float:
    """정수·소수 문자열·빈 값 → float. 해석 불가면 BalanceResponseError(0으로 저장하면 보유가 지워진다)."""
    if value is None or value == "":
        return 0.0
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError as e:
        raise BalanceResponseError(f"메리츠 잔고 숫자를 해석할 수 없습니다: {value!r}") from e


def _rows(resp: dict[str, Any]) -> list[dict[str, Any]]:
    data = resp.get("data")
    if data is None:
        return []
    if isinstance(data, dict):  # 단건이 dict로 올 가능성 방어
        return [data]
    if not isinstance(data, list):
        raise BalanceResponseError("메리츠 잔고 응답 형식이 올바르지 않습니다")
    return [row for row in data if isinstance(row, dict)]


async def fetch_all_pages(
    access_token: str, path: str, params: dict[str, str] | None = None, *, max_pages: int = MERITZ_MAX_PAGES
) -> list[dict[str, Any]]:
    """연속조회(tr_cont/tr_cont_key)로 전 페이지를 모은다 — 상한·키 반복이면 부분 목록 대신 raise."""
    rows: list[dict[str, Any]] = []
    base_params = dict(params or {})
    query = dict(base_params)
    seen_keys: set[str] = set()
    for _ in range(max_pages):
        resp = await meritz_request("GET", path, access_token=access_token, params=query)
        rows.extend(_rows(resp))
        # 명세상 두 신호가 함께 온다 — 하나라도 있으면 이어 받는다(놓치면 나머지 보유가 "매도됨"이 된다)
        if str(resp.get("tr_cont") or "0") != "1" and resp.get("rsp_cd") != MERITZ_MORE_PAGES_CODE:
            return rows
        key = resp.get("tr_cont_key")
        if not key:
            raise BalancePaginationError(f"메리츠 잔고 연속조회 키가 없습니다({path})")
        if key in seen_keys:
            raise BalancePaginationError(f"메리츠 잔고 연속조회 키가 반복됩니다({path})")
        seen_keys.add(key)
        # 키에 공백이 들어 있을 수 있다 — 자르지 않고 그대로(httpx가 URL 인코딩)
        query = {**base_params, "tr_cont": "1", "tr_cont_key": str(key)}
    raise BalancePaginationError(f"메리츠 잔고 연속조회가 {max_pages}페이지를 넘었습니다({path})")


def _domestic_ticker(iscd: Any) -> str:
    code = str(iscd or "").strip()
    # 국내 종목코드는 "A005930"처럼 A 접두가 붙어 온다
    if len(code) == 7 and code[0] == "A":
        return code[1:]
    return code


async def get_domestic_balance(access_token: str) -> dict[str, Any]:
    """국내 보유종목 + 원화 예수금.

    반환: positions(KRW), total_value_krw(국내 평가액), invested_krw, deposit_krw(D+2), orderable_krw.
    """
    holdings, deposit_resp = await asyncio.gather(
        fetch_all_pages(access_token, MERITZ_HOLDINGS_PATH, {"nthn_rmnd_incu_yn": "N"}),
        meritz_request("GET", MERITZ_DEPOSIT_PATH, access_token=access_token),
    )

    positions: list[dict[str, Any]] = []
    for row in holdings:
        if str(row.get("pros_trgt_cls_code") or "").strip() == OVERSEAS_ROW_FLAG:
            continue
        qty = parse_num(row.get("rmnd_qty"))
        if qty <= 0:
            continue
        positions.append(
            {
                "ticker": _domestic_ticker(row.get("iscd")),
                "name": str(row.get("isnm") or "").strip(),
                # 브로커 잔고는 국내를 전부 KOSPI로 둔다 — 시세 조회가 KOSDAQ을 교정한다(yahoo_price)
                "market": "KOSPI",
                "qty": qty,
                "avg_price": parse_num(row.get("byng_unpr")),
                "current_price": parse_num(row.get("psnt_prc")),
                "value_krw": parse_num(row.get("vltn_amt")),
                "invested_krw": parse_num(row.get("byng_amt")),
                "currency": "KRW",
            }
        )

    deposit = deposit_resp.get("data") or {}
    if not isinstance(deposit, dict):
        raise BalanceResponseError("메리츠 예수금 응답 형식이 올바르지 않습니다")
    if deposit.get("d2_aft_tfam") is None:
        logger.warning("meritz_deposit_d2_missing_fallback_d0")
        deposit_krw = parse_num(deposit.get("tfam"))
    else:
        deposit_krw = parse_num(deposit.get("d2_aft_tfam"))

    return {
        "positions": positions,
        "total_value_krw": sum(p["value_krw"] for p in positions),
        "invested_krw": sum(p["invested_krw"] for p in positions),
        "deposit_krw": deposit_krw,
        "orderable_krw": parse_num(deposit.get("oder_able_cash_amt")),
    }


def _parse_usd_deposit(rows: list[dict[str, Any]]) -> float:
    for row in rows:
        if str(row.get("crcd") or "").strip().upper() == "USD":
            estimated = row.get("estm_frcr_amt")
            return parse_num(estimated if estimated not in (None, "") else row.get("frcr_amt"))
    return 0.0


async def get_overseas_balance(access_token: str) -> dict[str, Any]:
    """해외(미국) 보유종목 + 달러 예수금. 반환 형식은 키움·KIS 해외 잔고와 같다(`combine_domestic_overseas`)."""
    holdings, currencies = await asyncio.gather(
        fetch_all_pages(access_token, MERITZ_OVERSEAS_HOLDINGS_PATH),
        fetch_all_pages(access_token, MERITZ_OVERSEAS_CURRENCIES_PATH),
    )

    positions: list[dict[str, Any]] = []
    for row in holdings:
        qty = parse_num(row.get("rmnd_dqty"))
        if qty <= 0:
            continue
        currency = str(row.get("crcd") or "USD").strip().upper()
        vendor = str(row.get("ovrs_exch_vndr_idno") or "").strip()
        market = OVERSEAS_EXCHANGE_MARKETS.get(vendor)
        if currency != "USD" or market is None:
            # Position은 KRW/USD만 다룬다 — 홍콩·일본 등은 아직 지원하지 않는다
            logger.warning("meritz_unsupported_overseas_holding", currency=currency, vendor=vendor)
            continue
        ticker = str(row.get("ovrs_stck_symb_iscd") or "").strip() or str(row.get("iscd") or "").split(".")[0]
        positions.append(
            {
                "ticker": ticker,
                "name": str(row.get("isnm") or "").strip(),
                "market": market,
                "exchange_vendor": vendor,  # 해외 주문 거래소 코드(plans/166 배치 B) — Position 변환에선 무시
                "qty": qty,
                "avg_price": parse_num(row.get("avrg_unpr")),
                "current_price": parse_num(row.get("psnt_prc")),
                "value_usd": parse_num(row.get("frcr_vltn_amt")),
                "currency": "USD",
            }
        )

    return {
        "positions": positions,
        "total_value_usd": sum(p["value_usd"] for p in positions),
        "deposit_usd": _parse_usd_deposit(currencies),
    }


async def check_token(access_token: str) -> None:
    """토큰이 유효한지 조회 1회로 확인한다 — 무효·만료면 MeritzTokenExpiredError.

    해외 API로 확인하면 해외 권한이 없는 계좌(`0760`)나 해외 조회 장애 때 국내 주문·취소까지 막힌다(plans/167 A1).
    """
    await meritz_request("GET", MERITZ_DEPOSIT_PATH, access_token=access_token)


async def get_overseas_orderable_usd(access_token: str) -> float:
    """달러 주문가능금액 — 통합증거금을 뺀 일반 기준(`intg_marg_iqry_yn=N`). USD 행이 없으면 0."""
    resp = await meritz_request(
        "GET", MERITZ_OVERSEAS_ESTIMATE_PATH, access_token=access_token, params={"intg_marg_iqry_yn": "N"}
    )
    for row in _rows(resp):
        if str(row.get("crcd") or "").strip().upper() == "USD":
            if row.get("oder_crnc_oder_able_camt") in (None, ""):
                raise BalanceResponseError("메리츠 해외 주문가능금액 응답에 금액이 없습니다")
            return parse_num(row["oder_crnc_oder_able_camt"])
    return 0.0
