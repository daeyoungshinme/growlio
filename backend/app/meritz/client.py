"""메리츠증권 Open API 기본 HTTP 클라이언트 — 속도제한 + 재시도 포함.

`providers/http_client.broker_request()`에 위임하되 메리츠 응답 형태를 어댑팅한다:
  - 오류는 전부 HTTP 500 + `{"rsp_cd", "rsp_msg", "rsp_sub_msg"}` — `raise_error_body`로 본문 코드를 보고
    바로 `MeritzApiError`를 던진다(5xx 재시도로 같은 거부를 반복하지 않게).
  - 토큰 만료·무효는 `EGW00123`/`EGW00121`, rate limit은 `EGW00200`(broker_request가 백오프 재시도).
  - HTTP 200은 `rsp_cd`가 API마다 달라도(0000/5766/5762/0001…) 성공으로 본다.
"""

from __future__ import annotations

import asyncio
from typing import Any

import structlog

from app.core.config import settings
from app.meritz.constants import MERITZ_BASE_URL, MERITZ_TOKEN_ERROR_CODES
from app.providers.http_client import AsyncRateLimiter, broker_request

logger = structlog.get_logger()

_semaphore = asyncio.Semaphore(settings.meritz_semaphore_limit)
_rate_limiter = AsyncRateLimiter(rate=settings.meritz_rate_per_second)


class MeritzTokenExpiredError(Exception):
    """메리츠 액세스 토큰 만료/무효 오류."""


class MeritzApiError(Exception):
    """메리츠 API 논리 오류 (rsp_cd/rsp_msg)."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(f"메리츠 API 오류 [{code}]: {message}")


def error_from_body(data: dict[str, Any], status_code: int | None) -> MeritzApiError | None:
    """오류 본문을 MeritzApiError로 — 코드가 없으면 None(상태 코드 처리에 맡긴다)."""
    code = data.get("rsp_cd")
    if not code:
        return None
    msg = str(data.get("rsp_msg") or "알 수 없는 오류")
    sub = data.get("rsp_sub_msg")
    if sub:
        msg = f"{msg} ({sub})"
    return MeritzApiError(str(code), msg, status_code=status_code)


def _check_token_expired(data: dict[str, Any], status_code: int) -> bool:
    return data.get("rsp_cd") in MERITZ_TOKEN_ERROR_CODES


def _check_api_error(data: dict[str, Any], path: str) -> None:
    # HTTP 200은 성공 — 만료 코드만 방어적으로 본다
    if data.get("rsp_cd") in MERITZ_TOKEN_ERROR_CODES:
        raise MeritzTokenExpiredError(str(data.get("rsp_msg") or ""))


def _raise_error_body(data: dict[str, Any], path: str, status_code: int) -> None:
    err = error_from_body(data, status_code)
    if err is None:
        return
    logger.warning("meritz_api_error", code=err.code, msg=err.message, path=path, status=status_code)
    raise err


def auth_headers(access_token: str) -> dict[str, str]:
    return {
        "authorization": f"Bearer {access_token}",
        "mac_address": settings.meritz_mac_address,
        "content-type": "application/json; charset=utf-8",
    }


async def meritz_request(
    method: str,
    path: str,
    *,
    access_token: str,
    params: dict[str, str] | None = None,
    json: dict[str, Any] | None = None,
    retries: int | None = None,
    retry_on_request_error: bool = True,
) -> dict[str, Any]:
    """메리츠 Open API 호출. 성공 시 응답 본문 dict(`data`·`tr_cont` 등)를 그대로 반환한다."""
    await _rate_limiter.acquire()  # broker_request 밖에서 호출 — 세마포어 취득 전 간격 보장
    return await broker_request(
        method,
        path,
        base_url=MERITZ_BASE_URL,
        headers=auth_headers(access_token),
        params=params,
        json=json,
        retries=retries if retries is not None else settings.meritz_default_retries,
        ssl_verify=True,
        semaphore=_semaphore,
        log_prefix="meritz",
        check_token_expired=_check_token_expired,
        check_api_error=_check_api_error,
        token_expired_exc=MeritzTokenExpiredError,
        retry_on_request_error=retry_on_request_error,
        raise_error_body=_raise_error_body,
    )
