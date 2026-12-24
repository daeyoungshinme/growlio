"""증권사 거래내역 응답 확인(plans/203 배치 0) — 읽기 전용, 주문 없음.

입출금·배당 자동 가져오기를 붙이기 전에 실계좌 응답 모양을 확인한다. 계좌 하나의 거래내역 API를 불러
응답 최상위 키, 행 수, 앞쪽 몇 행을 출력한다. 계좌번호처럼 보이는 필드는 가린다.

    cd backend && uv run python scripts/probe_broker_transactions.py <계좌 UUID> [--days 60]
    # KIS: 기간별계좌권리현황조회의 경로·TR ID를 포털에서 확인해 넘긴다
    uv run python scripts/probe_broker_transactions.py <UUID> --kis-path /uapi/... --kis-tr CTRGA011R
    # 메리츠: 파라미터 없이는 분류 결과, 넘기면 원본 한 페이지(`from`·`to` YYYYMMDD)
    uv run python scripts/probe_broker_transactions.py <UUID> --meritz-params '{"from":"20261101","to":"20261107"}'
    # 메리츠 환전 내역과 평균 환전 환율(plans/228) — 앱의 "1달러 환율"은 현재 평가환율이라 비교 대상이 아니다
    uv run python scripts/probe_broker_transactions.py <UUID> --meritz-fx
    # 증권사가 평균 환율·원화 매입금액을 직접 주는지(plans/260) — 환전 내역 계산값과 나란히 본다
    uv run python scripts/probe_broker_transactions.py <키움 UUID> --kiwoom-fx-fields
    uv run python scripts/probe_broker_transactions.py <메리츠 UUID> --meritz-fx-fields

`backend/.env`의 DATABASE_URL에서 계좌를 읽는다. 토큰이 만료됐으면 새로 받아 DB에 저장한다(평소 동기화와 같음).
키움 계좌는 등록된 IP(로컬 PC)에서만 부를 수 있다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from datetime import timedelta
from typing import Any

_MASK_HINTS = ("acnt", "acnm", "cano", "account", "acct")  # 메리츠 cnft_acnm = 상대 은행 계좌번호·이름
_SHOW_ROWS = 5


def _mask(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("***" if any(h in k.lower() for h in _MASK_HINTS) else _mask(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    return value


def _report(title: str, data: dict[str, Any]) -> None:
    print(f"\n=== {title} ===")
    print("최상위 키:", list(data.keys()))
    for key, value in data.items():
        if isinstance(value, list):
            print(f"- {key}: {len(value)}행")
            for row in value[:_SHOW_ROWS]:
                print("   ", json.dumps(_mask(row), ensure_ascii=False))
        elif isinstance(value, dict):
            print(f"- {key}:", json.dumps(_mask(value), ensure_ascii=False)[:500])
        else:
            print(f"- {key}:", "***" if any(h in key.lower() for h in _MASK_HINTS) else value)


def _num(value: Any) -> float:
    try:
        return float(str(value).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _ratio(krw: Any, usd: Any) -> float | None:
    """원화 ÷ 달러 — 원화 금액이면 환율 범위(수백~수천)가 나온다."""
    return round(abs(_num(krw)) / abs(_num(usd)), 4) if _num(usd) else None


async def _kiwoom_token(account, db, cache) -> str:
    from app.kiwoom.auth import get_access_token
    from app.services.accounts.credential_service import decrypt

    return await get_access_token(
        decrypt(account.kiwoom_app_key),
        decrypt(account.kiwoom_app_secret),
        is_mock=account.is_mock_mode,
        cache=cache,
        db=db,
        user_id=str(account.user_id),
        account_id=str(account.id),
    )


async def _kiwoom_fx_fields(account, db, cache, end) -> None:
    """키움 평가금액·잔고 TR의 환율·원화 금액 필드와 환전 내역 이동평균을 나란히 출력한다(plans/260)."""
    from app.kiwoom.client import KiwoomApiError, auth_headers, kiwoom_request
    from app.kiwoom.forex import get_conversions
    from app.providers._fx_history import FIRST_DAY
    from app.services.fx_gain_service import UnmatchedCancellationError, average_rate

    if account.is_mock_mode:
        raise SystemExit("모의 계좌는 미국 TR을 부를 수 없습니다")
    token = await _kiwoom_token(account, db, cache)

    async def call(api_id: str, body: dict[str, Any]) -> dict[str, Any] | None:
        await asyncio.sleep(1.0)  # 연달아 부르면 429
        try:
            return await kiwoom_request(
                "POST", "/api/us/acnt", is_mock=False, headers=auth_headers(token, api_id), json=body
            )
        except KiwoomApiError as exc:
            print(f"\n=== {api_id} {body} 오류: {exc}")
            return None

    deposit = await call("ust21110", {})
    if deposit:
        _report("ust21110 해외주식 예수금", deposit)
        for row in deposit.get("result_list") or []:
            if row.get("crnc_code") == "USD":
                # 외화장부금액(원) ÷ 외화예수금 — 산식 불명(2026-12-24 실측 1,327.49 vs 이동평균 1,291.78)
                print("fc_booka ÷ fc_entra:", _ratio(row.get("fc_booka"), row.get("fc_entra")))

    # ust21121의 chg_evlt_amt·chg_profit_amt는 계좌 전체(주식+예수금)의 원화 환산 평가액·평가손익이다(환차손익 아님)
    for exrt_tp, label in (("0", "기준환율"), ("1", "계좌적용환율")):
        data = await call("ust21121", {"exrt_tp": exrt_tp})
        if data:
            _report(f"ust21121 원장 평가금액 exrt_tp={exrt_tp}({label})", data)

    data = await call("ust21120", {"exrt_tp": "0"})
    if data:
        _report("ust21120 통화별 예수금·평가금 exrt_tp=0", data)

    data = await call("ust21070", {})
    if data:
        _report("ust21070 원장잔고", data)
        print("\n종목별 매입금액(원) ÷ 매입금액(USD) — 실측상 매수일 환율이 아니라 현재 exch_rate:")
        for row in data.get("result_list") or []:
            print(
                "   ",
                row.get("stk_cd"),
                f"book_amt={row.get('frgn_stk_book_amt')}",
                f"book_amt_krw={row.get('frgn_stk_book_amt_krw')}",
                f"exch_rate={row.get('exch_rate')}",
                "→",
                _ratio(row.get("frgn_stk_book_amt_krw"), row.get("frgn_stk_book_amt")),
            )
        print(
            "합계:",
            _ratio(
                data.get("tot_prch_amt_krw"),
                sum(_num(r.get("frgn_stk_book_amt")) for r in data.get("result_list") or []),
            ),
        )

    conversions = [c for _, c in await get_conversions(token, FIRST_DAY, end)]
    try:
        print("\n환전 내역 이동평균(앱 계산값):", average_rate(conversions), f"({len(conversions)}건)")
    except UnmatchedCancellationError as exc:
        print("\n환전 내역 이동평균: 계산 불가 -", exc)


async def _kiwoom(account, db, cache, start, end) -> None:
    from app.kiwoom.client import KiwoomApiError, auth_headers, kiwoom_request
    from app.kiwoom.history import API_ID_DOMESTIC_TRANSACTIONS, API_ID_OVERSEAS_TRANSACTIONS, get_cash_rows

    token = await _kiwoom_token(account, db, cache)
    s, e = start.strftime("%Y%m%d"), end.strftime("%Y%m%d")
    body = {"strt_dt": s, "end_dt": e, "tp": "1", "stk_cd": "", "crnc_cd": "", "gds_tp": "0"}
    body |= {"frgn_stex_code": "", "dmst_stex_tp": "%"}
    try:
        data = await kiwoom_request(
            "POST",
            "/api/dostk/acnt",
            is_mock=account.is_mock_mode,
            headers=auth_headers(token, API_ID_DOMESTIC_TRANSACTIONS),
            json=body,
        )
        _report("키움 국내 kt00015 tp=1", data)
        if not account.is_mock_mode:
            data = await kiwoom_request(
                "POST",
                "/api/us/acnt",
                is_mock=False,
                headers=auth_headers(token, API_ID_OVERSEAS_TRANSACTIONS),
                json={"strt_dt": s, "end_dt": e, "tp": "1", "krw_repl_skip_yn": "N"},
            )
            _report("키움 미국 ust21100 tp=1", data)
    except KiwoomApiError as exc:
        print("원본 조회 오류:", exc)
    # 가져오기가 실제로 저장할 분류 결과(연속조회·기간 나누기 포함)
    rows = await get_cash_rows(token, start, end, is_mock=account.is_mock_mode)
    print(f"\n=== 분류 결과 {len(rows)}건 ===")
    for row in sorted(rows, key=lambda r: r.day):
        print("   ", row.day, row.kind, row.amount, row.currency, row.ticker or "", row.ticker_name or "")


async def _meritz_fx(token: str, end) -> None:
    from app.meritz.forex import fetch_history_rows, parse_conversions
    from app.providers._fx_history import FIRST_DAY
    from app.services.fx_gain_service import UnmatchedCancellationError, average_rate

    rows = await fetch_history_rows(token, FIRST_DAY, end)
    print(f"\n=== 환전 내역 {len(rows)}건 ===")
    fields = (
        "tr_date",
        "aplt_hour",
        "aplt_srno",
        "mnec_clcd",
        "crcd",
        "aply_exrt",
        "frcr_tr_amt",
        "tr_amt",
        "rspn_cntt",
    )
    for row in rows:
        print("   ", " | ".join(f"{k}={row.get(k)}" for k in fields))
    conversions = [c for _, c in parse_conversions(rows)]
    bought = [c for c in conversions if c.side == "BUY"]
    usd = sum(c.usd for c in bought)
    print("구분별 건수:", {s: sum(c.side == s for c in conversions) for s in ("BUY", "SELL", "CANCEL")})
    try:
        print("이동평균 환율:", average_rate(conversions))
    except UnmatchedCancellationError as e:
        print("이동평균 환율: 계산 불가 -", e)
    print("전체 매수 가중평균(취소 반영 안 함):", round(sum(c.krw for c in bought) / usd, 4) if usd else None)


async def _meritz_fx_fields(token: str) -> None:
    """메리츠 통합 보유의 해외 행(J) 매입금액이 원화인지, 해외 잔고 매수금액과 나란히 본다(plans/260)."""
    from app.meritz.balance import fetch_all_pages
    from app.meritz.constants import (
        MERITZ_HOLDINGS_PATH,
        MERITZ_OVERSEAS_CURRENCIES_PATH,
        MERITZ_OVERSEAS_HOLDINGS_PATH,
        OVERSEAS_ROW_FLAG,
    )

    integrated = await fetch_all_pages(token, MERITZ_HOLDINGS_PATH, {"nthn_rmnd_incu_yn": "N"})
    overseas = await fetch_all_pages(token, MERITZ_OVERSEAS_HOLDINGS_PATH)
    currencies = await fetch_all_pages(token, MERITZ_OVERSEAS_CURRENCIES_PATH)
    print("\n=== 외화잔고 ===")
    for row in currencies:
        print("   ", json.dumps(_mask(row), ensure_ascii=False))
    byov = {str(r.get("ovrs_stck_symb_iscd") or "").strip(): r for r in overseas}
    print("\n=== 해외 행(J): 통합 byng_amt vs 해외 byov_camt ===")
    for row in integrated:
        if str(row.get("pros_trgt_cls_code") or "").strip() != OVERSEAS_ROW_FLAG:
            continue
        symbol = str(row.get("iscd") or "").split(".")[0].strip()
        other = byov.get(symbol, {})
        print(
            "   ",
            symbol,
            f"byng_amt={row.get('byng_amt')}",
            f"vltn_amt={row.get('vltn_amt')}",
            f"byov_camt={other.get('byov_camt')}",
            f"avrg_unpr={other.get('avrg_unpr')}",
            f"rmnd_dqty={other.get('rmnd_dqty')}",
            f"exrt={other.get('exrt')}",
            "→ byng_amt÷byov_camt:",
            _ratio(row.get("byng_amt"), other.get("byov_camt")),
        )
    if overseas:
        print("해외 잔고 첫 행 전체:", json.dumps(_mask(overseas[0]), ensure_ascii=False))


async def _meritz(account, db, cache, start, end, params_json: str | None, fx: bool, fx_fields: bool = False) -> None:
    from app.meritz.auth import get_access_token
    from app.meritz.client import meritz_request
    from app.services.accounts.credential_service import decrypt

    token = await get_access_token(
        decrypt(account.meritz_app_key),
        decrypt(account.meritz_app_secret),
        cache=cache,
        db=db,
        user_id=str(account.user_id),
        account_id=str(account.id),
    )
    if fx:
        await _meritz_fx(token, end)
        return
    if fx_fields:
        await _meritz_fx_fields(token)
        return
    if params_json:
        params = json.loads(params_json)
        data = await meritz_request("GET", "/accounts/v1/me/transactions", access_token=token, params=params)
        _report(f"메리츠 /accounts/v1/me/transactions params={params}", data)
        return
    # 가져오기가 실제로 저장할 분류 결과(기간 나누기·연속조회 포함). 이자는 저장할 때 월별로 합친다
    from app.meritz.history import get_cash_rows

    rows = await get_cash_rows(token, start, end)
    print(f"\n=== 분류 결과 {len(rows)}건 ===")
    for r in sorted(rows, key=lambda r: r.day):
        print("   ", r.day, r.kind, r.amount, r.currency, r.fx_rate or "", r.ticker or "", r.ticker_name or "")


async def _kis(account, db, cache, start, end, path: str | None, tr_id: str | None, extra: str | None) -> None:
    from app.kis.auth import get_access_token
    from app.kis.client import auth_headers, kis_request, split_account_no
    from app.services.accounts.credential_service import decrypt

    if not path or not tr_id:
        print("KIS는 --kis-path와 --kis-tr이 필요합니다(기간별계좌권리현황조회 — API 포털에서 확인).")
        return
    app_key, app_secret = decrypt(account.kis_app_key), decrypt(account.kis_app_secret)
    token = await get_access_token(
        app_key,
        app_secret,
        is_mock=account.is_mock_mode,
        cache=cache,
        db=db,
        user_id=str(account.user_id),
        account_id=str(account.id),
    )
    cano, prdt = split_account_no(account.kis_account_no)
    params = {
        "CANO": cano,
        "ACNT_PRDT_CD": prdt,
        "INQR_STRT_DT": start.strftime("%Y%m%d"),
        "INQR_END_DT": end.strftime("%Y%m%d"),
        "CTX_AREA_FK100": "",
        "CTX_AREA_NK100": "",
    }
    params |= json.loads(extra) if extra else {}
    data = await kis_request(
        "GET",
        path,
        is_mock=account.is_mock_mode,
        headers=auth_headers(app_key, app_secret, token, tr_id),
        params=params,
    )
    _report(f"KIS {tr_id} {path}", data)


async def main() -> None:
    # Windows 콘솔(cp949)은 한국어 외 문자(—)를 못 찍어 도움말·응답 출력이 죽는다
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("account_id")
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--kis-path")
    parser.add_argument("--kis-tr")
    parser.add_argument("--meritz-params")
    parser.add_argument("--meritz-fx", action="store_true", help="환전 내역과 평균 환전 환율")
    parser.add_argument("--kiwoom-fx-fields", action="store_true", help="키움 환율·원화 매입금액 필드(plans/260)")
    parser.add_argument("--meritz-fx-fields", action="store_true", help="메리츠 해외 행 매입금액 통화(plans/260)")
    parser.add_argument("--kis-params", help='추가 쿼리 JSON, 예: {"INQR_DVSN":"03"}')
    args = parser.parse_args()

    from app.core.cache_store import get_cache_store
    from app.core.database import AsyncSessionLocal
    from app.models.asset import AssetAccount
    from app.utils.kst import today_kst

    end = today_kst()
    start = end - timedelta(days=args.days)
    cache = await get_cache_store()
    async with AsyncSessionLocal() as db:
        account = await db.get(AssetAccount, uuid.UUID(args.account_id))
        if account is None:
            raise SystemExit("계좌를 찾을 수 없습니다")
        print(f"계좌: {account.name} ({account.data_source}) 기간 {start} ~ {end}")
        if account.data_source == "KIWOOM_API" and args.kiwoom_fx_fields:
            await _kiwoom_fx_fields(account, db, cache, end)
        elif account.data_source == "KIWOOM_API":
            await _kiwoom(account, db, cache, start, end)
        elif account.data_source == "MERITZ_API":
            await _meritz(account, db, cache, start, end, args.meritz_params, args.meritz_fx, args.meritz_fx_fields)
        elif account.data_source == "KIS_API":
            await _kis(account, db, cache, start, end, args.kis_path, args.kis_tr, args.kis_params)
        else:
            raise SystemExit(f"이 스크립트가 다루지 않는 연동입니다: {account.data_source}")


if __name__ == "__main__":
    asyncio.run(main())
