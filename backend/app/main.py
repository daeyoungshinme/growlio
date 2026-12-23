import hmac
import math
import time
import uuid
from contextlib import asynccontextmanager

import sentry_sdk
import structlog
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import Response

from app.api.v1.router import router
from app.core.cache_store import close_cache_store
from app.core.config import settings
from app.core.database import get_db
from app.core.logging import configure_logging, redact_secrets, redact_url_path
from app.core.request_metrics import reset_request_metrics, start_request_metrics
from app.core.sentry_options import SENTRY_DATA_COLLECTION, scrub_event, scrub_span
from app.exceptions import (
    AppError,
    ProviderApiError,
    ProviderCredentialError,
    ProviderNetworkError,
    ProviderTokenError,
)
from app.kis.client import KisApiError
from app.limiter import limiter
from app.providers.http_client import close_http_client
from app.scheduler import init_scheduler, scheduler
from app.utils.circuit_breaker import CircuitOpenError
from app.utils.metrics import http_request_duration

configure_logging()
logger = structlog.get_logger()

if settings.sentry_dsn:
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.app_env,
        release=settings.sentry_release or None,
        traces_sample_rate=0.1,
        data_collection=SENTRY_DATA_COLLECTION,  # 항목별 수집 끄기 — core/sentry_options.py
        before_send=scrub_event,  # 경로의 이메일 링크 토큰 — core/sentry_options.py
        before_send_span=scrub_span,
    )
    logger.info(
        "sentry_initialized",
        env=settings.app_env,
        release=settings.sentry_release or "unset",
    )


# 기동 완료 시각과 첫 API 요청 기록 여부 — 슬립에서 깨어난 뒤 첫 화면이 얼마나 걸렸는지 본다(plans/213 배치 0)
_ready_at: float | None = None
_first_api_request_logged = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.app_env == "production" and not settings.metrics_token:
        logger.warning("metrics_token_unset", message="/metrics 엔드포인트가 차단됩니다. METRICS_TOKEN을 설정하세요.")

    init_scheduler()
    global _ready_at
    _ready_at = time.monotonic()
    # 프로세스가 여기까지 쓴 CPU — 대부분 import 비용이다. 0.1 CPU 콜드 스타트에서 바이트코드 컴파일 여부가
    # 여기 드러난다(plans/213 A1)
    logger.info(
        "app_started",
        env=settings.app_env,
        scheduler_scope=settings.scheduler_scope,
        kiwoom_api_enabled=settings.kiwoom_api_enabled,
        startup_cpu_ms=round(time.process_time() * 1000),
    )
    yield
    # SCHEDULER_SCOPE=off면 시작하지 않았다 — 그대로 shutdown하면 SchedulerNotRunningError로 종료가 깨진다
    if scheduler.running:
        scheduler.shutdown()
    await close_http_client()
    await close_cache_store()
    logger.info("app_stopped")


app = FastAPI(
    title="Growlio — 자산관리 + 적립식 자동매매",
    version="1.0.0",
    lifespan=lifespan,
    # 개발 환경에서만 API 문서 노출 — docs_url만 끄면 /redoc·/openapi.json은 운영에서도 열려 있었다
    docs_url="/docs" if settings.app_env == "development" else None,
    redoc_url="/redoc" if settings.app_env == "development" else None,
    openapi_url="/openapi.json" if settings.app_env == "development" else None,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]  # slowapi handler signature
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)
# 기본 압축 레벨 9는 0.1 CPU에서 큰 응답(overview·백테스트)마다 비싸다 —
# 5면 크기는 거의 같고 CPU는 훨씬 적다(plans/125 B6)
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)

app.include_router(router)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = request_id
    # 서비스 단계 로그(`*_timing`)를 같은 요청의 http_request 줄과 이어 보려고 묶는다
    # — 요청마다 별도 task 컨텍스트라 다음 요청으로 새지 않는다
    structlog.contextvars.bind_contextvars(request_id=request_id)
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self' https://*.supabase.co wss://*.supabase.co; "
        "object-src 'none'; "
        "frame-ancestors 'none';"
    )
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


def _route_label(request: Request) -> str:
    """매칭된 라우트 템플릿('/api/v1/dashboard/action-items', '/api/v1/tactical/{portfolio_id}')을 레이블로.

    경로 앞 4세그먼트로 자르면 같은 라우터의 엔드포인트(dashboard vs action-items)가 한 레이블로
    합쳐져 느린 엔드포인트를 특정할 수 없었다. 매칭 실패(404 등)는 카디널리티 폭증을 막기 위해 한 값으로 묶는다.
    """
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.monotonic()
    metrics, token = start_request_metrics()
    try:
        response = await call_next(request)
    finally:
        reset_request_metrics(token)
    elapsed = time.monotonic() - start
    duration_ms = round(elapsed * 1000)
    request_id = getattr(request.state, "request_id", "-")
    status_class = f"{response.status_code // 100}xx"
    logger.info(
        "http_request",
        method=request.method,
        path=redact_url_path(request.url.path),
        status=response.status_code,
        duration_ms=duration_ms,
        db_queries=metrics.db_queries,
        db_ms=round(metrics.db_ms),
        request_id=request_id,
    )
    _log_first_api_request(request, duration_ms)
    http_request_duration.labels(
        method=request.method,
        path_prefix=_route_label(request),
        status_class=status_class,
    ).observe(elapsed)
    return response


def _log_first_api_request(request: Request, duration_ms: int) -> None:
    """기동 뒤 첫 `/api/` 요청 한 번만 — 헬스체크(`/health`)는 사용자가 기다린 시간이 아니라 뺀다."""
    global _first_api_request_logged
    if _first_api_request_logged or _ready_at is None or not request.url.path.startswith("/api/"):
        return
    _first_api_request_logged = True
    logger.info(
        "cold_start_first_request",
        path=redact_url_path(request.url.path),
        since_ready_ms=round((time.monotonic() - _ready_at) * 1000),
        duration_ms=duration_ms,
    )


def _json_safe(value: object) -> object:
    """NaN/Infinity를 None으로 — JSON 응답 직렬화가 ValueError를 내지 않게."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(v) for v in value]
    return value


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # 기본 핸들러는 오류의 `input`을 그대로 되돌려, 본문에 NaN이 있으면 422 대신 직렬화 실패 500이 났다
    return JSONResponse(status_code=422, content={"detail": _json_safe(jsonable_encoder(exc.errors()))})


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    content: dict[str, str] = {"detail": exc.detail}
    if exc.code:
        content["code"] = exc.code
    return JSONResponse(status_code=exc.status_code, content=content)


@app.exception_handler(ProviderCredentialError)
async def provider_credential_error_handler(request: Request, exc: ProviderCredentialError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ProviderTokenError)
async def provider_token_error_handler(request: Request, exc: ProviderTokenError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ProviderApiError)
async def provider_api_error_handler(request: Request, exc: ProviderApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.http_status, content={"detail": exc.detail})


@app.exception_handler(ProviderNetworkError)
async def provider_network_error_handler(request: Request, exc: ProviderNetworkError) -> JSONResponse:
    return JSONResponse(status_code=504, content={"detail": str(exc)})


@app.exception_handler(CircuitOpenError)
async def circuit_open_error_handler(request: Request, exc: CircuitOpenError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(KisApiError)
async def kis_api_error_handler(request: Request, exc: KisApiError) -> JSONResponse:
    logger.warning(
        "kis_api_error_unhandled",
        path=redact_url_path(request.url.path),
        rt_cd=exc.rt_cd,
        msg=exc.msg,
    )
    return JSONResponse(
        status_code=502,
        content={"detail": f"KIS API 오류가 발생했습니다 (코드: {exc.rt_cd}). 잠시 후 다시 시도해주세요."},
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, StarletteHTTPException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    logger.error(
        "unhandled_exception",
        path=redact_url_path(request.url.path),
        error=redact_secrets(str(exc)),
        exc_info=True,
    )
    return JSONResponse(status_code=500, content={"detail": "서버 오류가 발생했습니다."})


@app.get("/health")
@limiter.exempt  # Render 헬스체크·외부 핑 경로 — 기본 한도(120/min)에 걸리면 인스턴스가 unhealthy로 보인다
async def health():
    db_ok = False
    try:
        async for db in get_db():
            await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as e:
        logger.error("health_check_db_failed", error=str(e))

    if db_ok:
        return {"status": "ok"}
    return JSONResponse(status_code=503, content={"status": "unavailable"})


@app.get("/metrics", include_in_schema=False)
async def metrics_endpoint(request: Request) -> Response:
    if settings.metrics_token:
        auth = request.headers.get("Authorization", "")
        provided = auth.removeprefix("Bearer ").strip() if auth else ""
        if not hmac.compare_digest(provided, settings.metrics_token):
            return JSONResponse(status_code=403, content={"detail": "Forbidden"})
    elif settings.app_env == "production":
        # 프로덕션에서 metrics_token 미설정 시 항상 차단
        return JSONResponse(status_code=403, content={"detail": "Forbidden"})
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
