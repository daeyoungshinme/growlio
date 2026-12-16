"""계좌 동기화 오케스트레이터.

집계/대시보드 로직 → asset_aggregator.py
스냅샷 upsert → snapshot_service.py
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import delete as sql_delete
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.job_runner import report_handled_failure
from app.core.logging import format_sync_error
from app.exceptions import ConflictError, NotFoundError, ProviderNetworkError
from app.models.asset import AssetAccount, AssetSnapshot, Position
from app.providers.base import BalanceResult, BrokerProvider
from app.providers.kis_provider import KISProvider
from app.providers.kiwoom_provider import KiwoomProvider
from app.providers.manual_provider import ManualProvider
from app.providers.meritz_provider import MeritzProvider
from app.providers.toss_provider import TossProvider
from app.services.accounts._account_queries import active_accounts_stmt
from app.services.accounts.broker_api_gate import is_broker_api_paused
from app.services.accounts.snapshot_service import sync_snapshot_positions, upsert_snapshot
from app.services.accounts.transaction_import_service import import_account_cash_events
from app.services.fx_gain_service import refresh_account_fx_rate
from app.services.market_data.yahoo_price import fetch_yahoo_batch
from app.utils.cache_invalidation import invalidate_asset_account_caches
from app.utils.cache_keys import CacheStoreType, has_overseas_key
from app.utils.circuit_breaker import CircuitBreaker, kis_circuit, kiwoom_circuit, meritz_circuit, toss_circuit
from app.utils.kst import today_kst
from app.utils.metrics import broker_sync_duration

logger = structlog.get_logger()

_PROVIDERS: dict[str, BrokerProvider] = {
    "KIS_API": KISProvider(),
    "KIWOOM_API": KiwoomProvider(),
    "TOSS_API": TossProvider(),
    "MERITZ_API": MeritzProvider(),
    "MANUAL": ManualProvider(),
}

_CIRCUITS: dict[str, CircuitBreaker] = {
    "KIS_API": kis_circuit,
    "KIWOOM_API": kiwoom_circuit,
    "TOSS_API": toss_circuit,
    "MERITZ_API": meritz_circuit,
}


@dataclass(frozen=True)
class SyncAccountResult:
    """sync_account()의 반환값 — 스냅샷과 함께 보유 종목 구성 변경 여부를 전달한다.

    positions_changed는 배당 캐시 무효화 범위를 좁히는 데 쓰인다(cache_invalidation.invalidate_dividend_caches
    참고) — 단순 가격/잔고 갱신 동기화마다 종목별 배당 추정(외부 API 폴백 체인)을 재계산하지
    않기 위함.
    """

    snapshot: AssetSnapshot
    positions_changed: bool


def _holding_quantities(rows: Iterable[Any]) -> list[tuple[str, str, float]]:
    """(종목, 시장, 수량) 정렬 목록 — DB Numeric(18, 4)와 브로커 float를 같은 자릿수로 맞춰 비교한다."""
    return sorted((row.ticker, row.market, round(float(row.qty), 4)) for row in rows)


def get_provider(account: AssetAccount) -> BrokerProvider:
    """data_source에 맞는 BrokerProvider를 반환한다.

    지원하지 않는 데이터 소스면 ProviderCredentialError를 raise한다.
    """
    from app.exceptions import ProviderCredentialError

    provider = _PROVIDERS.get(account.data_source)
    if provider is None:
        raise ProviderCredentialError(f"지원하지 않는 데이터 소스: {account.data_source}")
    return provider


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry=retry_if_exception_type(ProviderNetworkError),
    reraise=True,
)
async def _retry_provider_sync(
    provider: BrokerProvider, account: AssetAccount, db: AsyncSession, cache: CacheStoreType
) -> BalanceResult:
    """ProviderNetworkError에 한해 지수 백오프(2s→4s→8s, 최대 30s) 재시도."""
    return await provider.sync(account, db, cache)


async def _preserved_overseas_positions(db: AsyncSession, account_id: uuid.UUID) -> list[Position]:
    """해외 조회 실패 동기화에서 교체되지 않고 남은 현재 해외(비KRW) 포지션."""
    result = await db.execute(
        select(Position).where(
            Position.account_id == account_id,
            Position.snapshot_id.is_(None),
            Position.currency != "KRW",
        )
    )
    return list(result.scalars().all())


async def _revalue_preserved_overseas(preserved: list[Position], usd_krw_rate: float) -> None:
    """보존된 해외 포지션을 Yahoo 현재가 × 이번 동기화 환율로 재평가한다(best-effort, 제자리 갱신).

    보존분의 value_krw는 직전 성공 동기화 시점 값이라 그대로 쓰면 스냅샷이 stale해진다.
    Yahoo 실패·서킷 열림·환율 폴백값이면 기존 값을 유지한다 — 폴백 환율로 재평가하면 오히려 부정확하다.
    """
    if not preserved or usd_krw_rate == settings.usd_krw_fallback_rate:
        return
    try:
        price_map = await fetch_yahoo_batch([(p.ticker, p.market) for p in preserved])
    except Exception as e:
        logger.warning("preserved_overseas_revalue_failed", error=str(e))
        return
    for p in preserved:
        price_usd = price_map.get(p.ticker)
        if not price_usd:
            continue
        p.current_price = price_usd * usd_krw_rate
        p.value_krw = p.current_price * float(p.qty or 0)
        p.usd_rate = usd_krw_rate


async def sync_account(account: AssetAccount, db: AsyncSession, cache: CacheStoreType) -> SyncAccountResult:
    """모든 데이터 소스를 통합 처리하는 계좌 동기화 진입점.

    SyncError 계층 예외 및 CircuitOpenError를 그대로 전파한다 — HTTP 응답 변환은 main.py 전역 핸들러가 한다.
    """
    _sync_start = time.monotonic()
    provider = get_provider(account)
    circuit = _CIRCUITS.get(account.data_source)

    try:
        if circuit:
            balance = await circuit.call(_retry_provider_sync, provider, account, db, cache)
        else:
            balance = await _retry_provider_sync(provider, account, db, cache)
    except Exception as e:
        # provider가 세션을 쓰다 실패했을 수 있으므로 롤백 후 에러만 기록(롤백 없이 commit하면
        # 깨진 트랜잭션 오류가 원래 예외를 가림).
        await db.rollback()
        account.last_sync_error = format_sync_error(e)
        await db.commit()
        broker_sync_duration.labels(data_source=account.data_source, status="failure").observe(
            time.monotonic() - _sync_start
        )
        raise

    if balance.deposit_krw is not None:
        account.deposit_krw = balance.deposit_krw
    # None = 미확인(해외 조회 실패/미조회) → 기존 값 유지. 0.0 = 확정값 → stale 값 제거를 위해 반영.
    if balance.deposit_foreign is not None:
        account.deposit_usd = balance.deposit_foreign
        account.deposit_usd_synced_at = datetime.now(UTC)

    positions_changed = False
    holdings_changed = False
    # 브로커 소스는 조회 성공 = 보유 종목 확정이므로 빈 결과(전량 매도)도 교체해 stale 포지션을 지운다.
    # MANUAL은 DB 포지션을 그대로 읽어 반환하므로 비었을 때 건드릴 필요가 없다.
    replace_positions = bool(balance.positions) or account.data_source != "MANUAL"
    if replace_positions:
        current_filter = [Position.account_id == account.id, Position.snapshot_id.is_(None)]
        if not balance.overseas_known:
            # 해외 조회 실패 — 결과에 해외 종목이 없으므로 국내(KRW) 포지션만 교체하고 해외는 보존
            current_filter.append(Position.currency == "KRW")
        existing_positions = await db.execute(
            select(Position.ticker, Position.market, Position.qty).where(*current_filter)
        )
        old_rows = existing_positions.all()
        old_tickers = {(row.ticker, row.market) for row in old_rows}
        new_tickers = {(p.ticker, p.market) for p in balance.positions}
        positions_changed = old_tickers != new_tickers
        # 종목 구성은 같아도 수량이 바뀌면(일부 매도·추가 매수) 실현손익·리스크 지표가 달라진다
        holdings_changed = positions_changed or _holding_quantities(old_rows) != _holding_quantities(balance.positions)

        await db.execute(sql_delete(Position).where(*current_filter))
        for p in balance.positions:
            db.add(
                Position(
                    account_id=account.id,
                    snapshot_id=None,
                    ticker=p.ticker,
                    name=p.name,
                    market=p.market,
                    qty=p.qty,
                    avg_price=p.avg_price,
                    avg_price_usd=p.avg_price_usd,
                    current_price=p.current_price,
                    value_krw=p.value_krw,
                    currency=p.currency,
                    usd_rate=p.usd_rate,
                )
            )

    # 현재 포지션 업데이트·스냅샷 생성·스냅샷 포지션 복사를 단일 트랜잭션으로 처리.
    # 중간 실패 시 전체 롤백되어 부분 동기화 상태를 방지한다.
    await db.flush()

    today = balance.extra.get("snapshot_date", today_kst())
    source = balance.extra.get("source", account.data_source)

    amount_krw = balance.total_value_krw
    invested_krw = balance.invested_krw
    pnl_krw = balance.pnl_krw
    snapshot_positions: list[Any] = list(balance.positions)
    if (
        balance.overseas_known
        and balance.deposit_foreign is None
        and account.deposit_usd
        and not balance.usd_deposit_in_total
    ):
        # 해외 조회는 됐지만 달러 예수금만 미확인 — 유지한 예수금을 합계에도 넣어야 그날 스냅샷이 그만큼 빠지지 않는다.
        # 합계에 이미 달러 예수금이 든 provider(수기 계좌)는 usd_deposit_in_total로 제외(plans/133·135)
        amount_krw += float(account.deposit_usd) * balance.usd_krw_rate
    if replace_positions and not balance.overseas_known:
        # 해외 조회 실패 — balance 합계엔 해외 종목·외화예수금이 빠져 있다. 보존된 해외 포지션과 기존
        # deposit_usd를 더하지 않으면 그날 스냅샷(월별 대표값 후보)이 해외분만큼 급락한다.
        preserved = await _preserved_overseas_positions(db, account.id)
        await _revalue_preserved_overseas(preserved, balance.usd_krw_rate)
        preserved_value = sum(float(p.value_krw or 0) for p in preserved)
        preserved_invested = sum(float(p.avg_price or 0) * float(p.qty or 0) for p in preserved)
        amount_krw += preserved_value + float(account.deposit_usd or 0) * balance.usd_krw_rate
        invested_krw += preserved_invested
        pnl_krw += preserved_value - preserved_invested
        snapshot_positions = [*balance.positions, *preserved]

    snapshot = await upsert_snapshot(
        db,
        account_id=account.id,
        user_id=account.user_id,
        snapshot_date=today,
        amount_krw=amount_krw,
        invested_amount=invested_krw or None,
        unrealized_pnl=pnl_krw or None,
        usd_krw_rate=(balance.usd_krw_rate if balance.usd_krw_rate != settings.usd_krw_fallback_rate else None),
        source=source,
    )

    # 빈 목록도 호출한다 — 당일 재동기화에서 전량 매도가 확인되면 오늘 스냅샷의 포지션 행을 지워야 유령 보유가 안 남는다
    await sync_snapshot_positions(db, snapshot_id=snapshot.id, account_id=account.id, positions=snapshot_positions)

    account.last_synced_at = datetime.now(UTC)
    account.last_sync_error = None
    await db.commit()

    # sync 완료 후 관련 캐시 즉시 무효화 — sync 직후에도 최신 데이터 표시
    await invalidate_asset_account_caches(
        cache, account.user_id, positions_changed=positions_changed, holdings_changed=holdings_changed
    )

    broker_sync_duration.labels(data_source=account.data_source, status="success").observe(
        time.monotonic() - _sync_start
    )
    await _import_cash_events_safely(account, provider, db, cache)
    await _refresh_fx_rate_safely(account, provider, db, cache)
    logger.info(
        "account_synced",
        account_id=str(account.id),
        source=source,
        total_krw=balance.total_value_krw,
    )
    return SyncAccountResult(snapshot=snapshot, positions_changed=positions_changed)


async def _import_cash_events_safely(
    account: AssetAccount, provider: BrokerProvider, db: AsyncSession, cache: CacheStoreType
) -> None:
    """잔고 동기화 뒤 증권사 입출금·배당 가져오기(plans/203). 실패해도 동기화는 성공으로 둔다 — Sentry에만 남긴다."""
    try:
        await import_account_cash_events(account, provider, db, cache)
    except Exception as e:
        report_handled_failure("broker_tx_import_failed", e, account_id=str(account.id))


async def _refresh_fx_rate_safely(
    account: AssetAccount, provider: BrokerProvider, db: AsyncSession, cache: CacheStoreType
) -> None:
    """평균 환전 환율 갱신(plans/228). 실패해도 동기화는 성공이고 옛 평균을 유지한다.

    여기서 rollback하지 않는다 — 호출부가 이어서 읽는 account·snapshot이 만료돼 성공한 동기화가 실패로 바뀐다.
    """
    try:
        await refresh_account_fx_rate(account, provider, db, cache)
    except Exception as e:
        report_handled_failure("fx_avg_rate_refresh_failed", e, account_id=str(account.id))


async def sync_account_now(account: AssetAccount, cache: CacheStoreType) -> dict[str, str | float]:
    """계좌 동기화 실행 + 관련 캐시 무효화 + API 응답 dict 반환 (assets.py `/sync` 엔드포인트 전용).

    요청 스코프 세션이 아닌 별도의 짧게 스코프된 세션을 사용한다 — 브로커 HTTP 호출(재시도 포함)
    동안 요청의 DB 커넥션 풀 슬롯을 오래 붙잡지 않기 위함 (jobs/asset_sync.py와 동일 패턴).
    SyncError/CircuitOpenError는 main.py 전역 핸들러가 처리한다.

    사용자가 직접 누른 동기화라 "해외 없음" 표식(15분)을 지우고 증권사를 다시 부른다 — 달러 0인 계좌는 환전 직후
    동기화해도 표식 때문에 조회를 건너뛰어 0달러가 "방금 동기화"로 저장됐다(plans/128 A1). 정기 잡·전체 갱신은
    표식을 그대로 써 국내 전용 계좌의 해외 조회를 아낀다.
    """
    if is_broker_api_paused(account):
        # 실패가 아니므로 last_sync_error를 남기지 않는다
        raise ConflictError(detail="이 서버에서는 키움 계좌를 동기화하지 않습니다. 로컬 PC에서 동기화해 주세요.")
    if cache is not None:
        await cache.delete(has_overseas_key(account.id))
    async with AsyncSessionLocal() as db:
        # merge 금지 — 요청 세션에서 읽은 detached 값이 새 행에 복사돼, 그 사이 들어온 삭제·이름 수정을 sync 커밋이
        # 되돌린다(sync_all_service와 같은 규칙, plans/156 A1). 새로 읽어 sync가 바꾼 컬럼만 쓰게 한다.
        fresh = await db.get(AssetAccount, account.id)
        if fresh is None or not fresh.is_active:
            raise NotFoundError(detail="계좌를 찾을 수 없습니다")
        sync_result = await sync_account(fresh, db, cache)

    # 계좌 단위 캐시 무효화는 sync_account()가 이미 한다.
    return {
        "detail": "동기화 완료",
        "snapshot_date": str(sync_result.snapshot.snapshot_date),
        "amount_krw": float(sync_result.snapshot.amount_krw),
    }


# ---------------------------------------------------------------------------
# 조회 헬퍼 — API 레이어에서 직접 쿼리하지 않도록 서비스 레이어에서 제공
# ---------------------------------------------------------------------------


async def list_accounts(
    user_id: uuid.UUID,
    db: AsyncSession,
    skip: int = 0,
    limit: int = 200,
) -> Sequence[AssetAccount]:
    result = await db.execute(
        active_accounts_stmt(user_id)
        .order_by(AssetAccount.sort_order, AssetAccount.created_at)
        .offset(skip)
        .limit(limit)
    )
    return result.scalars().all()


async def list_accounts_by_ids(
    account_ids: list[uuid.UUID],
    user_id: uuid.UUID,
    db: AsyncSession,
) -> Sequence[AssetAccount]:
    """소유한 활성 계좌만 — 삭제(is_active=False) 계좌는 목표 포트폴리오 일괄 지정 대상이 아니다(plans/119 B5)."""
    result = await db.execute(
        select(AssetAccount).where(
            AssetAccount.id.in_(account_ids),
            AssetAccount.user_id == user_id,
            AssetAccount.is_active == True,
        )
    )
    return result.scalars().all()
