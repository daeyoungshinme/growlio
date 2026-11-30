"""이메일 링크 토큰이 요청 로그·Sentry 이벤트에 원문으로 남지 않는지 (plans/159 A1)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import sentry_sdk
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app.core.logging import redact_url_path
from app.core.sentry_options import SENTRY_DATA_COLLECTION, scrub_event, scrub_span

_TOKEN = "s3cr3t-Token_value"


def test_redact_url_path_masks_token_segment_only():
    assert redact_url_path(f"/api/v1/rebalancing/plan-actions/{_TOKEN}") == "/api/v1/rebalancing/plan-actions/{token}"
    assert (
        redact_url_path(f"https://x.test/api/v1/rebalancing/plan-actions/{_TOKEN}/sell/decision?a=1")
        == "https://x.test/api/v1/rebalancing/plan-actions/{token}/sell/decision?a=1"
    )
    # 다른 경로의 id는 그대로 — 로그로 느린 요청을 특정하는 데 쓴다
    assert redact_url_path("/api/v1/tactical/0b9f7f3e") == "/api/v1/tactical/0b9f7f3e"


def test_scrub_event_masks_request_url_and_transaction():
    event = {
        "request": {"url": f"https://api.test/api/v1/rebalancing/plan-actions/{_TOKEN}/buy/cancel"},
        "transaction": f"/api/v1/rebalancing/plan-actions/{_TOKEN}",
    }
    scrubbed = scrub_event(event, {})
    assert _TOKEN not in str(scrubbed)


def test_scrub_event_tolerates_missing_fields():
    assert scrub_event({}, {}) == {}


def test_sdk_accepts_scrub_hooks():
    client = sentry_sdk.Client(
        dsn="https://key@o0.ingest.sentry.io/0",
        data_collection=SENTRY_DATA_COLLECTION,
        before_send=scrub_event,
        before_send_span=scrub_span,
    )
    assert client.options["before_send"] is scrub_event
    assert client.options["before_send_span"] is scrub_span


def test_scrub_span_masks_name_and_string_attributes():
    span = {
        "name": f"GET /api/v1/rebalancing/plan-actions/{_TOKEN}",
        "attributes": {"url.full": f"https://api.test/api/v1/rebalancing/plan-actions/{_TOKEN}", "http.status": 200},
    }
    scrubbed = scrub_span(span, {})
    assert _TOKEN not in str(scrubbed)
    assert scrubbed["attributes"]["http.status"] == 200


def test_http_request_log_omits_plan_action_token():
    from tests.test_rebalancing_plan_api import _make_mock_db, _setup_public_app, _teardown_app

    db = _make_mock_db()
    with patch("app.api.v1.rebalancing_plan_public.get_plan_leg_by_token", new=AsyncMock(return_value=None)):
        app = _setup_public_app(db)
        try:
            with TestClient(app) as client, capture_logs() as logs:
                resp = client.get(f"/api/v1/rebalancing/plan-actions/{_TOKEN}")
        finally:
            _teardown_app()
    assert resp.status_code == 200
    (event,) = [e for e in logs if e["event"] == "http_request"]
    assert event["path"] == "/api/v1/rebalancing/plan-actions/{token}"
    assert _TOKEN not in str(logs)


def test_redact_url_path_masks_token_query():
    """메일 링크 페이지 URL(`plan-confirm?token=`)이 Referer로 실린다 (plans/160 A3)."""
    assert (
        redact_url_path(f"https://app.test/rebalancing/plan-confirm?token={_TOKEN}&x=1")
        == "https://app.test/rebalancing/plan-confirm?token={token}&x=1"
    )
    assert redact_url_path("/x?mytoken=abc") == "/x?mytoken=abc"


def test_scrub_event_masks_referer_header():
    event = {
        "request": {
            "url": "https://api.test/api/v1/rebalancing/plan-actions/{token}",
            "headers": {"Referer": f"https://app.test/rebalancing/plan-confirm?token={_TOKEN}", "X-N": 1},
        }
    }
    scrubbed = scrub_event(event, {})
    assert _TOKEN not in str(scrubbed)
    assert scrubbed["request"]["headers"]["X-N"] == 1


def test_scrub_span_masks_list_attributes():
    """sentry-sdk 3.0 ASGI는 헤더 속성을 `[값]` 리스트로 싣는다 (plans/160 A3)."""
    span = {
        "name": "GET /api/v1/rebalancing/plan-actions/{token}",
        "attributes": {"http.request.header.referer": [f"https://app.test/rebalancing/plan-confirm?token={_TOKEN}"]},
    }
    scrubbed = scrub_span(span, {})
    assert _TOKEN not in str(scrubbed)
    assert isinstance(scrubbed["attributes"]["http.request.header.referer"], list)


def test_unhandled_exception_log_omits_plan_action_token():
    """전역 예외 핸들러 로그도 경로를 가린다 (plans/160 A2)."""
    from tests.test_rebalancing_plan_api import _make_mock_db, _setup_public_app, _teardown_app

    db = _make_mock_db()
    with patch(
        "app.api.v1.rebalancing_plan_public.get_plan_leg_by_token",
        new=AsyncMock(side_effect=RuntimeError("boom")),
    ):
        app = _setup_public_app(db)
        try:
            with TestClient(app, raise_server_exceptions=False) as client, capture_logs() as logs:
                resp = client.get(f"/api/v1/rebalancing/plan-actions/{_TOKEN}")
        finally:
            _teardown_app()
    assert resp.status_code == 500
    (event,) = [e for e in logs if e["event"] == "unhandled_exception"]
    assert event["path"] == "/api/v1/rebalancing/plan-actions/{token}"
    assert _TOKEN not in str(logs)


def test_dockerfile_disables_uvicorn_access_log():
    """uvicorn 접속 로그는 structlog 마스킹을 거치지 않는다 — 운영 이미지는 끈다 (plans/160 A1)."""
    from pathlib import Path

    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(encoding="utf-8")
    (cmd,) = [line for line in dockerfile.splitlines() if line.startswith("CMD ")]
    assert "--no-access-log" in cmd
