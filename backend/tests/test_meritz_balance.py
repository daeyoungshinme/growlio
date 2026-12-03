"""meritz/balance.py — 응답 파싱 (plans/166). 픽스처는 실계좌 탐침 응답(배치 0) 형태를 따른다."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.exceptions import BalancePaginationError, BalanceResponseError
from app.meritz import balance
from app.meritz.constants import (
    MERITZ_DEPOSIT_PATH,
    MERITZ_HOLDINGS_PATH,
    MERITZ_MAX_PAGES,
    MERITZ_OVERSEAS_CURRENCIES_PATH,
    MERITZ_OVERSEAS_HOLDINGS_PATH,
)

_DEPOSIT = {"data": {"tfam": 0, "d2_aft_tfam": 18346109, "oder_able_cash_amt": 18346109}, "rsp_cd": "5766"}

# 통합 보유종목 — 해외 행(J)이 섞여 온다
_DOMESTIC_ROW = {
    "iscd": "A005930",
    "isnm": "삼성전자",
    "pros_trgt_cls_code": "1",
    "rmnd_qty": 10,
    "byng_unpr": "70000",
    "psnt_prc": "75000.000000",
    "vltn_amt": 750000,
    "byng_amt": 700000,
}
_OVERSEAS_ROW_IN_HOLDINGS = {
    "iscd": "QQQ.OQ",
    "isnm": "INVESCO QQQ TRUST",
    "pros_trgt_cls_code": "J",
    "rmnd_qty": 49,
    "byng_unpr": "704.35",
    "psnt_prc": "665.360000",
    "vltn_amt": 43188717,
    "byng_amt": 46497267,
}
_OVERSEAS_HOLDING = {
    "crcd": "USD",
    "iscd": "QQQ.OQ",
    "isnm": "INVESCO QQQ TRUST",
    "rmnd_dqty": "49.0000000000",
    "avrg_unpr": "704.346500",
    "psnt_prc": "665.360000",
    "frcr_vltn_amt": "32602.640",
    "ovrs_stck_symb_iscd": "QQQ",
    "ovrs_exch_vndr_idno": "0537",
}
_CURRENCIES = {
    "data": [{"crcd": "USD", "frcr_amt": "1339.100", "estm_frcr_amt": "20975.110", "vltn_exrt": "1324.7000"}],
    "rsp_cd": "5766",
}


def _router(responses: dict[str, list[dict]]):
    """경로별 응답 큐 — 호출 순서대로 꺼낸다. 호출 인자도 기록한다."""
    calls: list[tuple[str, dict | None]] = []

    async def _fake(method, path, *, access_token, params=None, **kwargs):
        calls.append((path, params))
        return responses[path].pop(0)

    return _fake, calls


class TestDomesticBalance:
    @pytest.mark.asyncio
    async def test_skips_overseas_rows_strips_a_prefix_and_uses_d2_deposit(self):
        fake, _ = _router(
            {
                MERITZ_HOLDINGS_PATH: [{"data": [_DOMESTIC_ROW, _OVERSEAS_ROW_IN_HOLDINGS], "tr_cont": "0"}],
                MERITZ_DEPOSIT_PATH: [_DEPOSIT],
            }
        )
        with patch("app.meritz.balance.meritz_request", new=fake):
            result = await balance.get_domestic_balance("tok")

        assert [p["ticker"] for p in result["positions"]] == ["005930"]
        pos = result["positions"][0]
        assert (pos["market"], pos["qty"], pos["avg_price"], pos["current_price"]) == ("KOSPI", 10, 70000, 75000)
        assert result["total_value_krw"] == 750000
        assert result["invested_krw"] == 700000
        # tfam(D+0)=0이 아니라 정산 후 예수금
        assert result["deposit_krw"] == 18346109
        assert result["orderable_krw"] == 18346109

    @pytest.mark.asyncio
    async def test_falls_back_to_d0_when_d2_missing(self):
        fake, _ = _router(
            {
                MERITZ_HOLDINGS_PATH: [{"data": [], "tr_cont": "0"}],
                MERITZ_DEPOSIT_PATH: [{"data": {"tfam": 5000}, "rsp_cd": "5766"}],
            }
        )
        with patch("app.meritz.balance.meritz_request", new=fake):
            result = await balance.get_domestic_balance("tok")

        assert result["deposit_krw"] == 5000

    @pytest.mark.asyncio
    async def test_unparseable_number_raises(self):
        bad = {**_DOMESTIC_ROW, "rmnd_qty": "abc"}
        fake, _ = _router({MERITZ_HOLDINGS_PATH: [{"data": [bad], "tr_cont": "0"}], MERITZ_DEPOSIT_PATH: [_DEPOSIT]})
        with patch("app.meritz.balance.meritz_request", new=fake), pytest.raises(BalanceResponseError):
            await balance.get_domestic_balance("tok")


class TestPagination:
    @pytest.mark.asyncio
    async def test_follows_tr_cont_key_untrimmed(self):
        fake, calls = _router(
            {
                MERITZ_HOLDINGS_PATH: [
                    {"data": [_DOMESTIC_ROW], "tr_cont": "1", "tr_cont_key": "KEY 1  "},
                    {"data": [{**_DOMESTIC_ROW, "iscd": "A000660"}], "tr_cont": "0"},
                ]
            }
        )
        with patch("app.meritz.balance.meritz_request", new=fake):
            rows = await balance.fetch_all_pages("tok", MERITZ_HOLDINGS_PATH, {"nthn_rmnd_incu_yn": "N"})

        assert len(rows) == 2
        assert calls[1][1] == {"nthn_rmnd_incu_yn": "N", "tr_cont": "1", "tr_cont_key": "KEY 1  "}

    @pytest.mark.asyncio
    async def test_repeated_key_raises_instead_of_partial(self):
        page = {"data": [_DOMESTIC_ROW], "tr_cont": "1", "tr_cont_key": "K"}
        fake, _ = _router({MERITZ_HOLDINGS_PATH: [dict(page), dict(page)]})
        with patch("app.meritz.balance.meritz_request", new=fake), pytest.raises(BalancePaginationError):
            await balance.fetch_all_pages("tok", MERITZ_HOLDINGS_PATH)

    @pytest.mark.asyncio
    async def test_page_cap_raises(self):
        pages = [{"data": [], "tr_cont": "1", "tr_cont_key": f"K{i}"} for i in range(MERITZ_MAX_PAGES)]
        fake, _ = _router({MERITZ_HOLDINGS_PATH: pages})
        with patch("app.meritz.balance.meritz_request", new=fake), pytest.raises(BalancePaginationError):
            await balance.fetch_all_pages("tok", MERITZ_HOLDINGS_PATH)

    @pytest.mark.asyncio
    async def test_rsp_cd_5762_alone_continues(self):
        """공식 클라이언트는 계좌 조회의 다음 페이지를 rsp_cd 5762로 본다 — tr_cont가 빠져도 이어 받는다."""
        fake, _ = _router(
            {
                MERITZ_HOLDINGS_PATH: [
                    {"data": [_DOMESTIC_ROW], "rsp_cd": "5762", "tr_cont_key": "K"},
                    {"data": [_DOMESTIC_ROW], "rsp_cd": "5766", "tr_cont": "0"},
                ]
            }
        )
        with patch("app.meritz.balance.meritz_request", new=fake):
            assert len(await balance.fetch_all_pages("tok", MERITZ_HOLDINGS_PATH)) == 2

    @pytest.mark.asyncio
    @pytest.mark.parametrize("more", [{"tr_cont": "1"}, {"rsp_cd": "5762"}])
    async def test_missing_key_with_more_pages_raises(self, more):
        fake, _ = _router({MERITZ_HOLDINGS_PATH: [{"data": [], **more}]})
        with patch("app.meritz.balance.meritz_request", new=fake), pytest.raises(BalancePaginationError):
            await balance.fetch_all_pages("tok", MERITZ_HOLDINGS_PATH)


class TestOverseasBalance:
    @pytest.mark.asyncio
    async def test_parses_market_fractional_qty_and_estimated_usd(self):
        fractional = {
            **_OVERSEAS_HOLDING,
            "ovrs_stck_symb_iscd": "SPY",
            "ovrs_exch_vndr_idno": "0066",
            "rmnd_dqty": "0.5000000000",
            "frcr_vltn_amt": "300.000",
        }
        fake, _ = _router(
            {
                MERITZ_OVERSEAS_HOLDINGS_PATH: [{"data": [_OVERSEAS_HOLDING, fractional], "tr_cont": "0"}],
                MERITZ_OVERSEAS_CURRENCIES_PATH: [_CURRENCIES],
            }
        )
        with patch("app.meritz.balance.meritz_request", new=fake):
            result = await balance.get_overseas_balance("tok")

        qqq, spy = result["positions"]
        assert (qqq["ticker"], qqq["market"], qqq["qty"], qqq["currency"]) == ("QQQ", "NASDAQ", 49.0, "USD")
        assert qqq["avg_price"] == pytest.approx(704.3465)
        # AMEX(0066)는 Arca ETF가 섞여 있어 Yahoo 보강에 맡긴다("US" 센티널)
        assert (spy["market"], spy["exchange_vendor"], spy["qty"]) == ("US", "0066", 0.5)
        assert result["total_value_usd"] == pytest.approx(32902.64)
        # frcr_amt가 아니라 정산 반영 추정 외화 — 자산평가 합계와 맞는 값(실측)
        assert result["deposit_usd"] == pytest.approx(20975.11)

    @pytest.mark.asyncio
    async def test_non_us_holding_is_skipped(self):
        hk = {**_OVERSEAS_HOLDING, "crcd": "HKD", "ovrs_exch_vndr_idno": "0104", "ovrs_stck_symb_iscd": "0700"}
        fake, _ = _router(
            {
                MERITZ_OVERSEAS_HOLDINGS_PATH: [{"data": [hk], "tr_cont": "0"}],
                MERITZ_OVERSEAS_CURRENCIES_PATH: [{"data": [], "rsp_cd": "5766"}],
            }
        )
        with patch("app.meritz.balance.meritz_request", new=fake):
            result = await balance.get_overseas_balance("tok")

        assert result["positions"] == []
        assert result["deposit_usd"] == 0.0

    @pytest.mark.asyncio
    async def test_usd_deposit_falls_back_to_frcr_amt(self):
        fake, _ = _router(
            {
                MERITZ_OVERSEAS_HOLDINGS_PATH: [{"data": [], "tr_cont": "0"}],
                MERITZ_OVERSEAS_CURRENCIES_PATH: [{"data": [{"crcd": "USD", "frcr_amt": "12.5"}], "rsp_cd": "5766"}],
            }
        )
        with patch("app.meritz.balance.meritz_request", new=AsyncMock(side_effect=fake)):
            result = await balance.get_overseas_balance("tok")

        assert result["deposit_usd"] == 12.5
