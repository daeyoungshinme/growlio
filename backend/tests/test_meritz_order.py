"""meritz/order.py — 실제 HTTP 요청 모양과 접수/거부/접수 불명 판정 (plans/166 배치 B)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from pytest_httpx import HTTPXMock

from app.exceptions import BalanceResponseError, BrokerOrderRejectedError
from app.meritz import client as meritz_client
from app.meritz import order
from app.meritz.balance import get_overseas_orderable_usd
from app.meritz.client import MeritzApiError
from app.meritz.constants import MERITZ_BASE_URL
from app.providers.http_client import BrokerRequestError, is_outcome_unknown_message

OVERSEAS = f"{MERITZ_BASE_URL}/trading/v1/overseas/orders"
DOMESTIC = f"{MERITZ_BASE_URL}/trading/v1/orders"
ACCEPTED = {"data": {"oder_no": 284260, "warn_cls_code": "0", "warn_msg": ""}, "rsp_cd": "0001", "tr_cont": "0"}
ORDERED_AT = datetime(2026, 12, 3, 15, 30, tzinfo=UTC)  # KST 12-04 00:30, 미국 동부 12-03 10:30


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(meritz_client._rate_limiter, "acquire", AsyncMock())
    monkeypatch.setattr("app.providers.http_client.asyncio.sleep", AsyncMock())


async def _overseas_buy(**kw):
    args = {"side": "BUY", "ticker": "SCHD", "exchange_vendor": "0066", "quantity": 2, **kw}
    return await order.place_overseas_order("tok", **args)


def _last_body(httpx_mock: HTTPXMock) -> dict:
    return json.loads(httpx_mock.get_requests()[-1].content)


class TestPlaceOrder:
    @pytest.mark.asyncio
    async def test_overseas_limit_buy(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(method="POST", url=f"{OVERSEAS}/buy", json=ACCEPTED)

        result = await _overseas_buy(order_type="LIMIT", limit_price=27.126)

        assert result["order_no"] == "284260"
        assert _last_body(httpx_mock) == {
            "ovrs_stck_symb_iscd": "SCHD",
            "ovrs_exch_vndr_idno": "0066",
            "oder_cls_code": "01",
            "oder_cond_cls_code": "0",
            "odqt": "2",
            "ovrs_stck_oder_prc": "27.13",
            "warn_cnfr_yn": "N",
        }

    @pytest.mark.asyncio
    async def test_overseas_market_sell(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(method="POST", url=f"{OVERSEAS}/sell", json=ACCEPTED)

        await _overseas_buy(side="SELL")

        body = _last_body(httpx_mock)
        assert (body["oder_cls_code"], body["ovrs_stck_oder_prc"]) == ("05", "0")

    @pytest.mark.asyncio
    async def test_unknown_exchange_rejected_without_request(self, httpx_mock: HTTPXMock):
        with pytest.raises(BrokerOrderRejectedError):
            await _overseas_buy(exchange_vendor=None)
        assert httpx_mock.get_requests() == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("side", "order_type", "price", "cls", "unpr"),
        [("BUY", "LIMIT", 71000.0, "01", "71000"), ("SELL", "MARKET", None, "05", "0")],
    )
    async def test_domestic(self, httpx_mock: HTTPXMock, side, order_type, price, cls, unpr):
        httpx_mock.add_response(method="POST", url=f"{DOMESTIC}/{side.lower()}", json=ACCEPTED)

        await order.place_domestic_order(
            "tok", side=side, ticker="005930", quantity=3, order_type=order_type, limit_price=price
        )

        body = _last_body(httpx_mock)
        assert body["iscd"] == "A005930"
        assert (body["oder_cls_code"], body["oder_unpr"], body["odqt"]) == (cls, unpr, "3")
        assert body["exch_kind_code"] == "01"


class TestOutcome:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("warn", ["1", "2", "3"])
    async def test_warning_means_not_accepted_and_is_not_resent(self, httpx_mock: HTTPXMock, warn):
        """rsp_cd가 접수 성공(0001)이어도 warn_cls_code가 0이 아니면 미접수다."""
        httpx_mock.add_response(
            json={"data": {"oder_no": 0, "warn_cls_code": warn, "warn_msg": "PTP 종목"}, "rsp_cd": "0001"}
        )

        with pytest.raises(BrokerOrderRejectedError, match="PTP 종목"):
            await _overseas_buy()
        assert len(httpx_mock.get_requests()) == 1

    @pytest.mark.asyncio
    async def test_http_500_body_error_is_definite_rejection(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(status_code=500, json={"rsp_cd": "5806", "rsp_msg": "거래소 벤더코드 오류"})

        with pytest.raises(MeritzApiError, match="벤더코드"):
            await _overseas_buy()
        assert len(httpx_mock.get_requests()) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("code", ["0760", "IGW50002", "EGW00103", "EGW00202"])
    async def test_documented_rejections(self, httpx_mock: HTTPXMock, code):
        httpx_mock.add_response(status_code=500, json={"rsp_cd": code, "rsp_msg": "거부"})

        with pytest.raises(MeritzApiError):
            await _overseas_buy()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("code", ["EGW00002", "EGW00301", "\x00\x00"])
    @pytest.mark.parametrize("cancel", [False, True])
    async def test_server_side_error_is_outcome_unknown(self, httpx_mock: HTTPXMock, code, cancel):
        """서버측·미지·손상 코드는 접수 뒤에 났을 수 있다 — 확정 거부로 적으면 재주문으로 이중 발주된다."""
        httpx_mock.add_response(status_code=500, json={"rsp_cd": code, "rsp_msg": "서버 오류"})

        call = (
            order.cancel_domestic_order("tok", ticker="005930", order_no="140", quantity=3)
            if cancel
            else _overseas_buy()
        )
        with pytest.raises(BrokerRequestError) as exc:
            await call
        assert is_outcome_unknown_message(str(exc.value))
        assert len(httpx_mock.get_requests()) == 1

    @pytest.mark.asyncio
    async def test_order_no_with_odd_code_is_outcome_unknown(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(json={"data": [{"oder_no": 77, "warn_cls_code": "0"}], "rsp_cd": "\x00"})

        with pytest.raises(BrokerRequestError) as exc:
            await _overseas_buy()
        assert is_outcome_unknown_message(str(exc.value))

    @pytest.mark.asyncio
    async def test_other_code_without_order_no_is_rejected(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(json={"data": None, "rsp_cd": "9999", "rsp_msg": "장 종료"})

        with pytest.raises(BrokerOrderRejectedError, match="장 종료"):
            await _overseas_buy()

    @pytest.mark.asyncio
    async def test_expired_token_is_rejected(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(status_code=500, json={"rsp_cd": "EGW00123", "rsp_msg": "만료"})

        with pytest.raises(BrokerOrderRejectedError, match="토큰"):
            await _overseas_buy()


class TestCancel:
    @staticmethod
    async def _cancel():
        return await order.cancel_overseas_order(
            "tok", ticker="SCHD", order_no="284260", order_type="LIMIT", quantity=10, ordered_at=ORDERED_AT
        )

    @staticmethod
    def _row(**kw) -> dict:
        row = {"oder_date": "20261203", "oder_no": 284260, "iscd": "SCHD.K"}
        return {**row, "oder_dqty": "10.0000", "cntg_dqty": "4.0000", "ncnt_odqt": 0, **kw}

    def _history(self, httpx_mock: HTTPXMock, rows: list[dict]) -> None:
        httpx_mock.add_response(method="GET", json={"data": rows, "rsp_cd": "5766", "tr_cont": "0"})

    @pytest.mark.asyncio
    async def test_overseas_sends_remaining_qty_and_history_date(self, httpx_mock: HTTPXMock):
        """다른 날 같은 번호보다 실행일(미국 현지일) 행을, 잔량은 ncnt_odqt가 아니라 주문-체결로 구한다."""
        other_day = self._row(oder_date="20261204", cntg_dqty="0")
        other_ticker = self._row(iscd="VOO.K", cntg_dqty="0")
        self._history(httpx_mock, [other_day, other_ticker, self._row()])
        httpx_mock.add_response(method="POST", url=f"{OVERSEAS}/cancel", json=ACCEPTED)

        await self._cancel()

        params = httpx_mock.get_requests()[0].url.params
        assert (params["oder_sta_date"], params["oder_fin_date"]) == ("20261202", "20261204")
        assert _last_body(httpx_mock) == {
            "oder_date": "20261203",
            "orgl_oder_no": "284260",
            "oder_cls_code": "01",
            "odqt": "6",
            "warn_cnfr_yn": "N",
        }

    @pytest.mark.asyncio
    async def test_overseas_fully_filled_is_rejected_without_cancel(self, httpx_mock: HTTPXMock):
        self._history(httpx_mock, [self._row(cntg_dqty="10")])

        with pytest.raises(BrokerOrderRejectedError, match="잔량이 없습니다"):
            await self._cancel()
        assert len(httpx_mock.get_requests()) == 1

    @pytest.mark.asyncio
    async def test_overseas_not_in_history_falls_back_to_original(self, httpx_mock: HTTPXMock):
        self._history(httpx_mock, [])
        httpx_mock.add_response(method="POST", json=ACCEPTED)

        await self._cancel()

        body = _last_body(httpx_mock)
        assert (body["oder_date"], body["odqt"]) == ("20261203", "10")

    @pytest.mark.asyncio
    async def test_domestic_cancels_everything_left(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(method="POST", url=f"{DOMESTIC}/cancel", json=ACCEPTED)

        await order.cancel_domestic_order("tok", ticker="005930", order_no="140", quantity=3)

        body = _last_body(httpx_mock)
        assert (body["iscd"], body["orgl_oder_no"], body["whol_rctf_cncl_yn"]) == ("A005930", "140", "Y")
        assert body["exch_kind_code"] == "01"


class TestOrderableUsd:
    @pytest.mark.asyncio
    async def test_reads_usd_row_without_integrated_margin(self, httpx_mock: HTTPXMock):
        rows = [
            {"crcd": "JPY", "oder_crnc_oder_able_camt": "9"},
            {"crcd": "USD", "oder_crnc_oder_able_camt": "13233.19"},
        ]
        httpx_mock.add_response(json={"data": rows, "rsp_cd": "5766"})

        assert await get_overseas_orderable_usd("tok") == pytest.approx(13233.19)
        assert httpx_mock.get_requests()[0].url.params["intg_marg_iqry_yn"] == "N"

    @pytest.mark.asyncio
    async def test_no_usd_row_is_zero_but_missing_amount_raises(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(json={"data": [], "rsp_cd": "5820"})
        httpx_mock.add_response(json={"data": [{"crcd": "USD"}], "rsp_cd": "5766"})

        assert await get_overseas_orderable_usd("tok") == 0.0
        with pytest.raises(BalanceResponseError):
            await get_overseas_orderable_usd("tok")
