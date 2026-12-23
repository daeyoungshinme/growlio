import re
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).parent.parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(_ENV_FILE), extra="ignore")

    app_env: str = "development"
    database_url: str = Field("postgresql+asyncpg://postgres:postgres@localhost:5432/growlio", repr=False)

    kis_cred_encryption_key: str = Field("", repr=False)  # 32-byte hex (64자), AES-256 암호화 키

    # "actions"면 GitHub Actions 백업 알림 실행(`app/jobs/cli.py`, plans/163 C) — 주문·브로커 조회를 하지 않으므로
    # 자격증명 키와 Supabase 인증 값 없이도 뜬다. 웹 서버(Render)에는 설정하지 않는다.
    job_runner: str = ""

    # 이 서버가 돌릴 스케줄러 잡(`scheduler.init_scheduler`). all=운영. broker=운영 DB를 같이 쓰는 로컬 PC 서버 —
    # 운영이 부르지 못하는 키움의 실행·동기화 잡만(알림·리포트까지 돌면 선점 키의 환경 접두사가 달라 중복 발송된다).
    # off=스케줄러를 띄우지 않는다
    scheduler_scope: Literal["all", "broker", "off"] = "all"

    allowed_origins: str = "http://localhost:5173"

    # Supabase
    supabase_project_url: str = ""
    supabase_anon_key: str = Field("", repr=False)
    supabase_service_role_key: str = Field("", repr=False)

    # 외부 API 동시 호출 제한 및 캐시 설정
    api_semaphore_limit: int = 5
    cache_ttl_seconds: int = 3600
    usd_krw_fallback_rate: float = 1300.0
    kis_rate_per_second: float = 0.9  # KIS 1s 제한 대비 11% 버퍼
    # 키움은 등록한 IP에서만 호출된다(8050). 운영(Render)은 false — 같은 DB를 쓰는 로컬 PC가 동기화·주문한다.
    # 비워 두면 APP_ENV로 정한다(`kiwoom_api_enabled`) — Render 대시보드에 변수가 빠져도 운영은 키움을 부르지 않는다
    kiwoom_sync_enabled: bool | None = None
    kiwoom_semaphore_limit: int = 5
    kiwoom_default_retries: int = 3
    kiwoom_rate_per_second: float = 4.0  # 관측된 유량=5/s(ust21070) 대비 20% 버퍼
    toss_semaphore_limit: int = 5
    toss_default_retries: int = 3
    toss_rate_per_second: float = 1.0  # 토스 ACCOUNT group 1req/s 제한에 맞춤(가장 엄격한 그룹 기준)
    meritz_semaphore_limit: int = 3
    meritz_default_retries: int = 3
    # 메리츠는 제한 수치를 공개하지 않는다 — 실측(plans/166 배치 0) 4/s 무오류, 간격 없는 연속 호출은 EGW00200
    meritz_rate_per_second: float = 3.0
    # 메리츠 필수 헤더 mac_address — 서버엔 의미 있는 MAC이 없고 값 검증도 하지 않는다(실측). 고정 더미값
    meritz_mac_address: str = "0A1B2C3D4E5F"

    # Circuit breaker 공통 임계값
    cb_default_fail_max: int = 5  # 실패 횟수 임계값 (기본)
    cb_default_reset_timeout: float = 60.0  # 복구 대기(초) (기본)
    cb_ext_fail_max: int = 5  # 외부 API (Naver, FDR, Yahoo) 실패 임계값
    cb_ext_reset_timeout: float = 120.0  # 외부 API 복구 대기(초)
    cb_fred_fail_max: int = 4  # FRED API 실패 임계값
    cb_fred_reset_timeout: float = 300.0  # FRED API 복구 대기(초)

    # AUTO 리밸런싱(대기 플랜 생성) 1건 주문당 최대 거래대금 — 초과분은 매수/매도 수량을 이 한도 이내로
    # 축소한다(0으로 줄어들면 해당 주문은 건너뜀). 계산 버그로 인한 과다 주문을 막는 안전장치.
    auto_rebalancing_max_order_value_krw: float = 50_000_000.0

    migration_database_url: str = Field("", repr=False)  # Alembic 전용 Direct connection (비워두면 DATABASE_URL 사용)

    # DB 커넥션 풀 설정 — 과거 PgBouncer session mode(포트 5432, 프로젝트 전체 15 상한) 기준으로
    # 총합 7(pool_size+max_overflow)로 여유를 뒀던 값. 현재 운영은 transaction pooler(6543)를
    # 쓰지만, 요청 핸들러가 느린 브로커 HTTP 호출 동안 커넥션을 오래 붙잡으면 이 작은 풀도
    # 쉽게 고갈될 수 있어(2026-09 QueuePool timeout 인시던트) 값 자체는 유지 — 세션 스코프를
    # 좁히는 게 우선 대응, 상향은 Supabase 대시보드에서 실제 상한 확인 후 별도 검토.
    database_pool_size: int = 5
    database_max_overflow: int = 2
    database_pool_timeout: int = 30
    slow_query_ms: int = 200  # 이 임계값(ms) 초과 쿼리는 경고 로그 출력

    dart_api_key: str = Field("", repr=False)  # .env의 DART_API_KEY로 설정 (opendart.fss.or.kr)

    fred_api_key: str = Field("", repr=False)  # fred.stlouisfed.org — 미국 경제지표 (무료 API 키)

    # 이메일 알림 (Resend HTTP API)
    resend_api_key: str = Field("", repr=False)
    email_from: str = "growlio@example.com"
    email_timeout: int = 10  # 이메일 API 요청 타임아웃(초)

    frontend_url: str = "http://localhost:5173"

    # Sentry 에러 추적 (비어 있으면 비활성화)
    sentry_dsn: str = Field("", repr=False)
    # release 태그 — CI/CD에서 git SHA 등으로 주입. 비어 있으면 미설정.
    # Render는 SENTRY_RELEASE를 채우지 않으므로 Render가 자동 주입하는 RENDER_GIT_COMMIT으로 폴백한다(plans/95 D)
    sentry_release: str = Field(default="", validation_alias=AliasChoices("SENTRY_RELEASE", "RENDER_GIT_COMMIT"))

    # Prometheus /metrics 엔드포인트 보호 토큰 (비어 있으면 개발 환경만 인증 없음 — 운영은 403)
    metrics_token: str = Field("", repr=False)

    # FCM 푸시 알림 — 서비스 계정 JSON 전체 문자열 (비어 있으면 푸시 비활성화)
    firebase_credentials_json: str = Field("", repr=False)

    @property
    def allowed_origins_list(self) -> list[str]:
        origins = [o.strip() for o in self.allowed_origins.split(",")]
        if self.app_env == "production":
            for o in origins:
                if not o.startswith("https://"):
                    raise ValueError(f"CORS origin must use HTTPS in production: {o}")
        return origins

    @property
    def kiwoom_api_enabled(self) -> bool:
        """이 서버가 키움 API를 부르는지 — `KIWOOM_SYNC_ENABLED`가 있으면 그 값, 없으면 운영만 끈다(plans/252).

        2026-12-23 운영 DB에서 로컬 서버가 동기화에 성공한 같은 초에 다른 IP의 8050 실패가 기록됐다 — render.yaml의
        `false`가 운영에 적용되지 않은 채 운영이 키움을 부르고 있었다.
        """
        if self.kiwoom_sync_enabled is not None:
            return self.kiwoom_sync_enabled
        return self.app_env != "production"

    @model_validator(mode="after")
    def _validate_secrets(self) -> "Settings":
        if self.job_runner == "actions":
            # 백업 알림 실행은 자격증명을 복호화하지 않는다 — 키를 Actions Secrets에 두지 않기 위함.
            # 링크가 담긴 메일을 보내므로 FRONTEND_URL만 요구한다.
            if self.app_env == "production" and not self.frontend_url.startswith("https://"):
                raise ValueError("FRONTEND_URL must be the production HTTPS frontend URL for JOB_RUNNER=actions")
            return self
        if not re.fullmatch(r"[0-9a-fA-F]{64}", self.kis_cred_encryption_key):
            raise ValueError("KIS_CRED_ENCRYPTION_KEY must be exactly 64 hex characters")
        if all(c == "0" for c in self.kis_cred_encryption_key):
            raise ValueError(
                "KIS_CRED_ENCRYPTION_KEY must not be all zeros — "
                'generate with: python3 -c "import secrets; print(secrets.token_hex(32))"'
            )
        if self.app_env == "production" and not self.frontend_url.startswith("https://"):
            raise ValueError(
                "FRONTEND_URL must be set to the production HTTPS frontend URL when "
                "APP_ENV=production (e.g. https://your-app.vercel.app) — used for email action links"
            )
        if self.app_env == "production":
            # 비어 있으면 앱은 뜨지만 JWKS URL이 "/auth/v1/..."가 되어 모든 요청이 401 — 기동 시점에 실패시킨다
            missing = [
                name
                for name, value in (
                    ("SUPABASE_PROJECT_URL", self.supabase_project_url),
                    ("SUPABASE_ANON_KEY", self.supabase_anon_key),
                    ("SUPABASE_SERVICE_ROLE_KEY", self.supabase_service_role_key),
                )
                if not value
            ]
            if missing:
                raise ValueError(f"{', '.join(missing)} must be set when APP_ENV=production")
        return self


settings = Settings()
