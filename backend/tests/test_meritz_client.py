"""meritz/client.py·auth.py — 오류가 전부 HTTP 500 + rsp_cd로 오는 응답 해석과 요청 형태 (plans/166).

메리츠는 입력 오류·거부·rate limit·토큰 만료를 모두 HTTP 500으로 보낸다. 상태 코드만 보면
거부된 요청을 5xx로 재시도하고, 주문은 "처리 여부 불명"으로 잘못 분류된다 — 본문 코드로 갈라야 한다.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from pytest_httpx import HTTPXMock

from app.meritz import auth as meritz_auth
from app.meritz import client as meritz_client
from app.meritz.client import MeritzApiError, MeritzTokenExpiredError, meritz_request
from app.meritz.constants import MERITZ_BASE_URL, MERITZ_DEPOSIT_PATH, MERITZ_TOKEN_PATH

URL = f"{MERITZ_BASE_URL}{MERITZ_DEPOSIT_PATH}"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    """초당 호출 제한·재시도 대기를 끈다 — 응답 해석 검증과 무관."""
    monkeypatch.setattr(meritz_client._rate_limiter, "acquire", AsyncMock())
    monkeypatch.setattr("app.providers.http_client.asyncio.sleep", AsyncMock())


class TestMeritzRequest:
    @pytest.mark.asyncio
    async def test_success_returns_body_and_sends_mac_address(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(url=URL, json={"data": {"tfam": 0}, "rsp_cd": "5766", "tr_cont": "0"})

        body = await meritz_request("GET", MERITZ_DEPOSIT_PATH, access_token="tok")

        assert body["rsp_cd"] == "5766"
        req = httpx_mock.get_requests()[0]
        assert req.headers["authorization"] == "Bearer tok"
        # 누락 시 IGW50024로 거부된다(실측)
        assert len(req.headers["mac_address"]) == 12

    @pytest.mark.asyncio
    async def test_http_500_with_rsp_cd_raises_api_error_without_retry(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            url=URL, status_code=500, json={"rsp_cd": "IGW50025", "rsp_msg": "시장 분류 코드는 필수입니다."}
        )

        with pytest.raises(MeritzApiError) as exc:
            await meritz_request("GET", MERITZ_DEPOSIT_PATH, access_token="tok")

        assert exc.value.code == "IGW50025"
        assert exc.value.status_code == 500
        assert len(httpx_mock.get_requests()) == 1  # 같은 거부를 재시도하지 않는다

    @pytest.mark.asyncio
    async def test_sub_message_is_appended(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            url=URL, status_code=500, json={"rsp_cd": "5018", "rsp_msg": "입력값 오류", "rsp_sub_msg": "iscd"}
        )

        with pytest.raises(MeritzApiError, match=r"입력값 오류 \(iscd\)"):
            await meritz_request("GET", MERITZ_DEPOSIT_PATH, access_token="tok")

    @pytest.mark.asyncio
    async def test_rate_limit_code_is_retried(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            url=URL, status_code=500, json={"rsp_cd": "EGW00200", "rsp_msg": "초당 거래건수를 초과하였습니다."}
        )
        httpx_mock.add_response(url=URL, json={"data": {}, "rsp_cd": "5766"})

        body = await meritz_request("GET", MERITZ_DEPOSIT_PATH, access_token="tok")

        assert body["rsp_cd"] == "5766"
        assert len(httpx_mock.get_requests()) == 2

    @pytest.mark.asyncio
    @pytest.mark.parametrize("code", ["EGW00121", "EGW00123"])
    async def test_token_codes_raise_token_expired(self, httpx_mock: HTTPXMock, code):
        httpx_mock.add_response(url=URL, status_code=500, json={"rsp_cd": code, "rsp_msg": "유효하지 않은 token"})

        with pytest.raises(MeritzTokenExpiredError):
            await meritz_request("GET", MERITZ_DEPOSIT_PATH, access_token="tok")

    @pytest.mark.asyncio
    async def test_order_style_call_rejection_is_definitive_not_outcome_unknown(self, httpx_mock: HTTPXMock):
        """재시도 끈 호출(주문)도 본문 코드가 있으면 확정 거부 — '처리 여부 불명'으로 두면 사용자가 재주문한다."""
        httpx_mock.add_response(url=URL, status_code=500, json={"rsp_cd": "IGW50002", "rsp_msg": "가격 오류"})

        with pytest.raises(MeritzApiError):
            await meritz_request("POST", MERITZ_DEPOSIT_PATH, access_token="tok", retry_on_request_error=False)

    @pytest.mark.asyncio
    async def test_non_json_500_falls_back_to_status_handling(self, httpx_mock: HTTPXMock):
        import httpx

        for _ in range(3):
            httpx_mock.add_response(url=URL, status_code=502, text="Bad Gateway")

        with pytest.raises(httpx.HTTPStatusError):
            await meritz_request("GET", MERITZ_DEPOSIT_PATH, access_token="tok")


class TestMeritzToken:
    TOKEN_URL = f"{MERITZ_BASE_URL}{MERITZ_TOKEN_PATH}"

    @pytest.mark.asyncio
    async def test_request_token_form_and_expiry(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            url=self.TOKEN_URL,
            json={"access_token": "abc", "expires_in": 43200, "token_type": "Bearer", "scope": "login"},
        )

        token, expires_in = await meritz_auth._request_token("key", "secret")

        assert (token, expires_in) == ("abc", 43200)
        req = httpx_mock.get_requests()[0]
        body = req.content.decode()
        for part in ("grant_type=client_credentials", "client_id=key", "client_secret=secret", "scope=login"):
            assert part in body
        assert "mac_address" in req.headers

    @pytest.mark.asyncio
    async def test_invalid_key_raises_api_error_with_code(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            url=self.TOKEN_URL, status_code=500, json={"rsp_cd": "EGW00103", "rsp_msg": "유효하지 않은 client_id"}
        )

        with pytest.raises(MeritzApiError) as exc:
            await meritz_auth.verify_credentials("bad", "secret")

        assert exc.value.code == "EGW00103"

    @pytest.mark.asyncio
    async def test_missing_access_token_raises(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(url=self.TOKEN_URL, json={"token_type": "Bearer"})

        with pytest.raises(MeritzApiError):
            await meritz_auth._request_token("key", "secret")
