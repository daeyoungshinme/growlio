"""KIS/Kiwoom/Toss/메리츠 공유 HTTP 클라이언트 — 속도제한·재시도 로직 추출."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Callable
from typing import Any

import httpx
import structlog

logger = structlog.get_logger()

_LIMITS = httpx.Limits(max_connections=20, max_keepalive_connections=10)
_ssl_client: httpx.AsyncClient | None = None
_nossl_client: httpx.AsyncClient | None = None


def _get_client(ssl_verify: bool) -> httpx.AsyncClient:
    global _ssl_client, _nossl_client
    if ssl_verify:
        if _ssl_client is None:
            _ssl_client = httpx.AsyncClient(timeout=30.0, verify=True, limits=_LIMITS)
        return _ssl_client
    else:
        if _nossl_client is None:
            _nossl_client = httpx.AsyncClient(timeout=30.0, verify=False, limits=_LIMITS)  # nosec B501 — 특정 증권사 API SSL 미지원
        return _nossl_client


async def close_http_client() -> None:
    """앱 종료 시 싱글턴 HTTP 클라이언트를 닫는다."""
    global _ssl_client, _nossl_client
    if _ssl_client is not None:
        await _ssl_client.aclose()
        _ssl_client = None
    if _nossl_client is not None:
        await _nossl_client.aclose()
        _nossl_client = None


# 주문·취소 접수 응답을 못 받은 실패의 메시지 표식 — 실제로는 접수됐을 수 있어 "체결 안 됨"으로 알리면
# 사용자가 다시 실행해 중복 주문이 된다(plans/156 A3). 아래 두 메시지가 이 표식을 담아야 한다.
OUTCOME_UNKNOWN_MARKER = "여부 불명"


def is_outcome_unknown_message(message: str | None) -> bool:
    return bool(message) and OUTCOME_UNKNOWN_MARKER in str(message)


class BrokerRequestError(RuntimeError):
    """broker_request가 직접 만든 실패 — 메시지는 우리가 쓴 문장이라 사용자에게 그대로 보여도 된다.

    RuntimeError 하위라 기존 `except RuntimeError` 호출부와 호환된다. httpx 예외 원문은 요청 URL(쿼리스트링의
    계좌번호)을 담을 수 있어 메시지에 넣지 않고 타입명만 남긴다.
    """


class MaxRetriesExceededError(BrokerRequestError):
    """broker_request 모든 재시도 소진 시 발생."""


class AsyncRateLimiter:
    """토큰 버킷 방식 비동기 레이트 리미터 — 요청 시작 사이 최소 interval 보장."""

    def __init__(self, rate: float) -> None:
        self._interval = 1.0 / rate
        self._next_allowed: float = 0.0
        self._lock: asyncio.Lock | None = None  # 이벤트 루프 내 지연 초기화

    def _get_lock(self) -> asyncio.Lock:
        # asyncio 단일 스레드 → 경합 없이 안전한 지연 초기화
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def acquire(self) -> None:
        loop = asyncio.get_running_loop()  # get_event_loop() deprecated 대체
        async with self._get_lock():
            now = loop.time()
            wait = self._next_allowed - now
            if wait > 0:
                await asyncio.sleep(wait)
            self._next_allowed = loop.time() + self._interval


def _is_rate_limit_body(response: httpx.Response) -> bool:
    """KIS EGW00201 / 키움 return_code=5 / 토스 error.code=rate-limit-* / 메리츠 rsp_cd=EGW00200
    (전부 초당 호출 초과) 응답 감지."""
    try:
        data = response.json()
    except Exception:
        return False
    if not isinstance(data, dict):  # 배열·null·문자열 본문 — 원래 HTTP 오류를 AttributeError로 덮지 않는다
        return False
    err = data.get("error")
    return (
        data.get("msg_cd") == "EGW00201"
        or data.get("rsp_cd") == "EGW00200"
        or str(data.get("return_code")) == "5"
        or (isinstance(err, dict) and err.get("code") in {"rate-limit-exceeded", "edge-rate-limit-exceeded"})
    )


def _json_dict_or_none(response: httpx.Response) -> dict[str, Any] | None:
    try:
        data = response.json()
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _log_error_response(
    response: httpx.Response,
    path: str,
    log_prefix: str,
    check_token_expired: Callable[[dict[str, Any], int], bool],
    token_expired_exc: type[Exception],
) -> None:
    """4xx/5xx 응답을 로깅하고, 토큰 만료 응답이면 token_expired_exc를 raise한다."""
    try:
        error_body = response.json()
        if _is_rate_limit_body(response):
            # EGW00201 — 재시도 가능한 rate limit, WARNING으로 처리
            logger.warning(f"{log_prefix}_rate_limit_response", status=response.status_code, path=path)
        else:
            logger.error(f"{log_prefix}_http_error", status=response.status_code, body=error_body, path=path)
        if check_token_expired(error_body, response.status_code):
            raise token_expired_exc()
    except token_expired_exc:
        raise
    except Exception:
        logger.error(f"{log_prefix}_http_error", status=response.status_code, body=response.text, path=path)


async def broker_request(
    method: str,
    path: str,
    *,
    base_url: str,
    headers: dict[str, str],
    params: dict[str, str] | None = None,
    json: dict[str, Any] | None = None,
    retries: int = 3,
    ssl_verify: bool = True,
    semaphore: asyncio.Semaphore,
    log_prefix: str,
    check_token_expired: Callable[[dict[str, Any], int], bool],
    check_api_error: Callable[[dict[str, Any], str], None],
    token_expired_exc: type[Exception],
    post_request_delay: float = 0.05,
    retry_on_request_error: bool = True,
    response_headers: dict[str, str] | None = None,
    raise_error_body: Callable[[dict[str, Any], str, int], None] | None = None,
) -> dict[str, Any]:
    """KIS/Kiwoom/Toss 공통 HTTP 요청 함수 — 속도제한(429) 지수 백오프 + 재시도 포함.

    Args:
        check_token_expired: (data, status_code) → bool. 토큰 만료 여부 반환.
        check_api_error: (data, path) → None. API 오류 시 예외 발생.
        token_expired_exc: 토큰 만료 시 발생할 예외 클래스.
        retry_on_request_error: httpx.RequestError(타임아웃/커넥션 오류) 발생 시 재시도 여부.
            주문 접수처럼 서버가 요청을 실제로 처리했을 수 있는 뮤테이션 호출은 False로 넘겨
            응답 유실 시 동일 payload를 맹목적으로 재시도해 중복 주문이 나가는 것을 막는다
            (KIS/키움 API는 클라이언트 지정 idempotency key를 지원하지 않음). False면 HTTP 5xx도
            재시도하지 않는다(접수 후 게이트웨이 오류일 수 있음). 429/rate-limit 본문은 미접수가
            확실하므로 계속 재시도한다. 조회성 호출은 재시도해도 안전하므로 기본값 True를 유지한다.
        response_headers: 넘기면 성공 응답의 헤더(소문자 키)를 채운다 — 연속조회 여부가 본문이 아니라
            헤더에 오는 API(KIS `tr_cont`, 키움 `cont-yn`/`next-key`)용.
        raise_error_body: (data, path, status_code) → None. 오류 사유를 HTTP 상태가 아니라 본문 코드로만 주는
            API(메리츠는 입력 오류·거부까지 전부 HTTP 500)용 — rate-limit이 아닌 4xx/5xx의 JSON 본문을 넘기면
            확정 오류 예외를 raise한다. 그대로 두면 5xx 재시도가 거부된 요청을 반복하고, 주문은 "처리 여부
            불명"으로 잘못 분류된다. 반환하면(본문에 코드가 없음) 기존 상태 코드 처리로 넘어간다.
    """
    client = _get_client(ssl_verify)
    async with semaphore:
        for attempt in range(retries):
            try:
                response = await client.request(
                    method,
                    f"{base_url}{path}",
                    headers=headers,
                    params=params,
                    json=json,
                )
                if response.status_code >= 400:
                    _log_error_response(response, path, log_prefix, check_token_expired, token_expired_exc)
                    if raise_error_body is not None and not _is_rate_limit_body(response):
                        error_body = _json_dict_or_none(response)
                        if error_body is not None:
                            raise_error_body(error_body, path, response.status_code)
                    response.raise_for_status()
                data = response.json()
                check_api_error(data, path)
                if response_headers is not None:
                    response_headers.update({k.lower(): v for k, v in response.headers.items()})
                await asyncio.sleep(post_request_delay)
                return data

            except httpx.HTTPStatusError as e:
                is_api_rate_limit = _is_rate_limit_body(e.response)
                if e.response.status_code == 429 or is_api_rate_limit:
                    if attempt >= retries - 1:
                        raise MaxRetriesExceededError(f"{log_prefix} API 속도 제한 초과 (재시도 {retries}회)") from e
                    # 기저 2s 추가 — KIS rate limit 윈도우 확실히 벗어나도록
                    wait = 2.0 + (2**attempt) + (random.uniform(0, 1) if is_api_rate_limit else 0)  # nosec B311 — jitter용, 보안 목적 아님
                    label = "api_rate_limit" if is_api_rate_limit else "rate_limit"
                    logger.warning(f"{log_prefix}_{label}", attempt=attempt, wait=round(wait, 2), path=path)
                    await asyncio.sleep(wait)
                elif 400 <= e.response.status_code < 500:
                    raise
                elif not retry_on_request_error:
                    # 5xx(502/504 등)는 브로커가 이미 접수한 뒤 게이트웨이에서 날 수도 있다 — 뮤테이션은
                    # 재전송하면 중복 주문이 되므로 전송 오류와 똑같이 "처리 여부 불명"으로 즉시 실패시킨다.
                    raise BrokerRequestError(
                        f"{log_prefix} API 서버 오류 {e.response.status_code}"
                        f"(재시도 비활성화 — 실제 접수 {OUTCOME_UNKNOWN_MARKER})"
                    ) from e
                elif attempt < retries - 1:
                    await asyncio.sleep(1 + random.uniform(0, 0.5))  # nosec B311 — jitter용, 보안 목적 아님
                else:
                    raise
            except httpx.RequestError as e:
                if not retry_on_request_error:
                    raise BrokerRequestError(
                        f"{log_prefix} API 요청 실패"
                        f"(재시도 비활성화 — 응답 유실 시 실제 처리 {OUTCOME_UNKNOWN_MARKER}): "
                        f"{type(e).__name__}"
                    ) from e
                if attempt < retries - 1:
                    await asyncio.sleep(1)
                else:
                    raise BrokerRequestError(f"{log_prefix} API 요청 실패: {type(e).__name__}") from e

    raise MaxRetriesExceededError(f"{log_prefix} API 최대 재시도 초과")
