"""KIS 국내 시세·배당 응답 파싱 — 증권사 응답 형식이 바뀌면 조용히 0이 되는 곳이라 파싱 규칙을 고정한다."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.kis.client import KisApiError
from app.kis.domestic_quote import (
    get_domestic_dividend_info,
    get_domestic_etf_dividend_info,
    get_domestic_price,
)

CREDS = {"app_key": "k", "app_secret": "s", "access_token": "t", "ticker": "005930", "is_mock": False}


def _patch_response(data: dict | None = None, *, side_effect: Exception | None = None):
    mock = AsyncMock(return_value=data, side_effect=side_effect)
    return patch("app.kis.domestic_quote.kis_request", mock), mock


async def test_price_reads_stck_prpr():
    ctx, mock = _patch_response({"rt_cd": "0", "output": {"stck_prpr": "71500"}})
    with ctx:
        assert await get_domestic_price("k", "s", "t", "005930", is_mock=False) == 71500.0
    assert mock.call_args.kwargs["params"]["FID_INPUT_ISCD"] == "005930"


async def test_stock_dividend_converts_percent_to_decimal():
    ctx, _ = _patch_response({"rt_cd": "0", "output": {"stck_divi_rate": "2.15", "per_divi_amt": "1444"}})
    with ctx:
        info = await get_domestic_dividend_info(**CREDS)
    assert info == {"dps": 1444.0, "dividend_yield": pytest.approx(0.0215)}


async def test_etf_dividend_prefers_etf_fields_then_falls_back():
    ctx, _ = _patch_response(
        {"rt_cd": "0", "output": {"etf_divi_rt": "", "stck_divi_rate": "3.5", "etf_divi_amt": "120"}}
    )
    with ctx:
        info = await get_domestic_etf_dividend_info(**CREDS)
    # 비어 있는 ETF 배당률은 건너뛰고 주식 필드를, 분배금은 ETF 필드를 쓴다
    assert info == {"dps": 120.0, "dividend_yield": 0.035}


async def test_unparseable_values_become_zero():
    ctx, _ = _patch_response({"rt_cd": "0", "output": {"stck_divi_rate": "N/A", "per_divi_amt": "-"}})
    with ctx:
        info = await get_domestic_dividend_info(**CREDS)
    assert info == {"dps": 0.0, "dividend_yield": 0.0}


async def test_missing_fields_become_zero():
    ctx, _ = _patch_response({"rt_cd": "0", "output": {}})
    with ctx:
        assert await get_domestic_etf_dividend_info(**CREDS) == {"dps": 0.0, "dividend_yield": 0.0}


@pytest.mark.parametrize("status", [400, 404])
async def test_unknown_ticker_http_error_is_empty(status):
    request = httpx.Request("GET", "https://example.invalid")
    error = httpx.HTTPStatusError("x", request=request, response=httpx.Response(status, request=request))
    ctx, _ = _patch_response(side_effect=error)
    with ctx:
        assert await get_domestic_dividend_info(**CREDS) == {"dps": 0.0, "dividend_yield": 0.0}


async def test_server_error_and_logical_error_propagate():
    """5xx·논리 오류는 삼키지 않는다 — 배당 폴백 체인이 실패로 받아 다음 소스로 넘어간다."""
    request = httpx.Request("GET", "https://example.invalid")
    server_error = httpx.HTTPStatusError("x", request=request, response=httpx.Response(500, request=request))
    ctx, _ = _patch_response(side_effect=server_error)
    with ctx, pytest.raises(httpx.HTTPStatusError):
        await get_domestic_dividend_info(**CREDS)

    ctx, _ = _patch_response(side_effect=KisApiError("1", "조회 불가"))
    with ctx, pytest.raises(KisApiError):
        await get_domestic_etf_dividend_info(**CREDS)
