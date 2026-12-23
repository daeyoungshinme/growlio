"""app/kis/balance.py 단위 테스트 — 국내 예수금 필드 선택(D+2)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.kis.balance import get_domestic_balance


def _balance_response(*, prvs_rcdl_excc_amt="120000", dnca_tot_amt="100000"):
    summary = {"evlu_amt_smtl_amt": "950000", "pchs_amt_smtl_amt": "900000", "evlu_pfls_smtl_amt": "50000"}
    if prvs_rcdl_excc_amt is not None:
        summary["prvs_rcdl_excc_amt"] = prvs_rcdl_excc_amt
    if dnca_tot_amt is not None:
        summary["dnca_tot_amt"] = dnca_tot_amt
    return {"output1": [], "output2": [summary]}


class TestKisDomesticDeposit:
    @pytest.mark.asyncio
    async def test_uses_prvs_rcdl_excc_amt_d2_deposit(self):
        async def _fake(*args, **kwargs):
            return _balance_response()

        with patch("app.kis.balance.kis_request", side_effect=_fake):
            result = await get_domestic_balance("k", "s", "t", "12345678", is_mock=False)

        assert result["deposit_krw"] == 120000.0  # D+2, not dnca_tot_amt(100000)

    @pytest.mark.asyncio
    async def test_falls_back_to_dnca_tot_amt_when_d2_missing(self):
        async def _fake(*args, **kwargs):
            return _balance_response(prvs_rcdl_excc_amt=None)

        with (
            patch("app.kis.balance.kis_request", side_effect=_fake),
            patch("app.kis.balance.logger") as mock_logger,
        ):
            result = await get_domestic_balance("k", "s", "t", "12345678", is_mock=False)

        assert result["deposit_krw"] == 100000.0
        mock_logger.warning.assert_called_once()


def _overseas_response(ticker: str) -> dict:
    return {
        "output1": [
            {
                "ovrs_pdno": ticker,
                "ovrs_item_name": ticker,
                "ovrs_cblc_qty": "3",
                "pchs_avg_pric": "100",
                "now_pric2": "110",
                "ovrs_stck_evlu_amt": "330",
                "frcr_evlu_pfls_amt": "30",
                "evlu_pfls_rt": "10",
            }
        ],
        # 해외잔고(TTTS3012R) output2는 매입·손익 합계뿐 — 외화예수금 칸이 없다(plans/250)
        "output2": {"frcr_pchs_amt1": "300"},
    }


def _present_response(usd: str | None = "50", *, extra_rows: list[dict] | None = None) -> dict:
    """체결기준현재잔고(CTRP6504R) 응답 — output2는 통화별 행."""
    rows = list(extra_rows or [])
    if usd is not None:
        rows.append({"crcy_cd": "USD", "frcr_dncl_amt_2": usd, "frcr_drwg_psbl_amt_1": usd})
    return {"output1": [], "output2": rows, "output3": {}}


def _is_present_balance(kwargs) -> bool:
    return "WCRC_FRCR_DVSN_CD" in kwargs["params"]


class TestKisOverseasBalance:
    @pytest.mark.asyncio
    async def test_all_exchanges_ok_returns_merged_positions(self):
        from app.kis.balance import get_overseas_balance

        async def _fake(*args, **kwargs):
            if _is_present_balance(kwargs):
                return _present_response("50")
            return _overseas_response(kwargs["params"]["OVRS_EXCG_CD"])

        with patch("app.kis.balance.kis_request", side_effect=_fake):
            result = await get_overseas_balance("k", "s", "t", "12345678", is_mock=False)

        assert len(result["positions"]) == 3
        assert result["deposit_usd"] == 50.0

    @pytest.mark.asyncio
    async def test_deposit_failure_keeps_positions_and_leaves_deposit_unknown(self):
        """예수금 조회만 실패하면 보유종목은 그대로 두고 달러는 미확인(None) — 기존 저장값을 지우지 않는다."""
        from app.kis.balance import get_overseas_balance

        async def _fake(*args, **kwargs):
            if _is_present_balance(kwargs):
                raise RuntimeError("boom")
            return _overseas_response(kwargs["params"]["OVRS_EXCG_CD"])

        with patch("app.kis.balance.kis_request", side_effect=_fake):
            result = await get_overseas_balance("k", "s", "t", "12345678", is_mock=False)

        assert len(result["positions"]) == 3
        assert result["deposit_usd"] is None

    @pytest.mark.asyncio
    async def test_partial_exchange_failure_raises_instead_of_partial_result(self):
        """한 거래소라도 실패하면 부분 결과를 확정값처럼 반환하지 않고 raise —
        fetch_overseas_cached가 ok=False(미확인)로 처리해 해외 포지션·예수금을 보존하게 한다."""
        from app.kis.balance import get_overseas_balance

        async def _fake(*args, **kwargs):
            if kwargs["params"]["OVRS_EXCG_CD"] == "AMEX":
                raise RuntimeError("boom")
            return _overseas_response(kwargs["params"]["OVRS_EXCG_CD"])

        with (
            patch("app.kis.balance.kis_request", side_effect=_fake),
            pytest.raises(RuntimeError, match="AMEX"),
        ):
            await get_overseas_balance("k", "s", "t", "12345678", is_mock=False)

    @pytest.mark.asyncio
    async def test_token_expired_propagates(self):
        from app.kis.balance import get_overseas_balance
        from app.kis.client import KisTokenExpiredError

        async def _fake(*args, **kwargs):
            raise KisTokenExpiredError("expired")

        with (
            patch("app.kis.balance.kis_request", side_effect=_fake),
            pytest.raises(KisTokenExpiredError),
        ):
            await get_overseas_balance("k", "s", "t", "12345678", is_mock=False)


class TestKisOverseasDepositUsd:
    """달러 예수금 — 체결기준현재잔고 한 번(plans/250)."""

    @pytest.mark.asyncio
    async def test_reads_usd_row_with_one_call(self):
        from app.kis.balance import get_overseas_deposit_usd

        calls: list[tuple[str, dict]] = []

        async def _fake(method, path, **kwargs):
            calls.append((kwargs["headers"]["tr_id"], kwargs["params"]))
            return _present_response("1234.56", extra_rows=[{"crcy_cd": "HKD", "frcr_dncl_amt_2": "99"}])

        with patch("app.kis.balance.kis_request", side_effect=_fake):
            assert await get_overseas_deposit_usd("k", "s", "t", "12345678", is_mock=False) == 1234.56
        assert len(calls) == 1
        tr_id, params = calls[0]
        assert tr_id == "CTRP6504R"
        assert params["WCRC_FRCR_DVSN_CD"] == "02"  # 외화 기준 — 원화 기준이면 원화 금액이 온다
        assert params["NATN_CD"] == "840"

    @pytest.mark.asyncio
    async def test_mock_account_uses_mock_tr(self):
        from app.kis.balance import get_overseas_deposit_usd

        tr_ids: list[str] = []

        async def _fake(method, path, **kwargs):
            tr_ids.append(kwargs["headers"]["tr_id"])
            return _present_response("0")

        with patch("app.kis.balance.kis_request", side_effect=_fake):
            assert await get_overseas_deposit_usd("k", "s", "t", "12345678", is_mock=True) == 0.0
        assert tr_ids == ["VTRP6504R"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("output2", "expected"),
        [
            ([{"crcy_cd": "USD", "frcr_dncl_amt_2": "0"}], 0.0),
            ({"crcy_cd": "USD", "frcr_dncl_amt_2": "7.5"}, 7.5),  # 단일 객체로 와도 읽는다
            ([{"crcy_cd": " usd ", "frcr_dncl_amt_2": "3"}], 3.0),
            ([], 0.0),  # 외화 없는 계좌는 빈 목록으로 온다(2026-12-23 실계좌 확인) — 0으로 확정
            ([{"crcy_cd": "HKD", "frcr_dncl_amt_2": "5"}], 0.0),
            ([{"crcy_cd": "USD", "frcr_dncl_amt_2": ""}], None),
            ([{"crcy_cd": "USD"}], None),
            (None, None),  # output2 칸 자체가 비정상 — 미확인
        ],
    )
    async def test_parse_cases(self, output2, expected):
        from app.kis.balance import get_overseas_deposit_usd

        with patch("app.kis.balance.kis_request", return_value={"output2": output2}):
            assert await get_overseas_deposit_usd("k", "s", "t", "12345678", is_mock=False) == expected

    @pytest.mark.asyncio
    async def test_missing_output2_key_is_unknown(self):
        from app.kis.balance import get_overseas_deposit_usd

        with patch("app.kis.balance.kis_request", return_value={"output3": {"frcr_use_psbl_amt": "0.00"}}):
            assert await get_overseas_deposit_usd("k", "s", "t", "12345678", is_mock=False) is None

    @pytest.mark.asyncio
    async def test_error_propagates(self):
        from app.kis.balance import get_overseas_deposit_usd

        with (
            patch("app.kis.balance.kis_request", side_effect=RuntimeError("boom")),
            pytest.raises(RuntimeError),
        ):
            await get_overseas_deposit_usd("k", "s", "t", "12345678", is_mock=False)


def _domestic_row(ticker: str) -> dict:
    return {
        "pdno": ticker,
        "prdt_name": ticker,
        "hldg_qty": "1",
        "pchs_avg_pric": "100",
        "prpr": "100",
        "evlu_amt": "100",
        "evlu_pfls_amt": "0",
        "evlu_pfls_rt": "0",
    }


class TestKisBalancePagination:
    """실계좌 미검증 — KIS 문서 규약(응답 헤더 tr_cont F/M=다음 있음, 요청 헤더 tr_cont=N + CTX_AREA 키) 기반."""

    @pytest.mark.asyncio
    async def test_domestic_follows_tr_cont_to_next_page(self):
        calls: list[dict] = []

        async def _fake(*args, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                kwargs["response_headers"]["tr_cont"] = "M"
                return {
                    "output1": [_domestic_row("005930")],
                    "output2": [{"prvs_rcdl_excc_amt": "1"}],
                    "ctx_area_fk100": "FK1",
                    "ctx_area_nk100": "NK1",
                }
            kwargs["response_headers"]["tr_cont"] = "D"
            return {"output1": [_domestic_row("000660")], "output2": [{"prvs_rcdl_excc_amt": "1"}]}

        with patch("app.kis.balance.kis_request", side_effect=_fake):
            result = await get_domestic_balance("k", "s", "t", "12345678", is_mock=False)

        assert [p["ticker"] for p in result["positions"]] == ["005930", "000660"]
        assert calls[1]["headers"]["tr_cont"] == "N"
        assert calls[1]["params"]["CTX_AREA_NK100"] == "NK1"
        assert calls[1]["params"]["CTX_AREA_FK100"] == "FK1"

    @pytest.mark.asyncio
    async def test_domestic_stops_on_last_page_even_with_ctx_key(self):
        """마지막 페이지(tr_cont=D)도 본문에 연속키가 남을 수 있다 — 헤더 기준으로 멈춰야 이중 집계가 없다."""
        calls = 0

        async def _fake(*args, **kwargs):
            nonlocal calls
            calls += 1
            kwargs["response_headers"]["tr_cont"] = "D"
            return {"output1": [_domestic_row("005930")], "output2": [{}], "ctx_area_nk100": "NK1"}

        with patch("app.kis.balance.kis_request", side_effect=_fake):
            result = await get_domestic_balance("k", "s", "t", "12345678", is_mock=False)

        assert calls == 1
        assert len(result["positions"]) == 1

    @pytest.mark.asyncio
    async def test_overseas_follows_tr_cont_per_exchange(self):
        from app.kis.balance import get_overseas_balance

        seen: dict[str, int] = {}

        async def _fake(*args, **kwargs):
            exch = kwargs["params"]["OVRS_EXCG_CD"]
            seen[exch] = seen.get(exch, 0) + 1
            if exch == "NASD" and seen[exch] == 1:
                kwargs["response_headers"]["tr_cont"] = "F"
                return {**_overseas_response("AAPL"), "ctx_area_nk200": "NK"}
            return _overseas_response("MSFT" if exch == "NASD" else exch)

        with patch("app.kis.balance.kis_request", side_effect=_fake):
            result = await get_overseas_balance("k", "s", "t", "12345678", is_mock=False)

        tickers = sorted(p["ticker"] for p in result["positions"])
        assert tickers == ["AAPL", "AMEX", "MSFT", "NYSE"]


class TestKisBalancePaginationGuards:
    """상한·반복 키에서 부분 목록을 돌려주면 동기화가 나머지 보유종목을 "매도됨"으로 지운다 — 실패로 올려야 한다."""

    @pytest.mark.asyncio
    async def test_repeated_ctx_key_raises(self):
        async def _fake(*args, **kwargs):
            kwargs["response_headers"]["tr_cont"] = "M"
            return {"output1": [_domestic_row("005930")], "output2": [{}], "ctx_area_nk100": "SAME"}

        with (
            patch("app.kis.balance.kis_request", side_effect=_fake),
            pytest.raises(RuntimeError, match="연속조회"),
        ):
            await get_domestic_balance("k", "s", "t", "12345678", is_mock=False)

    @pytest.mark.asyncio
    async def test_page_limit_raises(self):
        page = 0

        async def _fake(*args, **kwargs):
            nonlocal page
            page += 1
            kwargs["response_headers"]["tr_cont"] = "M"
            return {"output1": [_domestic_row(f"{page:06d}")], "output2": [{}], "ctx_area_nk100": f"NK{page}"}

        with (
            patch("app.kis.balance.kis_request", side_effect=_fake),
            pytest.raises(RuntimeError, match="연속조회"),
        ):
            await get_domestic_balance("k", "s", "t", "12345678", is_mock=False)


class TestKisOverseasRealAccountSemantics:
    """plans/109 B1·B2 — 실계좌 NASD는 "미국전체"라 NYSE 종목이 두 응답에 모두 나온다."""

    @staticmethod
    def _response(tickers, output2=None):
        return {
            "output1": [
                {
                    "ovrs_pdno": ticker,
                    "ovrs_item_name": ticker,
                    "ovrs_cblc_qty": "10",
                    "pchs_avg_pric": "100",
                    "now_pric2": "110",
                    "ovrs_stck_evlu_amt": "1100",
                    "frcr_evlu_pfls_amt": "100",
                    "evlu_pfls_rt": "10",
                }
                for ticker in tickers
            ],
            "output2": output2 or {},
        }

    async def _balance(self, by_exchange):
        from app.kis.balance import get_overseas_balance

        async def _fake(*args, **kwargs):
            if _is_present_balance(kwargs):
                return by_exchange.get("PRESENT", {"output3": {}})
            return by_exchange[kwargs["params"]["OVRS_EXCG_CD"]]

        with patch("app.kis.balance.kis_request", new=AsyncMock(side_effect=_fake)):
            return await get_overseas_balance("k", "s", "t", "12345678-01", is_mock=False)

    @pytest.mark.asyncio
    async def test_same_ticker_in_nasd_and_nyse_counts_once_with_specific_market(self):
        result = await self._balance(
            {
                "NYSE": self._response(["KO"]),
                "AMEX": self._response(["SPY"]),
                "NASD": self._response(["KO", "SPY", "AAPL"]),
            }
        )

        assert {p["ticker"]: p["market"] for p in result["positions"]} == {
            "KO": "NYSE",
            "SPY": "AMEX",
            "AAPL": "NASDAQ",
        }
        assert result["total_value_usd"] == 3300

    @pytest.mark.asyncio
    async def test_missing_deposit_field_is_unknown_not_zero(self):
        empty = self._response([])
        result = await self._balance({"NYSE": empty, "AMEX": empty, "NASD": empty})

        assert result["deposit_usd"] is None

    @pytest.mark.asyncio
    async def test_deposit_field_when_present_is_used(self):
        empty = self._response([])
        result = await self._balance({"NYSE": empty, "AMEX": empty, "NASD": empty, "PRESENT": _present_response("50")})

        assert result["deposit_usd"] == 50.0


class TestKisBalanceUntrustworthyResponse:
    @pytest.mark.asyncio
    async def test_more_pages_without_key_raises_instead_of_partial_list(self):
        from app.exceptions import BalancePaginationError
        from app.kis.balance import get_domestic_balance

        async def _fake(*args, **kwargs):
            kwargs["response_headers"]["tr_cont"] = "M"
            return {"output1": [], "output2": [{}], "ctx_area_fk100": "", "ctx_area_nk100": ""}

        with (
            patch("app.kis.balance.kis_request", new=AsyncMock(side_effect=_fake)),
            pytest.raises(BalancePaginationError),
        ):
            await get_domestic_balance("k", "s", "t", "12345678-01", is_mock=False)

    @pytest.mark.asyncio
    async def test_missing_summary_raises_instead_of_zero_total(self):
        from app.exceptions import BalanceResponseError
        from app.kis.balance import get_domestic_balance

        async def _fake(*args, **kwargs):
            return {"output1": [], "output2": []}

        with (
            patch("app.kis.balance.kis_request", new=AsyncMock(side_effect=_fake)),
            pytest.raises(BalanceResponseError),
        ):
            await get_domestic_balance("k", "s", "t", "12345678-01", is_mock=False)
