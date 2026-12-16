"""공통 테스트 픽스처."""

import socket
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
import structlog
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import engine

# 실제 DB 접속 차단 가드 — 각 모듈이 AsyncSessionLocal을 import 시점에 바인딩하므로 patch를 빠뜨린 테스트는
# 로컬 .env의 DB(개발자에 따라 Supabase 운영 풀러)에 그대로 붙는다(계획 40 N3-b). 엔진 레벨에서 막는다.
# 잡 루프는 유저별 except Exception으로 예외를 삼키므로, 시도를 기록해 두고 테스트 종료 시 실패시킨다.
_real_db_connect_attempts: list[str] = []


@event.listens_for(engine.sync_engine, "do_connect")
def _block_real_db_connect(dialect, conn_rec, cargs, cparams):
    _real_db_connect_attempts.append("do_connect")
    raise RuntimeError("테스트가 실제 DB에 접속하려 함 — 해당 모듈의 AsyncSessionLocal을 patch하세요")


@pytest.fixture(autouse=True)
def _fail_on_real_db_connect():
    _real_db_connect_attempts.clear()
    yield
    if _real_db_connect_attempts:
        _real_db_connect_attempts.clear()
        pytest.fail("테스트가 실제 DB에 접속을 시도함 — 해당 모듈의 AsyncSessionLocal을 patch하세요")


# 외부 네트워크 차단 가드 — DB 가드와 같은 방식. DNS 조회 단계에서 막으므로 asyncio(ProactorEventLoop의 ConnectEx)
# 경로까지 걸린다. pytest-socket은 소켓 생성을 막아 Windows에서 asyncio 이벤트 루프 자체가 뜨지 않아 쓰지 않는다.
# curl_cffi(yfinance)는 C 레벨 DNS라 여기 안 걸린다 — 그쪽은 mock으로 막아야 한다.
_LOCAL_HOSTS = {None, "", "localhost", "127.0.0.1", "::1", "testserver", "test"}
_real_getaddrinfo = socket.getaddrinfo
_real_network_attempts: list[str] = []


def _guarded_getaddrinfo(host, *args, **kwargs):
    if host in _LOCAL_HOSTS:
        return _real_getaddrinfo(host, *args, **kwargs)
    _real_network_attempts.append(str(host))
    raise OSError(f"테스트가 외부 네트워크에 접속하려 함: {host} — 해당 호출을 mock해야 한다")


socket.getaddrinfo = _guarded_getaddrinfo


@pytest.fixture(autouse=True)
def _fail_on_real_network(monkeypatch):
    # 로컬 .env의 실제 FRED 키로 호출하지 않는다 — 키 없는 CI와 같은 동작(시장 신호 STALE)으로 맞춘다
    monkeypatch.setattr(settings, "fred_api_key", "")
    # 운영 DB를 가리키는 로컬 .env는 SCHEDULER_SCOPE=broker를 둔다(plans/181) — 테스트는 CI와 같은 기본값(all)
    monkeypatch.setattr(settings, "scheduler_scope", "all")
    _real_network_attempts.clear()
    yield
    if _real_network_attempts:
        hosts = sorted(set(_real_network_attempts))
        _real_network_attempts.clear()
        pytest.fail(f"테스트가 외부 네트워크 접속을 시도함: {hosts} — 해당 호출을 mock해야 한다")


# GitHub Actions는 TTY가 감지되어 structlog가 Rich 렌더러를 기본 활성화함.
# 복잡한 traceback(JWT 오류 체인 등)을 Rich가 렌더링하면 30초+ hang → timeout.
# plain_traceback으로 교체해 모든 테스트에서 이 hang을 방지.
structlog.configure(
    processors=[
        structlog.dev.ConsoleRenderer(
            exception_formatter=structlog.dev.plain_traceback,
        )
    ],
    logger_factory=structlog.PrintLoggerFactory(),
)

# ── 테스트용 설정 오버라이드 ─────────────────────────────────


@pytest.fixture(autouse=True)
def override_settings(monkeypatch):
    """테스트 중 실제 환경 변수 없이 동작하도록 설정 오버라이드."""
    monkeypatch.setenv("KIS_CRED_ENCRYPTION_KEY", "a" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/test")
    monkeypatch.setenv("DART_API_KEY", "test-dart-key")
    from app.core.config import settings as _settings

    monkeypatch.setattr(_settings, "app_env", "test")


@pytest.fixture(autouse=True)
def reset_circuit_breakers():
    """서킷 브레이커 모듈 싱글톤을 각 테스트 전에 CLOSED로 초기화한다.

    yahoo_circuit 등은 모듈 싱글톤이라 한 테스트에서의 연속 실패가 다음 테스트로
    누적되어(OPEN 상태) 무관한 테스트가 빈 결과를 받는 오탐을 유발할 수 있다.
    """
    from app.utils import circuit_breaker as _cb

    for breaker in (
        _cb.kis_circuit,
        _cb.kiwoom_circuit,
        _cb.toss_circuit,
        _cb.meritz_circuit,
        _cb.yahoo_circuit,
        _cb.naver_circuit,
        _cb.fdr_circuit,
    ):
        breaker.record_success()  # _failures=0, _state=CLOSED로 리셋


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """slowapi 인메모리 레이트 리미터 카운터를 각 테스트 전에 초기화한다.

    레이트 리미터가 모듈 싱글톤으로 작동하므로 전체 스위트 실행 시
    카운터가 누적되어 포트폴리오 요약 등 다수 호출 테스트가 오동작한다.
    """
    from app.limiter import limiter

    limiter._storage.reset()
    return


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    """테스트가 남긴 `app.dependency_overrides`(인증·DB 대체)를 매 테스트 뒤에 비운다.

    `api_helpers.setup_app`만 쓰고 정리하지 않는 파일이 있어, 뒤 테스트가 앞 테스트의 가짜 유저·DB로
    돌아 실행 순서에 따라 결과가 달라질 수 있었다(plans/113 C2)."""
    yield
    from app.main import app

    app.dependency_overrides.clear()


# ── DB 세션 Mock ────────────────────────────────────────────


@pytest.fixture
def mock_db() -> AsyncMock:
    """AsyncSession mock."""
    session = AsyncMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=None)
    # durable_state.get_durable()가 호출하는 session.get() 기본값 — 저장된 값 없음(캐시 미스)
    session.get = AsyncMock(return_value=None)

    # execute 결과: scalars().all() 체이닝 지원
    execute_result = MagicMock()
    execute_result.scalars.return_value.all.return_value = []
    execute_result.scalar_one.return_value = MagicMock()
    execute_result.scalar_one_or_none.return_value = None
    execute_result.all.return_value = []
    session.execute = AsyncMock(return_value=execute_result)

    session.add = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    return session


# ── Cache Mock ──────────────────────────────────────────────


@pytest.fixture
def mock_cache() -> AsyncMock:
    cache = AsyncMock()
    cache.get = AsyncMock(return_value=None)
    cache.set = AsyncMock()
    cache.setex = AsyncMock()
    return cache


# ── 모델 팩토리 ─────────────────────────────────────────────


@pytest.fixture
def make_user_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture
def make_account(make_user_id):
    """AssetAccount 유사 객체 팩토리 (DB 불필요).

    Usage: account = make_account()  or  make_account(data_source="MANUAL", asset_type="BANK_ACCOUNT")
    """
    from types import SimpleNamespace

    def _factory(
        *,
        user_id=None,
        account_id=None,
        name="테스트 계좌",
        asset_type="STOCK_KIS",
        data_source="KIS_API",
        is_active=True,
        is_mock_mode=True,
        include_in_total=True,
        institution=None,
        sort_order=0,
        kis_account_no="12345678-01",
        kis_app_key=None,
        kis_app_secret=None,
        kiwoom_app_key=None,
        kiwoom_app_secret=None,
        kiwoom_account_no=None,
        toss_account_no=None,
        toss_client_id=None,
        toss_client_secret=None,
        meritz_account_no=None,
        meritz_app_key=None,
        meritz_app_secret=None,
        manual_amount=None,
        manual_currency="KRW",
        deposit_krw=None,
        deposit_usd=None,
        real_estate_details=None,
        tax_type="GENERAL",
        investment_horizon=None,
        isa_baseline_auto_pnl_krw=None,
        isa_baseline_captured_at=None,
        tx_import_enabled=False,
        tx_import_since=None,
        tx_imported_at=None,
        fx_avg_rate=None,
        fx_avg_rate_source=None,
        fx_avg_rate_updated_at=None,
        **kwargs,
    ) -> SimpleNamespace:
        return SimpleNamespace(
            id=account_id or uuid.uuid4(),
            user_id=user_id or make_user_id,
            name=name,
            asset_type=asset_type,
            data_source=data_source,
            is_active=is_active,
            is_mock_mode=is_mock_mode,
            include_in_total=include_in_total,
            institution=institution,
            sort_order=sort_order,
            tax_type=tax_type,
            investment_horizon=investment_horizon,
            isa_baseline_auto_pnl_krw=isa_baseline_auto_pnl_krw,
            isa_baseline_captured_at=isa_baseline_captured_at,
            tx_import_enabled=tx_import_enabled,
            tx_import_since=tx_import_since,
            tx_imported_at=tx_imported_at,
            fx_avg_rate=fx_avg_rate,
            fx_avg_rate_source=fx_avg_rate_source,
            fx_avg_rate_updated_at=fx_avg_rate_updated_at,
            kis_account_no=kis_account_no,
            kis_app_key=kis_app_key,
            kis_app_secret=kis_app_secret,
            kiwoom_app_key=kiwoom_app_key,
            kiwoom_app_secret=kiwoom_app_secret,
            kiwoom_account_no=kiwoom_account_no,
            toss_account_no=toss_account_no,
            toss_client_id=toss_client_id,
            toss_client_secret=toss_client_secret,
            meritz_account_no=meritz_account_no,
            meritz_app_key=meritz_app_key,
            meritz_app_secret=meritz_app_secret,
            manual_amount=manual_amount,
            manual_currency=manual_currency,
            deposit_krw=deposit_krw,
            deposit_usd=deposit_usd,
            real_estate_details=real_estate_details,
            goal_portfolio_id=None,
            notes=None,
            manual_updated_at=None,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
            **kwargs,
        )

    return _factory


@pytest.fixture
def make_user_settings(make_user_id):
    """UserSettings 유사 객체."""
    from types import SimpleNamespace

    return SimpleNamespace(
        user_id=make_user_id,
        kis_app_key=None,
        kis_app_secret=None,
        kis_account_no=None,
        kis_is_mock=True,
        dart_api_key=None,
        goal_amount=None,
        goal_annual_return_pct=None,
        annual_deposit_goal=None,
        monthly_deposit_amount=None,
        retirement_target_year=None,
        monthly_report_enabled=True,
        goal_candidate_tickers=None,
        auto_rebalancing_daily_value_cap_krw=None,
    )


@pytest.fixture
def mock_request():
    """slowapi @limiter.limit() 테스트에서 필요한 최소 Starlette Request 객체."""
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/test",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("localhost", 8000),
    }
    return Request(scope=scope)


@pytest.fixture(autouse=True)
def _reset_cache_store():
    """in-memory 캐시 store singleton을 테스트마다 새로 초기화 — 테스트 간 상태 누수 방지."""
    import app.core.cache_store as _cs

    old = _cs.cache_store
    _cs.cache_store = None
    yield
    _cs.cache_store = old


@pytest.fixture(autouse=True)
def _mock_scheduler(monkeypatch):
    """APScheduler를 no-op으로 패치 — CI에서 백그라운드 잡 실행 방지."""
    import app.scheduler as sched

    monkeypatch.setattr(sched.scheduler, "start", lambda: None)
    monkeypatch.setattr(sched.scheduler, "shutdown", lambda: None)
    monkeypatch.setattr("app.main.init_scheduler", lambda: None)


@pytest.fixture(autouse=True)
def _no_naver_retry_wait(monkeypatch):
    """Naver 재시도 백오프(1~8초) 제거 — `@retry(**NAVER_RETRY)`는 호출마다 데코레이트되므로 dict를 패치한다.

    재시도 횟수(stop)·대상(retry)은 그대로라 재시도 검증 테스트는 유지된다.
    """
    from tenacity import wait_none

    from app.utils.naver_retry import NAVER_RETRY

    monkeypatch.setitem(NAVER_RETRY, "wait", wait_none())
