"""Sentry `data_collection` 설정 — `main.py`의 `sentry_sdk.init`이 쓴다.

sentry-sdk 3.0에서 send_default_pii·include_local_variables가 `data_collection`으로 통합됐고 항목별 기본값이
"수집"이다. 2.x의 send_default_pii=False 의미를 항목별로 명시해 끈다. 키 이름은 SDK 메이저마다 바뀔 수 있어
`tests/test_sentry_options.py`가 SDK가 이 값을 실제로 받아들이는지 확인한다.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sentry_sdk._types import DataCollectionUserOptions

SENTRY_DATA_COLLECTION: DataCollectionUserOptions = {
    "user_info": False,
    "cookies": {"mode": "off"},
    # 요청 본문에 브로커 앱키·시크릿(계좌 연동)이 실린다
    "http_bodies": [],
    "database_query_data": False,
    # 스택 지역변수에 복호화된 브로커 자격증명이 있을 수 있다 — report_handled_failure와 같은 이유
    "stack_frame_variables": False,
    # KIS 잔고·주문 GET은 계좌번호를 쿼리스트링(CANO·ACNT_PRDT_CD)에 싣는다. 기본 denylist는 이 이름을 거르지
    # 않아 httpx breadcrumb(모든 이벤트에 붙음)·span의 URL에 그대로 남는다(plans/157 A1). 진단에 쓰는 쿼리값이 없다
    "url_query_params": {"mode": "off"},
}


def scrub_event(event: Any, _hint: Any) -> Any:
    """`before_send` — 오류 이벤트에 실린 요청 URL·트랜잭션 이름의 이메일 링크 토큰을 가린다(plans/159 A1).

    라우트 템플릿 이름이면 이미 `{token}`이지만 요청 URL(`request.url`)과 매칭 실패 시 이름은 원문 경로다.
    """
    from app.core.logging import redact_url_path

    request = event.get("request")
    if isinstance(request, dict):
        if isinstance(request.get("url"), str):
            request["url"] = redact_url_path(request["url"])
        # 메일 링크 페이지(`plan-confirm?token=`)에서 부른 API 요청은 Referer에 토큰이 실린다(plans/160 A3)
        headers = request.get("headers")
        if isinstance(headers, dict):
            for key, value in headers.items():
                if isinstance(value, str):
                    headers[key] = redact_url_path(value)
    if isinstance(event.get("transaction"), str):
        event["transaction"] = redact_url_path(event["transaction"])
    return event


def scrub_span(span: Any, _hint: Any) -> Any:
    """`before_send_span` — sentry-sdk 3.0은 트랜잭션 대신 span을 따로 보낸다. 이름과 문자열 속성(`url.full`·
    `url.path` 등)의 링크 토큰을 가린다. span은 이름·속성 변경만 반영된다. 헤더 속성
    (`http.request.header.referer`)은 `[값]` 리스트로 실린다(plans/160 A3)."""
    from app.core.logging import redact_url_path

    if isinstance(span.get("name"), str):
        span["name"] = redact_url_path(span["name"])
    attributes = span.get("attributes")
    if isinstance(attributes, dict):
        for key, value in attributes.items():
            if isinstance(value, str):
                attributes[key] = redact_url_path(value)
            elif isinstance(value, list):
                attributes[key] = [redact_url_path(v) if isinstance(v, str) else v for v in value]
    return span
