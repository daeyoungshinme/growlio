"""로그 이벤트에서 시크릿 패턴을 마스킹하는 structlog 프로세서.

structlog.configure()를 한 번도 호출하지 않으면 structlog는 지연 기본 프로세서
체인(merge_contextvars, add_log_level, StackInfoRenderer, set_exc_info, TimeStamper,
ConsoleRenderer)을 그대로 사용한다. `configure_logging()`은 그 체인을 그대로 가져와
렌더러 바로 앞에 redact 프로세서만 끼워 넣어 기존 로그 포맷을 그대로 유지한다.
"""

import logging
import re
import sys

import structlog

_SECRET_PATTERN = re.compile(
    r"(appkey|appsecret|secretkey|access_token|refresh_token|Bearer|password|Authorization"
    r"|api_key|apikey|dart_api_key|encryption_key|jwt_secret|supabase_key|database_url"
    # KIS 잔고·주문 GET은 계좌번호를 쿼리스트링(CANO·ACNT_PRDT_CD)에 싣는다 — httpx 오류 문자열(요청 URL)에
    # 그대로 남아 로그로 샌다(plans/156 A4)
    r"|CANO|ACNT_PRDT_CD|account_no|acnt_no)"
    # "Authorization: Bearer <토큰>"은 "Bearer"만 값으로 잡혀 토큰이 남았다 — Bearer 접두를 건너뛴다
    r"[=:\s\"']+(?:Bearer\s+)?[A-Za-z0-9+/=_\-\.]{4,}",
    re.IGNORECASE,
)


def redact_secrets(text: str) -> str:
    return _SECRET_PATTERN.sub(r"\1=[REDACTED]", text)


# 이메일 링크 토큰은 경로에 실린다(`/rebalancing/plan-actions/{token}`). DB엔 해시만 있어 로그·Sentry의 원문이
# 유일한 평문 사본이 된다 — 읽을 수 있으면 매도 leg 승인(실주문)까지 가능하다(plans/159 A1)
_PATH_TOKEN_PATTERN = re.compile(r"(/plan-actions/)[^/?#]+")
# 같은 토큰이 메일 링크의 프론트 페이지 URL(`/rebalancing/plan-confirm?token=`)에도 실린다 — 브라우저가 이 URL을
# API 요청의 Referer로 보낸다(plans/160 A3)
_QUERY_TOKEN_PATTERN = re.compile(r"([?&]token=)[^&#\s]+")


def redact_url_path(path: str) -> str:
    """요청 경로·URL에서 링크 토큰 구간(경로 세그먼트·`token=` 쿼리)을 `{token}`으로 바꾼다."""
    return _QUERY_TOKEN_PATTERN.sub(r"\1{token}", _PATH_TOKEN_PATTERN.sub(r"\1{token}", path))


SYNC_ERROR_MESSAGE_MAX_LENGTH = 200


def _redact_truncate(text: str) -> str:
    return redact_secrets(text)[:SYNC_ERROR_MESSAGE_MAX_LENGTH]


def format_sync_error(error: BaseException | str) -> str:
    """계좌 동기화 실패 사유를 사용자에게 노출 가능한 형태로 가공한다 (비밀정보 redact + 길이 제한).

    예외 객체는 `public_error_message`를 거친다 — provider가 매핑하지 않은 SQLAlchemy·httpx 예외 원문(SQL·요청
    URL)이 `last_sync_error`와 동기화 상태 응답으로 나가지 않게(plans/156 A5). 이미 그렇게 만든 문자열도 받는다."""
    if isinstance(error, BaseException):
        return public_error_message(error)
    return _redact_truncate(error)


def public_error_message(error: BaseException) -> str:
    """응답·DB·알림에 남길 예외 사유 — 우리가 쓴 메시지만 노출하고 나머지는 타입명으로 대체한다.

    SQLAlchemy 오류 문자열에는 SQL과 바인드 파라미터(토큰 등)가, httpx 오류에는 쿼리스트링(계좌번호)이 담긴
    URL이 들어 있어 `str(e)`를 그대로 내보내면 안 된다. 원문은 로그(redact 적용)에만 남긴다.
    """
    from fastapi import HTTPException
    from pydantic import ValidationError as PydanticValidationError

    from app.exceptions import AppError, BalancePaginationError, BrokerOrderRejectedError, SyncError
    from app.kis.client import KisApiError
    from app.kiwoom.client import KiwoomApiError, KiwoomTokenIssueError
    from app.meritz.client import MeritzApiError
    from app.providers.http_client import BrokerRequestError
    from app.utils.circuit_breaker import CircuitOpenError

    if isinstance(error, HTTPException):
        return _redact_truncate(str(error.detail))
    if isinstance(error, PydanticValidationError):
        # ValueError 하위 클래스지만 메시지에 검증 대상 입력값(브로커 응답 등)이 그대로 담긴다
        return f"내부 오류가 발생했습니다({type(error).__name__})"
    if isinstance(
        error,
        AppError
        | SyncError
        | BalancePaginationError
        | BrokerOrderRejectedError
        | BrokerRequestError
        | KisApiError
        | KiwoomApiError
        | KiwoomTokenIssueError
        | MeritzApiError
        | CircuitOpenError
        | ValueError,
    ):
        return _redact_truncate(str(error))
    return f"내부 오류가 발생했습니다({type(error).__name__})"


# dict 키 이름만으로 값을 통째로 가린다 — 브로커 응답 본문(body=error_body, response=data)처럼
# 구조화된 값은 "키=값" 문자열 패턴이 없어 _SECRET_PATTERN에 걸리지 않는다.
_SENSITIVE_KEY_PATTERN = re.compile(r"token|secret|appkey|app_key|password|authorization|api_key", re.IGNORECASE)
_MAX_REDACT_DEPTH = 6


def _redact_value(value, depth: int = 0):
    if isinstance(value, str):
        return redact_secrets(value)
    if depth >= _MAX_REDACT_DEPTH:
        return value
    if isinstance(value, dict):
        return {
            k: "[REDACTED]" if isinstance(k, str) and _SENSITIVE_KEY_PATTERN.search(k) else _redact_value(v, depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(v, depth + 1) for v in value]
    if isinstance(value, tuple):
        # namedtuple 등 서브클래스는 생성자 시그니처가 달라 type(value)(gen)이 TypeError — 일반 tuple로 돌려준다
        return tuple(_redact_value(v, depth + 1) for v in value)
    return value


def _redact_processor(logger, method_name, event_dict):
    for key, value in event_dict.items():
        event_dict[key] = _redact_value(value)
    return event_dict


_BENIGN_YF_PATTERNS = ("No fundamentals data found for symbol", "Quote not found for symbol")


class _DropBenignYFinance404(logging.Filter):
    """yfinance가 quoteSummary 404(상장폐지·OTC·비미국·일부 ETF 심볼에서 `.info`/`.calendar`
    조회 시 정상 발생 — "No fundamentals data found for symbol ..." / "Quote not found for symbol ...")를
    ERROR로 남기는 것을 억제한다. 배당/팩터 폴백 체인이 이미 처리하므로 순수 소음이다. 레이트리밋이나 가격
    조회(`.history()`) 404 등 다른 yfinance 로그는 통과시킨다.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not any(p in msg for p in _BENIGN_YF_PATTERNS)


def _quiet_yfinance_noise() -> None:
    yf_logger = logging.getLogger("yfinance")
    if not any(isinstance(f, _DropBenignYFinance404) for f in yf_logger.filters):
        yf_logger.addFilter(_DropBenignYFinance404())


def _with_redaction(processors: list) -> list:
    """렌더러 바로 앞에 트레이스백 문자열화 + redact를 끼운다.

    `exc_info`를 렌더러가 직접 출력하면 redact를 거치지 않아 예외 메시지의 시크릿이 그대로 남는다 —
    먼저 문자열(`exception` 키)로 만들어 redact 대상에 넣는다.
    """
    processors = [*processors[:-1], structlog.processors.format_exc_info, _redact_processor, processors[-1]]
    console_renderer = processors[-1]
    if isinstance(console_renderer, structlog.dev.ConsoleRenderer):
        console_renderer.exception_formatter = structlog.dev.plain_traceback
    return processors


def _force_utf8_output() -> None:
    """Windows에서 출력이 파이프·파일이면(dev.sh의 `| tee`) 기본 인코딩이 cp949라 `—`가 든 로그가 유실된다.

    이미 만들어진 로깅 핸들러(uvicorn·SQLAlchemy echo)도 같은 스트림 객체를 쓰므로 제자리에서 바꾼다.
    """
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if encoding != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


def configure_logging() -> None:
    """앱 로거를 최초로 사용하기 전에 호출.

    테스트(`tests/conftest.py`)는 CI Rich 렌더러 hang을 막기 위해 이미
    `structlog.configure()`를 호출해두므로, 그 경우 여기서는 아무 것도 하지 않는다
    — 무조건 재설정하면 conftest의 설정을 덮어써 hang이 재발한다.
    """
    _force_utf8_output()
    _quiet_yfinance_noise()
    if structlog.is_configured():
        return
    structlog.configure(processors=_with_redaction(list(structlog.get_config()["processors"])))
