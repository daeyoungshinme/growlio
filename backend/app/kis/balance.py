from typing import Any

import structlog

from app.core.logging import redact_secrets
from app.exceptions import BalancePaginationError, BalanceResponseError
from app.kis.client import KisTokenExpiredError, auth_headers, kis_request, split_account_no
from app.kis.constants import (
    OVERSEAS_MARKET_CODES,
    TR_DOMESTIC_BALANCE_MOCK,
    TR_DOMESTIC_BALANCE_REAL,
    TR_DOMESTIC_INQUIRE_PSBL_ORDER_MOCK,
    TR_DOMESTIC_INQUIRE_PSBL_ORDER_REAL,
    TR_OVERSEAS_BALANCE_MOCK,
    TR_OVERSEAS_BALANCE_REAL,
    TR_OVERSEAS_PRESENT_BALANCE_MOCK,
    TR_OVERSEAS_PRESENT_BALANCE_REAL,
)

logger = structlog.get_logger()

# 잔고 연속조회 상한 — KIS 실전 국내잔고는 페이지당 약 50행이라 20페이지면 1,000종목
_MAX_PAGES = 20
_TR_CONT_MORE = {"F", "M"}  # 응답 헤더 tr_cont: F/M=다음 페이지 있음, D/E=마지막


# 개별 거래소 먼저 — 실계좌 NASD는 미국 전체라 마지막에 둬야 NYSE·AMEX 종목의 시장이 맞게 잡힌다
_OVERSEAS_BALANCE_QUERY_ORDER = ("NYSE", "AMEX", "NASDAQ")


async def _fetch_balance_pages(
    path: str,
    *,
    is_mock: bool,
    headers: dict[str, str],
    params: dict[str, str],
    ctx_size: int,
) -> list[dict[str, Any]]:
    """잔고 TR을 연속조회 끝까지 호출해 페이지 응답 목록을 돌려준다.

    한 번만 호출하면 첫 페이지(국내 약 50행)를 넘는 보유종목이 빠지고, 동기화가 그 종목을 "매도됨"으로
    지운다. 다음 페이지 여부는 응답 헤더 `tr_cont`로 판정한다(본문 연속키만 보면 마지막 페이지를 다시
    받아 수량이 이중 집계될 수 있음). 다음 요청은 헤더 `tr_cont=N` + 본문의 CTX_AREA 키를 그대로 보낸다.
    """
    fk_param, nk_param = f"CTX_AREA_FK{ctx_size}", f"CTX_AREA_NK{ctx_size}"
    pages: list[dict[str, Any]] = []
    fk = nk = ""
    for page in range(_MAX_PAGES):
        resp_headers: dict[str, str] = {}
        data = await kis_request(
            "GET",
            path,
            is_mock=is_mock,
            headers={**headers, "tr_cont": "N"} if page > 0 else headers,
            params={**params, fk_param: fk, nk_param: nk},
            response_headers=resp_headers,
        )
        pages.append(data)
        if resp_headers.get("tr_cont") not in _TR_CONT_MORE:
            break
        prev = (fk, nk)
        fk = str(data.get(fk_param.lower()) or "")
        nk = str(data.get(nk_param.lower()) or "")
        if not nk.strip():
            # 다음 페이지가 있다는데 키가 없다 — 여기서 멈추면 나머지 보유종목이 "매도됨"으로 지워진다
            raise BalancePaginationError(f"KIS 잔고 연속조회 키가 없습니다({path})")
        if (fk, nk) == prev:
            # 같은 키를 반복하면 같은 페이지가 쌓여 수량이 부풀려진다
            raise BalancePaginationError(f"KIS 잔고 연속조회 키가 반복됩니다({path})")
    else:
        # 부분 목록을 돌려주면 동기화가 나머지 보유종목을 지우므로 실패로 처리해 기존 포지션을 보존한다
        logger.warning("kis_balance_page_limit", path=path, pages=_MAX_PAGES)
        raise BalancePaginationError(f"KIS 잔고 연속조회가 {_MAX_PAGES}페이지를 넘었습니다({path})")
    return pages


async def get_domestic_balance(
    app_key: str,
    app_secret: str,
    access_token: str,
    account_no: str,
    *,
    is_mock: bool,
) -> dict[str, Any]:
    """국내주식 잔고 조회 — 보유종목 + 평가금액."""
    cano, acnt_prdt_cd = split_account_no(account_no)
    tr_id = TR_DOMESTIC_BALANCE_MOCK if is_mock else TR_DOMESTIC_BALANCE_REAL
    headers = auth_headers(app_key, app_secret, access_token, tr_id)

    pages = await _fetch_balance_pages(
        "/uapi/domestic-stock/v1/trading/inquire-balance",
        is_mock=is_mock,
        headers=headers,
        params={
            "CANO": cano,
            "ACNT_PRDT_CD": acnt_prdt_cd,
            "AFHR_FLPR_YN": "N",
            "OFL_YN": "N",
            "INQR_DVSN": "02",
            "UNPR_DVSN": "01",
            "FUND_STTL_ICLD_YN": "N",
            "FNCG_AMT_AUTO_RDPT_YN": "N",
            "PRCS_DVSN": "01",
        },
        ctx_size=100,
    )
    data = pages[0]  # 계좌 합계(output2)는 페이지와 무관하게 같다

    positions = []
    for item in (row for page_data in pages for row in page_data.get("output1", [])):
        qty = int(item.get("hldg_qty", 0))
        if qty <= 0:
            continue
        positions.append(
            {
                "ticker": item.get("pdno"),
                "name": item.get("prdt_name"),
                "market": "KOSPI",
                "qty": qty,
                "avg_price": float(item.get("pchs_avg_pric", 0)),
                "current_price": float(item.get("prpr", 0)),
                "value_krw": float(item.get("evlu_amt", 0)),
                "pnl": float(item.get("evlu_pfls_amt", 0)),
                "pnl_pct": float(item.get("evlu_pfls_rt", 0)),
                "currency": "KRW",
            }
        )

    if not data.get("output2"):
        # 합계가 없으면 총액·예수금이 0으로 저장돼 스냅샷이 급락한다(포지션만 남음)
        raise BalanceResponseError("KIS 국내 잔고 응답에 계좌 합계가 없습니다")
    summary = data["output2"][0]
    # 예수금은 D+2 정산 후 예수금(prvs_rcdl_excc_amt = 가수도정산금액)을 쓴다 — dnca_tot_amt는
    # 당일 결제기준(D+0)이라 매도대금(T+2 결제)이 빠져 매매 직후 총자산이 덜 찬 것처럼 보인다.
    # 키움 d2_entra와 동일 의미. 필드 부재/모의계좌 대비로 dnca_tot_amt 폴백.
    d2_deposit = summary.get("prvs_rcdl_excc_amt")
    deposit_krw = float(d2_deposit) if d2_deposit not in (None, "") else float(summary.get("dnca_tot_amt", 0))
    if d2_deposit in (None, ""):
        logger.warning("kis_deposit_d2_missing_fallback_dnca", dnca_tot_amt=summary.get("dnca_tot_amt"))
    else:
        logger.debug(
            "kis_deposit_raw",
            prvs_rcdl_excc_amt=d2_deposit,
            dnca_tot_amt=summary.get("dnca_tot_amt"),
        )
    return {
        "positions": positions,
        "total_value_krw": float(summary.get("evlu_amt_smtl_amt", 0)),
        "deposit_krw": deposit_krw,
        "invested_krw": float(summary.get("pchs_amt_smtl_amt", 0)),
        "pnl_krw": float(summary.get("evlu_pfls_smtl_amt", 0)),
    }


async def get_orderable_cash(
    app_key: str,
    app_secret: str,
    access_token: str,
    account_no: str,
    *,
    is_mock: bool,
) -> float:
    """주문가능금액 조회 — 미수없는 매수가능금액 (nrcvb_buy_amt)."""
    cano, acnt_prdt_cd = split_account_no(account_no)
    tr_id = TR_DOMESTIC_INQUIRE_PSBL_ORDER_MOCK if is_mock else TR_DOMESTIC_INQUIRE_PSBL_ORDER_REAL
    headers = auth_headers(app_key, app_secret, access_token, tr_id)

    data = await kis_request(
        "GET",
        "/uapi/domestic-stock/v1/trading/inquire-psbl-order",
        is_mock=is_mock,
        headers=headers,
        params={
            "CANO": cano,
            "ACNT_PRDT_CD": acnt_prdt_cd,
            "PDNO": "",
            "ORD_UNPR": "0",
            "ORD_DVSN": "01",
            "CMA_EVLU_AMT_ICLD_YN": "Y",
            "OVRS_ICLD_YN": "N",
        },
    )
    output = data.get("output", {})
    return float(output.get("nrcvb_buy_amt", 0))


async def get_overseas_balance(
    app_key: str,
    app_secret: str,
    access_token: str,
    account_no: str,
    *,
    is_mock: bool,
) -> dict[str, Any]:
    """해외주식 잔고 조회 — NYSE/NASDAQ/AMEX 전 거래소 합산."""
    cano, acnt_prdt_cd = split_account_no(account_no)
    tr_id = TR_OVERSEAS_BALANCE_MOCK if is_mock else TR_OVERSEAS_BALANCE_REAL
    headers = auth_headers(app_key, app_secret, access_token, tr_id)

    all_positions: list[dict] = []
    failed_exchanges: list[str] = []
    seen_tickers: set[str] = set()

    # 거래소별로 호출한다. 공식 문서상 OVRS_EXCG_CD=NASD가 [모의]는 나스닥, [실전]은 "미국전체"라 실계좌는 NYSE·AMEX
    # 종목이 NASD 응답에도 나온다 — 합치면 평가액이 2배가 되므로 개별 거래소를 먼저 조회하고 ticker로 중복을 거른다.
    for market_name in _OVERSEAS_BALANCE_QUERY_ORDER:
        exchange_code = OVERSEAS_MARKET_CODES[market_name]
        try:
            pages = await _fetch_balance_pages(
                "/uapi/overseas-stock/v1/trading/inquire-balance",
                is_mock=is_mock,
                headers=headers,
                params={
                    "CANO": cano,
                    "ACNT_PRDT_CD": acnt_prdt_cd,
                    "OVRS_EXCG_CD": exchange_code,
                    "TR_CRCY_CD": "USD",
                },
                ctx_size=200,
            )
        except KisTokenExpiredError:
            raise
        except Exception as e:
            # 부분 결과를 정상값처럼 반환하면 호출부가 실패 거래소 종목을 "매도됨"으로 보고
            # 포지션을 지우고 "해외 없음"을 캐싱한다 — 실패 거래소를 기록해 뒀다가 루프 뒤 raise.
            logger.warning("kis_overseas_exchange_fetch_failed", exchange=exchange_code, error=redact_secrets(str(e)))
            failed_exchanges.append(exchange_code)
            continue

        for item in (row for page_data in pages for row in page_data.get("output1", [])):
            qty = int(item.get("ovrs_cblc_qty", 0))
            ticker = item.get("ovrs_pdno")
            if qty <= 0 or ticker in seen_tickers:
                continue
            seen_tickers.add(ticker)
            all_positions.append(
                {
                    "ticker": ticker,
                    "name": item.get("ovrs_item_name"),
                    "market": market_name,
                    "qty": qty,
                    "avg_price": float(item.get("pchs_avg_pric", 0)),
                    "current_price": float(item.get("now_pric2", 0)),
                    "value_usd": float(item.get("ovrs_stck_evlu_amt", 0)),
                    "pnl_usd": float(item.get("frcr_evlu_pfls_amt", 0)),
                    "pnl_pct": float(item.get("evlu_pfls_rt", 0)),
                    "currency": "USD",
                }
            )

    if failed_exchanges:
        # 나머지 거래소 조회는 끝까지 시도(로그 확보)하되, 결과는 불완전하므로 실패로 전파 →
        # fetch_overseas_cached가 ok=False(미확인)로 처리해 예수금·해외 포지션을 보존한다.
        raise RuntimeError(f"KIS 해외잔고 조회 실패 거래소: {', '.join(failed_exchanges)}")

    # None = 미확인. 0.0으로 두면 asset_service가 "확정값"으로 보고 기존 달러 예수금을 지운다.
    # 예수금 조회 실패가 보유종목 동기화까지 실패시키지 않게 삼키고 미확인으로 둔다.
    deposit_usd: float | None
    try:
        deposit_usd = await get_overseas_deposit_usd(app_key, app_secret, access_token, account_no, is_mock=is_mock)
    except KisTokenExpiredError:
        raise
    except Exception as e:
        logger.warning("kis_overseas_deposit_fetch_failed", error=redact_secrets(str(e)))
        deposit_usd = None

    return {
        "positions": all_positions,
        "total_value_usd": sum(p["value_usd"] for p in all_positions),
        "deposit_usd": deposit_usd,
    }


def _parse_deposit_usd(data: dict[str, Any]) -> float | None:
    """체결기준현재잔고 응답의 USD 행 `frcr_dncl_amt_2`(외화예수금액2).

    `output2`는 **외화를 가진 통화만** 행으로 온다 — 외화가 없는 계좌는 빈 목록(2026-12-23 실계좌 8개 확인,
    합계 `output3`의 외화 사용가능금액도 0). 그래서 정상 응답에 USD 행이 없으면 0으로 확정한다.
    `output2` 칸 자체가 없거나 USD 행의 값이 비면 None(미확인 — 0으로 덮으면 저장값을 지운다).
    단일 객체로 와도 받는다.
    """
    rows = data.get("output2")
    if rows is None:
        return None
    if isinstance(rows, dict):
        rows = [rows]
    for row in rows:
        if not isinstance(row, dict) or (row.get("crcy_cd") or "").strip().upper() != "USD":
            continue
        raw_deposit = row.get("frcr_dncl_amt_2")
        if raw_deposit in (None, ""):
            return None
        return float(raw_deposit)
    return 0.0


async def get_overseas_deposit_usd(
    app_key: str,
    app_secret: str,
    access_token: str,
    account_no: str,
    *,
    is_mock: bool,
) -> float | None:
    """해외 달러 예수금 — 체결기준현재잔고(CTRP6504R) 한 번(plans/250).

    외화 기준(`WCRC_FRCR_DVSN_CD=02`)·미국 전체로 조회해 통화별 행 중 USD를 읽는다(행이 없으면 0). 실패는 그대로 raise
    (호출부가 미확인으로 처리).
    """
    cano, acnt_prdt_cd = split_account_no(account_no)
    tr_id = TR_OVERSEAS_PRESENT_BALANCE_MOCK if is_mock else TR_OVERSEAS_PRESENT_BALANCE_REAL
    data = await kis_request(
        "GET",
        "/uapi/overseas-stock/v1/trading/inquire-present-balance",
        is_mock=is_mock,
        headers=auth_headers(app_key, app_secret, access_token, tr_id),
        params={
            "CANO": cano,
            "ACNT_PRDT_CD": acnt_prdt_cd,
            "WCRC_FRCR_DVSN_CD": "02",
            "NATN_CD": "840",
            "TR_MKET_CD": "00",
            "INQR_DVSN_CD": "00",
        },
    )
    return _parse_deposit_usd(data)
