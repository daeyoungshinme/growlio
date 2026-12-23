"""실계좌 확인 목록(docs/remaining-tasks.md P1) 중 조회만으로 판정되는 항목 점검(plans/244) — 읽기 전용, 주문 없음.

계좌 하나를 받아 그 증권사에 해당하는 항목을 차례로 조회하고, 항목마다 "판정:" 줄을 찍는다.
계좌번호처럼 보이는 값은 찍지 않는다.

    cd backend && uv run python scripts/probe_account_checks.py <계좌 UUID>

매매 직후에만 판정되는 항목(해외 매도 대금이 바로 잡히는지, 매수 직후 달러가 바로 주는지)은 매매 전에
`--save`로 달러 값을 저장하고, 매매 직후 `--compare`로 비교한다. 금액은 그 매매의 달러 금액이다.

    uv run python scripts/probe_account_checks.py <UUID> --save before.json
    (증권사 앱에서 해외 매도 또는 매수)
    uv run python scripts/probe_account_checks.py <UUID> --compare before.json --sold-usd 512.30
    uv run python scripts/probe_account_checks.py <UUID> --compare before.json --bought-usd 498.10

`backend/.env`의 DATABASE_URL에서 계좌를 읽는다. 토큰이 만료됐으면 새로 받아 DB에 저장한다(평소 동기화와 같음).
키움 계좌는 등록된 IP(로컬 PC)에서만 부를 수 있다. 결과는 docs/remaining-tasks.md의 해당 줄에 날짜와 함께 적는다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import uuid
from collections.abc import Iterable
from datetime import timedelta
from pathlib import Path
from typing import Any

# 매매 금액과 예수금 변화가 이만큼 안에서 맞으면 "반영됨"으로 본다 — 환전·수수료 몇 센트 차이를 흡수한다
_ABS_TOL_USD = 1.0
_REL_TOL = 0.02

REFLECTED = "reflected"
NOT_REFLECTED = "not_reflected"
UNCLEAR = "unclear"


# ── 판정(순수 함수 — 테스트 대상) ──────────────────────────────────────────────


def judge_delta(delta: float, expected: float) -> str:
    """예수금 변화 `delta`가 매매 금액 `expected`(부호 포함)만큼 움직였는지.

    0 근처면 NOT_REFLECTED, `expected` 근처면 REFLECTED, 그 사이·반대 방향은 UNCLEAR(부분 체결·다른 매매).
    """
    tol = max(_ABS_TOL_USD, abs(expected) * _REL_TOL)
    if abs(delta - expected) <= tol:
        return REFLECTED
    if abs(delta) <= tol:
        return NOT_REFLECTED
    return UNCLEAR


def deposit_match_verdict(light: float | None, stored: float | None) -> str:
    """경량 조회 달러와 저장된 동기화 값. 응답에 칸이 없으면(None) "다름"이 아니라 비교 불가다(2026-12-22 실측)."""
    if light is None:
        return "응답에 달러 칸이 없어 비교 불가 — 동기화도 같은 칸을 읽으므로 달러가 확정되지 않는다"
    if stored is None:
        return "저장된 동기화 값이 없어 비교 불가"
    if abs(float(stored) - light) < 0.01:
        return "같음"
    return "다름 — 동기화 뒤 달러가 움직였는지 먼저 보고, 그대로면 경량 조회를 고친다"


def nasd_overlap(per_exchange: dict[str, list[str]]) -> list[str]:
    """NASD 응답에 NYSE·AMEX 응답 종목이 다시 나오는지(실전 NASD = 미국 전체, plans/109)."""
    others = set(per_exchange.get("NYSE", [])) | set(per_exchange.get("AMEX", []))
    return sorted(others & set(per_exchange.get("NASDAQ", [])))


_DOMESTIC_CODE = re.compile(r"^[0-9A-Z]{6}$")


def odd_ticker_codes(raw_codes: Iterable[str], strip) -> list[tuple[str, str]]:
    """원본 종목코드와 앱이 저장할 코드가 6자리 영숫자가 아닌 것(신형 영숫자 코드 `0046A0` 등, plans/181)."""
    odd = []
    for raw in raw_codes:
        stored = strip(str(raw or "").strip())
        if not _DOMESTIC_CODE.match(stored) or not stored[:1].isdigit():
            odd.append((str(raw), stored))
    return odd


def empty_string_counts(rows: Iterable[dict[str, Any]], fields: Iterable[str]) -> dict[str, int]:
    """필드가 빈 문자열("")로 온 행 수 — 0으로 읽혀 잔량 0·예수금 0이 되는 경우(plans/181)."""
    fields = tuple(fields)
    counts = dict.fromkeys(fields, 0)
    for row in rows:
        for f in fields:
            if f in row and str(row[f]).strip() == "":
                counts[f] += 1
    return counts


def compare_snapshots(
    before: dict[str, float | None],
    after: dict[str, float | None],
    *,
    sold_usd: float | None,
    bought_usd: float | None,
) -> list[str]:
    """저장한 달러 값과 지금 값을 비교해 판정 줄을 만든다. 매매 금액이 없으면 변화만 보인다."""
    expected = sold_usd if sold_usd is not None else (-bought_usd if bought_usd is not None else None)
    lines = []
    for key in sorted(set(before) | set(after)):
        b, a = before.get(key), after.get(key)
        if b is None or a is None:
            lines.append(f"- {key}: 비교 불가(전 {b}, 후 {a})")
            continue
        delta = round(a - b, 4)
        line = f"- {key}: {b} → {a} (변화 {delta:+})"
        if expected is not None:
            line += f" → {_VERDICT_LABEL[judge_delta(delta, expected)]}"
        lines.append(line)
    return lines


_VERDICT_LABEL = {
    REFLECTED: "매매 금액만큼 바로 반영됨",
    NOT_REFLECTED: "아직 반영 안 됨",
    UNCLEAR: "판정 불가(부분 체결·다른 매매·환전이 섞였는지 확인)",
}


# ── 증권사별 조회 ──────────────────────────────────────────────────────────────


def present_currency_rows(data: dict[str, Any]) -> str:
    """체결기준현재잔고 output2의 통화별 (통화, 외화예수금) 요약 — 행이 없으면 그렇게 적는다."""
    rows = data.get("output2") or []
    if isinstance(rows, dict):
        rows = [rows]
    parts = [f"{r.get('crcy_cd') or '?'}={r.get('frcr_dncl_amt_2', '칸 없음')}" for r in rows if isinstance(r, dict)]
    return "행: " + (", ".join(parts) if parts else "없음")


def _print_verdict(text: str) -> None:
    print(f"  판정: {text}")


async def _kis(account, db, cache, *, run_checks: bool) -> dict[str, float | None]:
    from app.kis.auth import get_access_token
    from app.kis.balance import get_overseas_deposit_usd
    from app.kis.client import auth_headers, kis_request, split_account_no
    from app.kis.constants import (
        OVERSEAS_MARKET_CODES,
        TR_OVERSEAS_BALANCE_MOCK,
        TR_OVERSEAS_BALANCE_REAL,
        TR_OVERSEAS_PERIOD_PROFIT_REAL,
        TR_OVERSEAS_PRESENT_BALANCE_MOCK,
        TR_OVERSEAS_PRESENT_BALANCE_REAL,
    )
    from app.services.accounts.credential_service import decrypt
    from app.utils.kst import today_kst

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
    light = await get_overseas_deposit_usd(
        app_key, app_secret, token, account.kis_account_no, is_mock=account.is_mock_mode
    )
    if not run_checks:
        return {"kis_frcr_dncl_amt_2": light}

    print("\n[124] 경량 달러 예수금 = 동기화 값")
    print(f"  경량 조회 {light} / 저장된 동기화 값 {account.deposit_usd} (확정 시각 {account.deposit_usd_synced_at})")
    _print_verdict(deposit_match_verdict(light, account.deposit_usd))

    print("\n[250] 체결기준현재잔고(CTRP6504R) 통화별 행")
    present_tr = TR_OVERSEAS_PRESENT_BALANCE_MOCK if account.is_mock_mode else TR_OVERSEAS_PRESENT_BALANCE_REAL
    present = await kis_request(
        "GET",
        "/uapi/overseas-stock/v1/trading/inquire-present-balance",
        is_mock=account.is_mock_mode,
        headers=auth_headers(app_key, app_secret, token, present_tr),
        params={
            "CANO": cano,
            "ACNT_PRDT_CD": prdt,
            "WCRC_FRCR_DVSN_CD": "02",
            "NATN_CD": "840",
            "TR_MKET_CD": "00",
            "INQR_DVSN_CD": "00",
        },
    )
    print(f"  {present_currency_rows(present)}")
    _print_verdict(
        f"달러 예수금 {light}달러로 확정(외화가 없으면 행이 오지 않아 0) — 동기화도 이 값을 쓴다"
        if light is not None
        else "output2 칸이 없거나 USD 행 값이 비어 미확인 — 응답 모양이 바뀌었는지 확인 필요"
    )

    print("\n[109] NYSE 종목 이중 집계")
    tr_id = TR_OVERSEAS_BALANCE_MOCK if account.is_mock_mode else TR_OVERSEAS_BALANCE_REAL
    headers = auth_headers(app_key, app_secret, token, tr_id)
    per_exchange: dict[str, list[str]] = {}
    for market in ("NYSE", "AMEX", "NASDAQ"):
        data = await kis_request(
            "GET",
            "/uapi/overseas-stock/v1/trading/inquire-balance",
            is_mock=account.is_mock_mode,
            headers=headers,
            params={
                "CANO": cano,
                "ACNT_PRDT_CD": prdt,
                "OVRS_EXCG_CD": OVERSEAS_MARKET_CODES[market],
                "TR_CRCY_CD": "USD",
                "CTX_AREA_FK200": "",
                "CTX_AREA_NK200": "",
            },
        )
        per_exchange[market] = [str(r.get("ovrs_pdno")) for r in data.get("output1", []) if r.get("ovrs_pdno")]
        print(f"  {market}: 종목 {per_exchange[market]}")
    overlap = nasd_overlap(per_exchange)
    _print_verdict(
        f"NASD 응답에 NYSE·AMEX 종목이 다시 나옴 {overlap} — 앱은 종목으로 중복을 거르므로 이중 집계 없음"
        if overlap
        else "NASD 응답에 겹치는 종목 없음"
    )

    if account.is_mock_mode:
        print("\n[181] 해외 기간손익 연속키: 모의 계좌는 이 TR을 지원하지 않아 건너뜀")
        return {"kis_frcr_dncl_amt_2": light}
    print("\n[181] 해외 기간손익 마지막 페이지의 본문 연속키")
    end = today_kst()
    profit_headers = auth_headers(app_key, app_secret, token, TR_OVERSEAS_PERIOD_PROFIT_REAL)
    fk = nk = ""
    for page in range(10):
        resp_headers: dict[str, str] = {}
        data = await kis_request(
            "GET",
            "/uapi/overseas-stock/v1/trading/inquire-period-profit",
            is_mock=False,
            headers={**profit_headers, "tr_cont": "N"} if page else profit_headers,
            params={
                "CANO": cano,
                "ACNT_PRDT_CD": prdt,
                "OVRS_EXCG_CD": "",
                "NATN_CD": "",
                "CRCY_CD": "",
                "PDNO": "",
                "INQR_STRT_DT": f"{end.year - 1}0101",  # 지난해부터 — 쪽이 여러 개 나오게
                "INQR_END_DT": f"{end:%Y%m%d}",
                "WCRC_FRCR_DVSN_CD": "02",
                "CTX_AREA_FK200": fk,
                "CTX_AREA_NK200": nk,
            },
            response_headers=resp_headers,
        )
        output1 = data.get("output1")
        rows: list[Any] = output1 if isinstance(output1, list) else []
        next_nk = str(data.get("ctx_area_nk200") or "").strip()
        has_summary = isinstance(data.get("output2"), dict) and "ovrs_rlzt_pfls_tot_amt" in data["output2"]
        print(
            f"  {page + 1}쪽: 행 {len(rows)} / 헤더 tr_cont={resp_headers.get('tr_cont')!r}"
            f" / 본문 연속키 {'있음' if next_nk else '없음'} / 합계 {'있음' if has_summary else '없음'}"
        )
        if resp_headers.get("tr_cont") not in {"F", "M"}:
            _print_verdict(
                "마지막 쪽(헤더 기준)에도 본문 연속키가 옴 — 앱은 본문 키로 한 쪽을 더 읽는다. 합계가 없으면 금액 과대"
                if next_nk
                else "마지막 쪽에 본문 연속키 없음 — 문제 없음"
            )
            break
        if not next_nk or next_nk == nk:
            _print_verdict("헤더는 다음 쪽이 있다는데 본문 키가 없거나 반복됨 — 응답 원문을 확인")
            break
        fk, nk = str(data.get("ctx_area_fk200") or "").strip(), next_nk
    return {"kis_frcr_dncl_amt_2": light}


async def _kiwoom(account, db, cache, *, run_checks: bool) -> dict[str, float | None]:
    from app.kiwoom.auth import get_access_token
    from app.kiwoom.balance import _fetch_list_pages, _parse_num, _strip_ticker_prefix
    from app.kiwoom.client import auth_headers, kiwoom_request
    from app.kiwoom.constants import API_ID_DOMESTIC_BALANCE, API_ID_OVERSEAS_DEPOSIT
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
    deposit = await kiwoom_request(
        "POST",
        "/api/us/acnt",
        is_mock=account.is_mock_mode,
        headers=auth_headers(token, API_ID_OVERSEAS_DEPOSIT),
        json={},
    )
    usd_row: dict[str, Any] = next((r for r in deposit.get("result_list", []) if r.get("crnc_code") == "USD"), {})
    # fc_entra가 동기화 값이고, 나머지 금액 칸은 매도 직후 어느 칸이 움직이는지 보려고 함께 저장한다
    snapshot: dict[str, float | None] = {
        f"kiwoom_{k}": _parse_num(v) for k, v in sorted(usd_row.items()) if k != "crnc_code" and _looks_numeric(v)
    }
    if not run_checks:
        return snapshot

    print("\n[124] 경량 달러 예수금 = 동기화 값")
    light = snapshot.get("kiwoom_fc_entra")
    print(f"  fc_entra {light} / 저장된 동기화 값 {account.deposit_usd} (확정 시각 {account.deposit_usd_synced_at})")
    print("  (경량 조회와 동기화는 같은 응답의 같은 칸을 읽는다 — 다르면 동기화 뒤 달러가 움직인 것)")
    print(f"  USD 행 금액 칸: {snapshot}")

    print("\n[181] 국내 종목코드 접두 'A'와 신형 영숫자 코드")
    _first, rows = await _fetch_list_pages(
        "/api/dostk/acnt",
        is_mock=account.is_mock_mode,
        headers=auth_headers(token, API_ID_DOMESTIC_BALANCE),
        body={"qry_tp": "1", "dmst_stex_tp": "KRX"},
        list_key="acnt_evlt_remn_indv_tot",
    )
    raw_codes = [str(r.get("stk_cd") or "") for r in rows]
    print(f"  원본 코드 {len(raw_codes)}개: {raw_codes}")
    odd = odd_ticker_codes(raw_codes, _strip_ticker_prefix)
    _print_verdict(
        f"앱이 잘못 저장할 코드 {odd} — `_strip_ticker_prefix`를 고친다"
        if odd
        else "모든 코드가 6자리로 저장됨(영숫자 코드 보유가 없으면 이 항목은 그 종목을 살 때 다시 본다)"
    )
    print(
        "\n[181] rate limit(return_code=5)이 HTTP 200으로 오는지: 일부러 한도를 넘기지 않는다"
        " — 로그 `kiwoom` return_code=5로 확인"
    )
    return snapshot


def _looks_numeric(value: Any) -> bool:
    text = str(value or "").strip().replace(",", "").lstrip("+-")
    return bool(text) and text.replace(".", "", 1).isdigit()


async def _meritz(account, db, cache, *, run_checks: bool) -> dict[str, float | None]:
    from unittest.mock import patch

    from app.meritz import balance as meritz_balance
    from app.meritz.auth import get_access_token
    from app.meritz.client import meritz_request
    from app.meritz.constants import (
        MERITZ_DEPOSIT_PATH,
        MERITZ_HOLDINGS_PATH,
        MERITZ_OVERSEAS_CURRENCIES_PATH,
        MERITZ_OVERSEAS_HISTORY_PATH,
        MERITZ_OVERSEAS_HOLDINGS_PATH,
    )
    from app.services.accounts.credential_service import decrypt
    from app.utils.kst import today_kst

    token = await get_access_token(
        decrypt(account.meritz_app_key),
        decrypt(account.meritz_app_secret),
        cache=cache,
        db=db,
        user_id=str(account.user_id),
        account_id=str(account.id),
    )
    currencies = await meritz_balance.fetch_all_pages(token, MERITZ_OVERSEAS_CURRENCIES_PATH)
    usd = next((r for r in currencies if str(r.get("crcd") or "").strip().upper() == "USD"), {})
    try:
        orderable: float | None = await meritz_balance.get_overseas_orderable_usd(token)
    except Exception as exc:  # 해외 권한 없는 계좌 등 — 스냅샷의 다른 값은 남긴다
        print("  주문가능 달러 조회 실패:", type(exc).__name__)
        orderable = None
    snapshot: dict[str, float | None] = {
        "meritz_orderable_usd": orderable,
        "meritz_estm_frcr_amt": meritz_balance.parse_num(usd.get("estm_frcr_amt")) if usd else None,
        "meritz_frcr_amt": meritz_balance.parse_num(usd.get("frcr_amt")) if usd else None,
    }
    if not run_checks:
        return snapshot
    print(f"\n달러 값: {snapshot} / 저장된 동기화 값 {account.deposit_usd}")

    print("\n[167] 보유 30종목 넘는 연속조회")
    pages: dict[str, int] = {}
    original = meritz_balance.meritz_request

    async def counting(method, path, **kwargs):
        pages[path] = pages.get(path, 0) + 1
        return await original(method, path, **kwargs)

    with patch.object(meritz_balance, "meritz_request", counting):
        domestic = await meritz_balance.fetch_all_pages(token, MERITZ_HOLDINGS_PATH, {"nthn_rmnd_incu_yn": "N"})
        overseas = await meritz_balance.fetch_all_pages(token, MERITZ_OVERSEAS_HOLDINGS_PATH)
    print(
        f"  통합 보유 {len(domestic)}행 {pages.get(MERITZ_HOLDINGS_PATH)}쪽"
        f" / 해외 보유 {len(overseas)}행 {pages.get(MERITZ_OVERSEAS_HOLDINGS_PATH)}쪽"
    )
    biggest = max(len(domestic), len(overseas))
    _print_verdict(
        "30행을 넘어 2쪽 이상 이어짐 — 연속조회 정상"
        if biggest > 30 and max(pages.values()) >= 2
        else (
            "30행을 넘는데 1쪽뿐 — 연속조회가 안 이어진다, `fetch_all_pages` 수정"
            if biggest > 30
            else "30행 이하라 판정 불가 — 보유가 늘면 다시 본다"
        )
    )

    print("\n[181] 빈 문자열로 오는 칸")
    deposit = (await meritz_request("GET", MERITZ_DEPOSIT_PATH, access_token=token)).get("data") or {}
    print(f"  예수금 d2_aft_tfam={deposit.get('d2_aft_tfam')!r} tfam={deposit.get('tfam')!r}")
    end = today_kst()
    try:
        history = await meritz_balance.fetch_all_pages(
            token,
            MERITZ_OVERSEAS_HISTORY_PATH,
            {
                "oder_sta_date": f"{end - timedelta(days=30):%Y%m%d}",
                "oder_fin_date": f"{end:%Y%m%d}",
                "cntg_cls_code": "0",
            },
        )
    except Exception as exc:
        print("  해외 주문내역 조회 실패:", type(exc).__name__)
        history = []
    counts = empty_string_counts(history, ("oder_dqty", "cntg_dqty"))
    deposit_empty = str(deposit.get("d2_aft_tfam", "x")).strip() == ""
    print(f"  최근 30일 해외 주문내역 {len(history)}행, 빈 문자열: {counts}")
    _print_verdict(
        "빈 문자열이 있음 — 0으로 읽지 않게 고친다"
        if deposit_empty or any(counts.values())
        else ("빈 문자열 없음" if history else "주문내역이 없어 주문 칸은 판정 불가 — 해외 주문 뒤 다시 본다")
    )
    print(
        "\n[181] 토큰을 만료 5분 안에 다시 받으면 새 토큰인지: 토큰을 일부러 다시 받지 않는다 — 만료 직전에 따로 확인"
    )
    return snapshot


async def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows 콘솔(cp949)은 —·→를 못 찍는다
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("account_id")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--save", type=Path, help="매매 전 달러 값을 이 파일에 저장")
    group.add_argument("--compare", type=Path, help="저장한 파일과 지금 값을 비교")
    trade = parser.add_mutually_exclusive_group()
    trade.add_argument("--sold-usd", type=float, help="매도 체결 달러 금액(--compare와 함께)")
    trade.add_argument("--bought-usd", type=float, help="매수 주문 달러 금액(--compare와 함께)")
    args = parser.parse_args()
    if (args.sold_usd is not None or args.bought_usd is not None) and args.compare is None:
        parser.error("--sold-usd·--bought-usd는 --compare와 함께 씁니다")

    from app.core.cache_store import get_cache_store
    from app.core.database import AsyncSessionLocal
    from app.models.asset import AssetAccount

    runners = {"KIS_API": _kis, "KIWOOM_API": _kiwoom, "MERITZ_API": _meritz}
    cache = await get_cache_store()
    async with AsyncSessionLocal() as db:
        account = await db.get(AssetAccount, uuid.UUID(args.account_id))
        if account is None:
            raise SystemExit("계좌를 찾을 수 없습니다")
        runner = runners.get(account.data_source)
        if runner is None:
            raise SystemExit(f"이 스크립트가 다루지 않는 연동입니다: {account.data_source}")
        print(f"계좌: {account.name} ({account.data_source}{', 모의' if account.is_mock_mode else ''})")
        snapshot = await runner(account, db, cache, run_checks=args.save is None and args.compare is None)

    if args.save:
        args.save.write_text(
            json.dumps({"account_id": args.account_id, "values": snapshot}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n저장함: {args.save} — 매매 직후 --compare로 비교하세요")
    elif args.compare:
        saved = json.loads(args.compare.read_text(encoding="utf-8"))
        if saved.get("account_id") != args.account_id:
            raise SystemExit("저장한 파일의 계좌와 다릅니다")
        print("\n매매 전후 달러 값")
        for line in compare_snapshots(saved["values"], snapshot, sold_usd=args.sold_usd, bought_usd=args.bought_usd):
            print(line)
        print(_TRADE_GUIDE.get(account.data_source, ""))


_TRADE_GUIDE = {
    "KIWOOM_API": "\n해석(141 A1): 매도 뒤 fc_entra가 '바로 반영됨'이면 앱의 매도 대금 가산이 이중이라 뺀다"
    "(142 A1 포함). "
    "'반영 안 됨'이면 가산을 유지하고, 같은 날 그 돈으로 해외 매수가 되는지 따로 본다. "
    "매수 뒤 '바로 반영됨'(줄어듦)이면 P3-A가 필요 없고 UsdLedger 이중 차감을 없앤다(129·132).",
    "MERITZ_API": "\n해석(166): 매도 뒤 meritz_orderable_usd가 '바로 반영됨'이면"
    " `meritz_ops`의 pending_sell_usd 가산을 뺀다. "
    "매수 뒤 '바로 반영됨'이면 같은 실행 안의 달러 차감이 이중이다(129).",
    "KIS_API": "\n해석(129): 매수 뒤 kis_frcr_dncl_amt_2가 '바로 반영됨'(줄어듦)이면 P3-A가 필요 없다."
    " '반영 안 됨'이면 P3-A를 구현한다.",
}


if __name__ == "__main__":
    asyncio.run(main())
