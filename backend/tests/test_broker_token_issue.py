"""증권사 토큰 발급 응답 해석(토스·메리츠·키움) — 발급 경로는 운영에서 하루 한두 번만 돌아 회귀가 늦게 드러난다.

응답 형태(표준 OAuth·result 래핑·키움 `token`/`expires_dt`)·만료 기본값·오류 봉투 → 도메인 예외를 실제 HTTP 수준에서
고정한다(plans/181 B4).
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pytest_httpx import HTTPXMock

from app.kiwoom import auth as kiwoom_auth
from app.kiwoom.client import KiwoomTokenIssueError
from app.meritz import auth as meritz_auth
from app.meritz.client import MeritzApiError
from app.toss import auth as toss_auth
from app.toss.client import TossApiError

# ── 토스 ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_toss_token_standard_response(httpx_mock: HTTPXMock):
    httpx_mock.add_response(json={"access_token": "tok", "expires_in": 1800})
    assert await toss_auth._request_token("id", "secret") == ("tok", 1800)
    body = httpx_mock.get_requests()[0].content.decode()
    assert "grant_type=client_credentials" in body


@pytest.mark.asyncio
async def test_toss_token_result_wrapped_and_default_expiry(httpx_mock: HTTPXMock):
    httpx_mock.add_response(json={"result": {"access_token": "tok"}})
    assert await toss_auth._request_token("id", "secret") == ("tok", toss_auth._DEFAULT_EXPIRES_IN)


@pytest.mark.asyncio
async def test_toss_token_error_envelope_keeps_status(httpx_mock: HTTPXMock):
    """오류 봉투는 HTTP 상태와 함께 `TossApiError`로 — provider가 403(IP 미등록)을 이 값으로 가른다."""
    httpx_mock.add_response(status_code=403, json={"error": {"code": "edge-blocked", "message": "blocked"}})
    with pytest.raises(TossApiError) as exc:
        await toss_auth._request_token("id", "secret")
    assert (exc.value.code, exc.value.status_code) == ("edge-blocked", 403)


@pytest.mark.asyncio
async def test_toss_token_error_without_envelope_raises_http_error(httpx_mock: HTTPXMock):
    httpx_mock.add_response(status_code=502, text="bad gateway")
    with pytest.raises(httpx.HTTPStatusError):
        await toss_auth._request_token("id", "secret")


@pytest.mark.asyncio
async def test_toss_token_missing_access_token(httpx_mock: HTTPXMock):
    httpx_mock.add_response(json={"token_type": "Bearer"})
    with pytest.raises(TossApiError) as exc:
        await toss_auth._request_token("id", "secret")
    assert exc.value.code == "no-access-token"


# ── 메리츠 ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_meritz_token_response_and_default_expiry(httpx_mock: HTTPXMock):
    httpx_mock.add_response(json={"access_token": "mtok"})
    assert await meritz_auth._request_token("key", "secret") == ("mtok", meritz_auth._DEFAULT_EXPIRES_IN)
    request = httpx_mock.get_requests()[0]
    assert request.headers["mac_address"]  # 필수 헤더(값 검증 없음)
    assert "scope=login" in request.content.decode()


@pytest.mark.asyncio
async def test_meritz_token_error_body_code(httpx_mock: HTTPXMock):
    """메리츠는 오류를 HTTP 500 + 본문 `rsp_cd`로 준다 — 상태 코드가 아니라 본문 코드로 판정."""
    httpx_mock.add_response(status_code=500, json={"rsp_cd": "EGW00103", "rsp_msg": "유효하지 않은 AppKey"})
    with pytest.raises(MeritzApiError) as exc:
        await meritz_auth._request_token("key", "secret")
    assert exc.value.code == "EGW00103"


@pytest.mark.asyncio
async def test_meritz_token_non_json_error_raises_http_error(httpx_mock: HTTPXMock):
    httpx_mock.add_response(status_code=503, text="maintenance")
    with pytest.raises(httpx.HTTPStatusError):
        await meritz_auth._request_token("key", "secret")


@pytest.mark.asyncio
async def test_meritz_token_missing_access_token(httpx_mock: HTTPXMock):
    httpx_mock.add_response(json={"rsp_cd": "0000"})
    with pytest.raises(MeritzApiError):
        await meritz_auth._request_token("key", "secret")


# ── 키움 ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_kiwoom_token_rejected_return_code(httpx_mock: HTTPXMock):
    """잘못된 키는 HTTP 200 + return_code != 0으로 온다."""
    httpx_mock.add_response(json={"return_code": 3, "return_msg": "인증 실패"})
    with pytest.raises(KiwoomTokenIssueError, match="인증 실패"):
        await kiwoom_auth._request_token("key", "secret", is_mock=False)


@pytest.mark.asyncio
async def test_kiwoom_token_http_error(httpx_mock: HTTPXMock):
    httpx_mock.add_response(status_code=500, json={"return_code": 1, "return_msg": "서버 오류"})
    with pytest.raises(httpx.HTTPStatusError):
        await kiwoom_auth._request_token("key", "secret", is_mock=True)


@pytest.mark.asyncio
async def test_kiwoom_token_expires_dt_is_kst_wall_clock(httpx_mock: HTTPXMock):
    """키움 `expires_dt`는 구분자 없는 KST 벽시계 값 — UTC로 저장하면 9시간 어긋난다."""
    httpx_mock.add_response(json={"return_code": 0, "token": "ktok", "expires_dt": "20261207090000"})
    with patch.object(kiwoom_auth, "store_token", new=AsyncMock()) as store:
        token = await kiwoom_auth._fetch_and_store_token(
            "key", "secret", is_mock=False, cache=None, db=None, user_id="u", account_id="a"
        )
    assert token == "ktok"
    assert store.await_args.kwargs["expires_at"] == datetime(2026, 12, 7, 0, 0, tzinfo=UTC)
