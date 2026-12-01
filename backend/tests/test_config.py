"""app.core.config.Settings 검증 로직 테스트."""

import pytest

from app.core.config import Settings


def test_production_with_localhost_frontend_url_raises():
    with pytest.raises(ValueError, match="FRONTEND_URL"):
        Settings(app_env="production", frontend_url="http://localhost:5173")


_SUPABASE = {
    "supabase_project_url": "https://abc.supabase.co",
    "supabase_anon_key": "anon",
    "supabase_service_role_key": "service",
}


def test_production_with_https_frontend_url_succeeds():
    settings = Settings(app_env="production", frontend_url="https://growlio.vercel.app", **_SUPABASE)
    assert settings.frontend_url == "https://growlio.vercel.app"


def test_production_without_supabase_settings_raises():
    """비어 있으면 앱은 떠도 모든 요청이 401 — 기동 시점에 실패해야 한다."""
    with pytest.raises(ValueError, match="SUPABASE_SERVICE_ROLE_KEY"):
        Settings(
            app_env="production",
            frontend_url="https://growlio.vercel.app",
            **{**_SUPABASE, "supabase_service_role_key": ""},
        )


def test_development_with_localhost_frontend_url_succeeds():
    settings = Settings(app_env="development", frontend_url="http://localhost:5173")
    assert settings.frontend_url == "http://localhost:5173"


def test_actions_job_runner_needs_no_credential_key_or_supabase(monkeypatch):
    """plans/163 C — Actions 백업 알림은 자격증명을 복호화하지 않아 키를 Secrets에 두지 않는다."""
    monkeypatch.delenv("KIS_CRED_ENCRYPTION_KEY", raising=False)
    settings = Settings(
        app_env="production", job_runner="actions", frontend_url="https://growlio.vercel.app", _env_file=None
    )
    assert settings.kis_cred_encryption_key == ""


def test_actions_job_runner_still_requires_https_frontend_url():
    with pytest.raises(ValueError, match="FRONTEND_URL"):
        Settings(app_env="production", job_runner="actions", frontend_url="http://localhost:5173")


def test_web_server_still_requires_credential_key(monkeypatch):
    monkeypatch.delenv("KIS_CRED_ENCRYPTION_KEY", raising=False)
    with pytest.raises(ValueError, match="KIS_CRED_ENCRYPTION_KEY"):
        Settings(_env_file=None)
