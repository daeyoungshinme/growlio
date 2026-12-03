"""메리츠증권 Open API 매수·매도·취소 주문 (plans/166 배치 B).

명세: https://openapi.imeritz.com/api-spec/download/json, 공식 정정표(open-api-studio `corrections.md`).

- **`warn_cls_code`가 "0"이 아니면 접수되지 않은 것**이다 — `rsp_cd=0001`("주문이 완료되었습니다")이어도 마찬가지라
  성공 코드보다 먼저 본다. 경고 확인(`warn_cnfr_yn=Y`) 재전송은 사용자 동의가 필요해 자동으로 하지 않는다.
- 오류는 전부 HTTP 500이다. 확정 거부로 아는 코드(`MERITZ_ORDER_REJECTED_CODE`)만 거부로, 나머지는 접수 여부 불명.
- 국내 주문은 KRX(`exch_kind_code=01`)로만 낸다 — 취소 때 같은 값이 필요한데 주문내역이 돌려주지 않는다.
- 해외 주문에는 결제통화 필드가 없다(계좌 설정을 따른다).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import structlog

from app.exceptions import BrokerOrderRejectedError
from app.meritz.balance import fetch_all_pages, parse_num
from app.meritz.client import MeritzApiError, MeritzTokenExpiredError, meritz_request
from app.meritz.constants import (
    MERITZ_DOMESTIC_EXCHANGE_KRX,
    MERITZ_DOMESTIC_ORDER_PATH,
    MERITZ_ORDER_ACCEPTED_CODE,
    MERITZ_ORDER_REJECTED_CODE,
    MERITZ_OVERSEAS_HISTORY_PATH,
    MERITZ_OVERSEAS_ORDER_PATH,
)
from app.providers.http_client import OUTCOME_UNKNOWN_MARKER, BrokerRequestError

logger = structlog.get_logger()

# 해외 주문일자(`oder_date`)는 미국 현지일이다 — KST 10-02 02:10 주문이 20261001로 온다(실측)
_US_EASTERN = ZoneInfo("America/New_York")

_LIMIT = "01"
_MARKET = "05"


async def _submit(access_token: str, path: str, body: dict[str, Any], label: str) -> dict[str, Any]:
    """주문·취소 접수. 확정 거부는 예외, 접수 여부를 모르면 `OUTCOME_UNKNOWN_MARKER`가 든 예외를 던진다."""
    try:
        resp = await meritz_request("POST", path, access_token=access_token, json=body, retry_on_request_error=False)
    except MeritzTokenExpiredError as e:
        raise BrokerOrderRejectedError("메리츠 토큰이 만료되어 접수되지 않았습니다. 다시 시도하세요.") from e
    except MeritzApiError as e:
        if not MERITZ_ORDER_REJECTED_CODE.fullmatch(e.code):
            raise BrokerRequestError(
                f"메리츠 {label} 중 서버 오류 [{e.code!r}] — 실제 접수 {OUTCOME_UNKNOWN_MARKER}"
            ) from e
        raise

    data = resp.get("data")
    if isinstance(data, list):
        data = data[0] if data else None
    row: dict[str, Any] = data if isinstance(data, dict) else {}

    warn = str(row.get("warn_cls_code") or "").strip()
    if warn and warn != "0":
        msg = str(row.get("warn_msg") or "").strip() or f"경고 코드 {warn}"
        raise BrokerOrderRejectedError(
            f"메리츠 {label}이 접수되지 않았습니다: {msg} (필요하면 메리츠 앱에서 확인 후 진행하세요)"
        )

    order_no = str(row.get("oder_no") or "").strip()
    if resp.get("rsp_cd") != MERITZ_ORDER_ACCEPTED_CODE:
        if order_no and order_no != "0":
            # 주문번호는 있는데 응답 코드가 이상하다 — 접수됐을 수 있어 거부로 단정하지 않는다
            raise BrokerRequestError(f"메리츠 {label} 응답 코드 이상 — 실제 접수 {OUTCOME_UNKNOWN_MARKER}")
        raise BrokerOrderRejectedError(str(resp.get("rsp_msg") or f"메리츠 {label} 실패"))

    return {"order_no": order_no or None, "raw": resp}


def _domestic_code(ticker: str) -> str:
    return f"A{ticker}"


async def place_domestic_order(
    access_token: str,
    *,
    side: str,
    ticker: str,
    quantity: int,
    order_type: str = "MARKET",
    limit_price: float | None = None,
) -> dict[str, Any]:
    """국내주식 매수·매도. side: "BUY" | "SELL". 시장가는 단가 0(다른 값이면 3180 거부)."""
    is_limit = order_type == "LIMIT" and limit_price is not None
    body = {
        "iscd": _domestic_code(ticker),
        "oder_unpr": str(int(limit_price)) if is_limit and limit_price is not None else "0",
        "odqt": str(quantity),
        "oder_cls_code": _LIMIT if is_limit else _MARKET,
        "oder_cond_cls_code": "0",
        "orgl_oder_no": "0",
        "whol_rctf_cncl_yn": "N",
        "warn_cnfr_yn": "N",
        "exch_kind_code": MERITZ_DOMESTIC_EXCHANGE_KRX,
    }
    action = "buy" if side == "BUY" else "sell"
    return await _submit(access_token, f"{MERITZ_DOMESTIC_ORDER_PATH}/{action}", body, "국내주식 주문")


async def place_overseas_order(
    access_token: str,
    *,
    side: str,
    ticker: str,
    exchange_vendor: str | None,
    quantity: int,
    order_type: str = "MARKET",
    limit_price: float | None = None,
) -> dict[str, Any]:
    """미국주식 매수·매도. `exchange_vendor`는 거래소 벤더 코드(0321/0537/0066) — 모르면 추측하지 않고 거부한다."""
    if not exchange_vendor:
        raise BrokerOrderRejectedError("메리츠에서 주문할 수 없는 거래소입니다(미국 NYSE·NASDAQ·AMEX만 지원).")
    is_limit = order_type == "LIMIT" and limit_price is not None
    body = {
        "ovrs_stck_symb_iscd": ticker,
        "ovrs_exch_vndr_idno": exchange_vendor,
        "oder_cls_code": _LIMIT if is_limit else _MARKET,
        # 명세는 생략 가능하다지만 공식 정정표가 항상 넣으라고 한다
        "oder_cond_cls_code": "0",
        "odqt": str(quantity),
        "ovrs_stck_oder_prc": f"{limit_price:.2f}" if is_limit else "0",
        "warn_cnfr_yn": "N",
    }
    action = "buy" if side == "BUY" else "sell"
    return await _submit(access_token, f"{MERITZ_OVERSEAS_ORDER_PATH}/{action}", body, "해외주식 주문")


async def cancel_domestic_order(access_token: str, *, ticker: str, order_no: str, quantity: int) -> dict[str, Any]:
    """국내주식 미체결 잔량 전부 취소(`whol_rctf_cncl_yn=Y`)."""
    body = {
        "iscd": _domestic_code(ticker),
        "odqt": str(quantity),
        "orgl_oder_no": order_no,
        "whol_rctf_cncl_yn": "Y",
        "warn_cnfr_yn": "N",
        "exch_kind_code": MERITZ_DOMESTIC_EXCHANGE_KRX,
    }
    return await _submit(access_token, f"{MERITZ_DOMESTIC_ORDER_PATH}/cancel", body, "국내주식 주문 취소")


def _same_order_no(a: Any, b: str) -> bool:
    return str(a or "").strip().lstrip("0") == b.strip().lstrip("0")


async def _find_overseas_order(
    access_token: str, *, ticker: str, order_no: str, ordered_at: datetime
) -> dict[str, Any] | None:
    """원주문 행. 주간거래 등의 날짜 경계를 몰라 현지일 앞뒤 하루를 함께 본다."""
    day = ordered_at.astimezone(_US_EASTERN).date()
    rows = await fetch_all_pages(
        access_token,
        MERITZ_OVERSEAS_HISTORY_PATH,
        {
            "oder_sta_date": f"{day - timedelta(days=1):%Y%m%d}",
            "oder_fin_date": f"{day + timedelta(days=1):%Y%m%d}",
            "cntg_cls_code": "0",
        },
    )
    matches = [
        r
        for r in rows
        if _same_order_no(r.get("oder_no"), order_no)
        and str(r.get("iscd") or "").strip().upper().split(".")[0] == ticker.upper().split(".")[0]
    ]
    # 주문번호는 날마다 다시 매겨질 수 있다 — 실행일과 가까운 행
    same_day = f"{day:%Y%m%d}"
    matches.sort(key=lambda r: str(r.get("oder_date") or "") != same_day)
    return matches[0] if matches else None


async def cancel_overseas_order(
    access_token: str,
    *,
    ticker: str,
    order_no: str,
    order_type: str,
    quantity: int,
    ordered_at: datetime,
) -> dict[str, Any]:
    """미국주식 미체결 잔량 취소 — 전량 플래그가 없어 주문내역에서 주문일자·잔량을 얻어 보낸다.

    잔량은 주문수량-체결수량이다(`ncnt_odqt`는 실제와 다를 수 있다고 명세에 적혀 있다). 주문내역에 없으면
    실행일(미국 현지일)·원수량으로 보내 증권사 판정에 맡긴다.
    """
    row = await _find_overseas_order(access_token, ticker=ticker, order_no=order_no, ordered_at=ordered_at)
    order_date = f"{ordered_at.astimezone(_US_EASTERN):%Y%m%d}"
    if row is None:
        logger.warning("meritz_overseas_cancel_order_not_in_history", ticker=ticker)
    else:
        order_date = str(row.get("oder_date") or order_date).strip()
        quantity = int(parse_num(row.get("oder_dqty")) - parse_num(row.get("cntg_dqty")))
        if quantity <= 0:
            raise BrokerOrderRejectedError("취소할 미체결 잔량이 없습니다(이미 체결되었을 수 있습니다).")
    body = {
        "oder_date": order_date,
        "orgl_oder_no": order_no,
        "oder_cls_code": _LIMIT if order_type == "LIMIT" else _MARKET,
        "odqt": str(quantity),
        "warn_cnfr_yn": "N",
    }
    return await _submit(access_token, f"{MERITZ_OVERSEAS_ORDER_PATH}/cancel", body, "해외주식 주문 취소")
