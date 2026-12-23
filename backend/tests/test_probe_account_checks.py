"""scripts/probe_account_checks.py 판정 함수(plans/244) — 실계좌 확인 결과를 잘못 읽으면 코드를 거꾸로 고친다."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.kiwoom.balance import _strip_ticker_prefix

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "probe_account_checks.py"
_spec = importlib.util.spec_from_file_location("probe_account_checks", _SCRIPT)
assert _spec
assert _spec.loader
probe = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = probe
_spec.loader.exec_module(probe)


@pytest.mark.parametrize(
    ("delta", "expected", "verdict"),
    [
        (512.30, 512.30, probe.REFLECTED),  # 매도 대금이 그대로 늘었다
        (511.80, 512.30, probe.REFLECTED),  # 수수료 몇십 센트 차이
        (0.0, 512.30, probe.NOT_REFLECTED),
        (0.4, 512.30, probe.NOT_REFLECTED),
        (250.0, 512.30, probe.UNCLEAR),  # 부분 체결 등
        (-512.30, 512.30, probe.UNCLEAR),  # 반대 방향
        (-498.10, -498.10, probe.REFLECTED),  # 매수 직후 줄었다
        (0.0, -498.10, probe.NOT_REFLECTED),
        (-10000.0, -1000.0, probe.UNCLEAR),
    ],
)
def test_judge_delta(delta, expected, verdict):
    assert probe.judge_delta(delta, expected) == verdict


def test_judge_delta_relative_tolerance_on_large_amounts():
    # 1만 달러 매도에 환전·수수료로 100달러 차이 — 2% 안이면 반영으로 본다
    assert probe.judge_delta(9_900.0, 10_000.0) == probe.REFLECTED
    assert probe.judge_delta(9_700.0, 10_000.0) == probe.UNCLEAR


def test_deposit_match_verdict_missing_field_is_not_mismatch():
    # 응답에 달러 칸이 없으면 경량 조회가 None — "다름"으로 오판하지 않는다
    assert probe.deposit_match_verdict(None, 0.0).startswith("응답에 달러 칸이 없어")
    assert probe.deposit_match_verdict(1.0, None).startswith("저장된 동기화 값이 없어")
    assert probe.deposit_match_verdict(332.86, 332.86) == "같음"
    assert probe.deposit_match_verdict(332.86, 300.0).startswith("다름")


def test_present_currency_rows():
    assert probe.present_currency_rows({"output2": []}) == "행: 없음"
    assert probe.present_currency_rows({"output2": None}) == "행: 없음"
    rows = {"output2": [{"crcy_cd": "USD", "frcr_dncl_amt_2": "1.5"}, {"crcy_cd": "HKD"}]}
    assert probe.present_currency_rows(rows) == "행: USD=1.5, HKD=칸 없음"
    assert probe.present_currency_rows({"output2": {"crcy_cd": "USD", "frcr_dncl_amt_2": "0"}}) == "행: USD=0"


def test_nasd_overlap():
    per = {"NYSE": ["KO", "SPY"], "AMEX": ["GLD"], "NASDAQ": ["QQQ", "KO", "GLD"]}
    assert probe.nasd_overlap(per) == ["GLD", "KO"]
    assert probe.nasd_overlap({"NYSE": ["KO"], "AMEX": [], "NASDAQ": ["QQQ"]}) == []


def test_odd_ticker_codes_flags_alphanumeric_with_prefix():
    raw = ["A005930", "005930", "0046A0", "A0046A0", "", "A12345"]
    odd = probe.odd_ticker_codes(raw, _strip_ticker_prefix)
    # 신형 영숫자 코드는 접두 A가 붙으면 그대로 7자로 남는다 — 이걸 찾는 것이 이 항목의 목적
    assert ("A0046A0", "A0046A0") in odd
    assert ("", "") in odd
    assert ("A12345", "A12345") in odd
    assert all(r not in {"A005930", "005930", "0046A0"} for r, _ in odd)


def test_empty_string_counts():
    rows = [{"oder_dqty": "", "cntg_dqty": "3"}, {"oder_dqty": " ", "cntg_dqty": ""}, {"cntg_dqty": "0"}]
    assert probe.empty_string_counts(rows, ("oder_dqty", "cntg_dqty")) == {"oder_dqty": 2, "cntg_dqty": 1}


def test_compare_snapshots_marks_verdict_per_value():
    before = {"meritz_orderable_usd": 100.0, "meritz_frcr_amt": 100.0, "meritz_estm_frcr_amt": None}
    after = {"meritz_orderable_usd": 612.3, "meritz_frcr_amt": 100.0, "meritz_estm_frcr_amt": 612.3}
    lines = probe.compare_snapshots(before, after, sold_usd=512.3, bought_usd=None)
    assert lines == [
        "- meritz_estm_frcr_amt: 비교 불가(전 None, 후 612.3)",
        "- meritz_frcr_amt: 100.0 → 100.0 (변화 +0.0) → 아직 반영 안 됨",
        "- meritz_orderable_usd: 100.0 → 612.3 (변화 +512.3) → 매매 금액만큼 바로 반영됨",
    ]


def test_compare_snapshots_buy_and_no_amount():
    before, after = {"kis_frcr_dncl_amt_2": 1000.0}, {"kis_frcr_dncl_amt_2": 501.9}
    assert probe.compare_snapshots(before, after, sold_usd=None, bought_usd=498.1)[0].endswith("바로 반영됨")
    assert probe.compare_snapshots(before, after, sold_usd=None, bought_usd=None) == [
        "- kis_frcr_dncl_amt_2: 1000.0 → 501.9 (변화 -498.1)"
    ]


# ── 실행 경로 — 실계좌에서 중간에 죽으면 확인을 다시 해야 한다 ─────────────────────


def _account(source: str, **kw):
    base = {
        "id": "00000000-0000-0000-0000-000000000001",
        "user_id": "u1",
        "name": "테스트",
        "data_source": source,
        "is_mock_mode": False,
        "deposit_usd": 100.0,
        "deposit_usd_synced_at": None,
        "kis_account_no": "12345678-01",
        "kis_app_key": "k",
        "kis_app_secret": "s",
        "kiwoom_app_key": "k",
        "kiwoom_app_secret": "s",
        "meritz_app_key": "k",
        "meritz_app_secret": "s",
    }
    return SimpleNamespace(**(base | kw))


async def test_kis_runner_reads_overlap_and_profit_pages(capsys):
    balance = {
        "NYSE": {"output1": [{"ovrs_pdno": "KO"}], "output2": {"frcr_dncl_amt_2": "100"}},
        "AMEX": {"output1": [], "output2": {"frcr_dncl_amt_2": "100"}},
        "NASD": {"output1": [{"ovrs_pdno": "KO"}, {"ovrs_pdno": "QQQ"}], "output2": {"frcr_dncl_amt_2": "100"}},
    }

    async def fake_kis(method, path, *, params, response_headers=None, **kw):
        if "inquire-present-balance" in path:
            return {"output2": [{"crcy_cd": "USD", "frcr_dncl_amt_2": "100"}]}
        if "inquire-balance" in path:
            return balance[params["OVRS_EXCG_CD"]]
        response_headers["tr_cont"] = "F" if not params["CTX_AREA_NK200"] else "D"
        last = bool(params["CTX_AREA_NK200"])
        return {"output1": [{"ovrs_pdno": "KO"}], "output2": {}, "ctx_area_nk200": "" if last else "K1"}

    with (
        patch("app.kis.auth.get_access_token", AsyncMock(return_value="t")),
        patch("app.kis.balance.get_overseas_deposit_usd", AsyncMock(return_value=100.0)),
        patch("app.kis.client.kis_request", side_effect=fake_kis),
        patch("app.services.accounts.credential_service.decrypt", side_effect=lambda v: v),
    ):
        snap = await probe._kis(_account("KIS_API"), None, None, run_checks=True)
    out = capsys.readouterr().out
    assert snap == {"kis_frcr_dncl_amt_2": 100.0}
    assert "['KO']" in out  # NASD가 NYSE 종목을 다시 줬다
    assert "행: USD=100" in out
    assert "2쪽" in out
    assert "마지막 쪽에 본문 연속키 없음" in out


async def test_kiwoom_runner_flags_prefixed_alphanumeric_code(capsys):
    deposit = {"result_list": [{"crnc_code": "USD", "fc_entra": "+00012.50", "fc_ord_alow_amt": "12.5"}]}
    rows = [{"stk_cd": "A005930"}, {"stk_cd": "A0046A0"}]
    with (
        patch("app.kiwoom.auth.get_access_token", AsyncMock(return_value="t")),
        patch("app.kiwoom.client.kiwoom_request", AsyncMock(return_value=deposit)),
        patch("app.kiwoom.balance._fetch_list_pages", AsyncMock(return_value=({}, rows))),
        patch("app.services.accounts.credential_service.decrypt", side_effect=lambda v: v),
    ):
        snap = await probe._kiwoom(_account("KIWOOM_API"), None, None, run_checks=True)
    assert snap == {"kiwoom_fc_entra": 12.5, "kiwoom_fc_ord_alow_amt": 12.5}
    assert "('A0046A0', 'A0046A0')" in capsys.readouterr().out


async def test_meritz_runner_counts_pages_and_empty_strings(capsys):
    async def fake_meritz(method, path, *, access_token, params=None, **kw):
        if path.endswith("/currencies"):
            return {"data": [{"crcd": "USD", "estm_frcr_amt": "612.3", "frcr_amt": "100"}]}
        if path.endswith("/estimate"):
            return {"data": [{"crcd": "USD", "oder_crnc_oder_able_camt": "612.3"}]}
        if path.endswith("/history"):
            return {"data": [{"oder_dqty": "", "cntg_dqty": "0"}]}
        if path.endswith("/me/holdings"):
            first = not (params or {}).get("tr_cont_key")
            data = [{"iscd": f"A{i:06d}"} for i in range(30 if first else 5)]
            return {"data": data, "tr_cont": "1" if first else "0", "tr_cont_key": "K" if first else ""}
        return {"data": []}

    with (
        patch("app.meritz.auth.get_access_token", AsyncMock(return_value="t")),
        patch("app.meritz.balance.meritz_request", side_effect=fake_meritz),
        patch("app.meritz.client.meritz_request", AsyncMock(return_value={"data": {"d2_aft_tfam": "1000"}})),
        patch("app.services.accounts.credential_service.decrypt", side_effect=lambda v: v),
    ):
        snap = await probe._meritz(_account("MERITZ_API"), None, None, run_checks=True)
    out = capsys.readouterr().out
    assert snap == {"meritz_orderable_usd": 612.3, "meritz_estm_frcr_amt": 612.3, "meritz_frcr_amt": 100.0}
    assert "통합 보유 35행 2쪽" in out
    assert "2쪽 이상 이어짐" in out
    assert "{'oder_dqty': 1, 'cntg_dqty': 0}" in out
