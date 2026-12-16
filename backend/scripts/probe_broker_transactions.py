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


async def _kiwoom(account, db, cache, start, end) -> None:
    from app.kiwoom.auth import get_access_token
    from app.kiwoom.client import KiwoomApiError, auth_headers, kiwoom_request
    from app.kiwoom.history import API_ID_DOMESTIC_TRANSACTIONS, API_ID_OVERSEAS_TRANSACTIONS, get_cash_rows
    from app.services.accounts.credential_service import decrypt

    token = await get_access_token(
        decrypt(account.kiwoom_app_key),
        decrypt(account.kiwoom_app_secret),
        is_mock=account.is_mock_mode,
        cache=cache,
        db=db,
        user_id=str(account.user_id),
        account_id=str(account.id),
    )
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


async def _meritz(account, db, cache, start, end, params_json: str | None, fx: bool) -> None:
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
        if account.data_source == "KIWOOM_API":
            await _kiwoom(account, db, cache, start, end)
        elif account.data_source == "MERITZ_API":
            await _meritz(account, db, cache, start, end, args.meritz_params, args.meritz_fx)
        elif account.data_source == "KIS_API":
            await _kis(account, db, cache, start, end, args.kis_path, args.kis_tr, args.kis_params)
        else:
            raise SystemExit(f"이 스크립트가 다루지 않는 연동입니다: {account.data_source}")


if __name__ == "__main__":
    asyncio.run(main())
