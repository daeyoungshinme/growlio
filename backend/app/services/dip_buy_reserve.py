"""낙폭 추매 여윳돈의 출처(plans/176) — 직접 입력한 금액(MANUAL) 또는 고른 계좌의 현금(ACCOUNTS).

ACCOUNTS: 여윳돈 = max(0, Σ 계좌 현금 − 남겨둘 금액 − 아직 잔액에 반영 안 된 추매액)

- 계좌 현금은 **저장된 값만** 읽는다(증권사 실시간 조회 금지 — 조회·알림 잡·Actions 백업 러너 공용,
  plans/127과 같은 이유). 증권 계좌는 `deposit_krw` + `deposit_usd`×환율(추가 환전 항목이 그 계좌에 둔
  여행 달러는 뺀다), 은행·예금 계좌는 최신 스냅샷 `amount_krw`.
- 추매 후 잔액은 다음 동기화·수기 수정 때에야 줄어든다. 그 사이 `여윳돈 + 사이클 추매액`이 부풀지 않도록 완료 기록 중
  `done_at`이 그 계좌 잔액 기준 시각(`as_of`)보다 늦은 것만 뺀다. 산 계좌를 모르는 기록은 고른 계좌 중 가장 늦은
  기준 시각과 비교한다.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import CASH_EQUIVALENT_ACCOUNT_TYPES, POSITION_STOCK_ASSET_TYPES
from app.enums import DataSource
from app.exceptions import BadRequestError
from app.models.asset import AssetAccount

logger = structlog.get_logger()

RESERVE_SOURCES = ("MANUAL", "ACCOUNTS")
# 여윳돈으로 고를 수 있는 계좌 — 프론트 `utils/accounts.isDipBuyReserveAccount`와 같은 규칙
ELIGIBLE_RESERVE_ASSET_TYPES: frozenset[str] = POSITION_STOCK_ASSET_TYPES | CASH_EQUIVALENT_ACCOUNT_TYPES
MAX_RESERVE_ACCOUNTS = 20


@dataclass
class ReserveAccount:
    account_id: uuid.UUID
    name: str
    asset_type: str
    deposit_krw: float  # 원화 현금(은행 계좌는 잔액)
    deposit_usd: float  # 여행 달러를 뺀 달러 예수금(은행 계좌는 0)
    cash_krw: float  # 원화 + 달러 환산
    as_of: datetime | None  # 잔액 기준 시각 — 브로커는 마지막 동기화, 수기는 마지막 수정
    is_manual: bool = False  # 수기 계좌 — 동기화가 없어 사용자가 잔액을 고쳐야 추매가 반영된다


@dataclass
class ReserveAccounts:
    """고른 계좌의 저장된 현금(락을 잡기 전에 읽어 둘 수 있게 완료 기록과 분리)."""

    accounts: list[ReserveAccount] = field(default_factory=list)
    usd_rate: float | None = None
    usd_rate_is_live: bool = True

    @property
    def gross_krw(self) -> float:
        return sum(a.cash_krw for a in self.accounts)

    @property
    def as_of_by_account(self) -> dict[str, datetime | None]:
        return {str(a.account_id): a.as_of for a in self.accounts}


@dataclass
class ReserveResolution:
    source: str
    reserve_krw: float
    accounts: list[ReserveAccount] = field(default_factory=list)
    keep_krw: float = 0.0
    pending_spent_krw: float = 0.0
    usd_rate_is_live: bool = True
    missing_account_count: int = 0  # 골랐지만 지금은 없는(삭제·유형 변경) 계좌 수

    @property
    def from_accounts(self) -> bool:
        return self.source == "ACCOUNTS"


def reserve_source(settings: Any) -> str:
    source = getattr(settings, "reserve_source", None) if settings is not None else None
    return source if source in RESERVE_SOURCES else "MANUAL"


def selected_account_ids(settings: Any) -> list[uuid.UUID]:
    """저장된 계좌 id 목록(문자열) → UUID. 잘못된 값은 버린다(순서 유지·중복 제거)."""
    out: list[uuid.UUID] = []
    for raw in getattr(settings, "reserve_account_ids", None) or []:
        try:
            value = uuid.UUID(str(raw))
        except ValueError:
            continue
        if value not in out:
            out.append(value)
    return out


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def pending_spent(
    completed_lists: Iterable[Sequence[dict] | None],
    as_of_by_account: dict[str, datetime | None],
) -> float:
    """잔액 기준 시각 뒤에 기록한 추매액 합 — 아직 계좌 잔액에서 빠지지 않은 돈(순수).

    산 계좌가 고른 계좌에 있으면 그 계좌 기준 시각, 없거나 모르면 고른 계좌 중 가장 늦은 기준 시각과 비교한다.
    기준 시각이 없는 계좌(한 번도 확정 안 됨)는 모두 반영 전으로 본다.
    """
    known = [t for t in as_of_by_account.values() if t is not None]
    fallback = max(known) if known else None
    total = 0.0
    for completed in completed_lists:
        for c in completed or []:
            done_at = _parse_dt(c.get("done_at"))
            if done_at is None:
                continue
            account_id = str(c.get("account_id") or "")
            as_of: datetime | None = as_of_by_account.get(account_id, fallback)
            if as_of is None or done_at > as_of:
                total += float(c.get("amount_krw") or 0)
    return round(total, 2)


def _as_of(account: AssetAccount, *, counts_usd: bool) -> datetime | None:
    """잔액 기준 시각 — 이 뒤에 기록한 추매는 아직 잔액에서 안 빠진 돈으로 본다.

    - 브로커: `last_synced_at`. 달러를 여윳돈에 넣은 계좌는 `deposit_usd_synced_at`과 이른 쪽 — 해외 조회가 실패하면
      달러는 옛 값을 유지하는데 `last_synced_at`만 새로 찍혀, 달러로 산 추매가 반영된 것으로 보였다(plans/177 A2)
    - 수기: 사용자가 금액을 고친 `manual_updated_at`, 없으면 계좌 생성 시각. 매일 새로 생기는 스냅샷 시각을 쓰면
      아직 안 고친 잔액을 반영된 것으로 본다(plans/177 A1)
    """
    if account.data_source != DataSource.MANUAL:
        synced = account.last_synced_at
        if not counts_usd or synced is None:
            return synced
        usd_synced = account.deposit_usd_synced_at
        return None if usd_synced is None else min(synced, usd_synced)
    return account.manual_updated_at or account.created_at


async def _usd_rate(cache: Any) -> tuple[float, bool]:
    from app.core.config import settings as app_settings
    from app.utils.currency import get_live_or_cached_usd_krw

    try:
        return await get_live_or_cached_usd_krw(cache)
    except Exception as exc:  # 환율 실패가 추매 카드·알림 전체를 깨뜨리지 않게
        logger.warning("dip_buy_reserve_rate_failed", error=str(exc))
        return float(app_settings.usd_krw_fallback_rate), False


async def live_usd_rate_for_stored_reserve(
    db: AsyncSession,
    cache: Any,
    user_id: uuid.UUID,
    account_ids: Sequence[uuid.UUID],
    *,
    release_connection: bool = True,
) -> tuple[float, bool] | None:
    """사이클 기준액(`cycle_base_krw`)·완료 금액처럼 **저장되는** 값을 계좌 여윳돈으로 계산할 때 쓸 환율.

    고른 계좌에 달러가 있으면 실환율을 받고 없으면 503 — 폴백(1300)으로 계산한 기준액은 설정이 다시 바뀔 때까지
    남는다(같은 값 재저장은 다시 잡지 않는다). 달러가 없으면 None(환율 불필요). 세션을 바꾸기 **전에** 부른다:
    외부 조회 동안 커넥션을 쥐지 않게 읽기 트랜잭션을 끝낸다 — `FOR UPDATE`를 쥔 뒤라면 `release_connection=False`
    (끝내면 잠금이 풀린다).
    """
    from app.core.database import release_read_connection
    from app.utils.currency import require_live_usd_krw

    if not account_ids:
        return None
    has_usd = await db.scalar(
        select(AssetAccount.id)
        .where(
            AssetAccount.user_id == user_id,
            AssetAccount.is_active == True,
            AssetAccount.id.in_(list(account_ids)),
            AssetAccount.asset_type.in_(ELIGIBLE_RESERVE_ASSET_TYPES - CASH_EQUIVALENT_ACCOUNT_TYPES),
            AssetAccount.deposit_usd > 0,
        )
        .limit(1)
    )
    if has_usd is None:
        return None
    if release_connection:
        await release_read_connection(db)
    return await require_live_usd_krw(cache), True


async def load_reserve_accounts(
    db: AsyncSession,
    cache: Any,
    user_id: uuid.UUID,
    account_ids: Sequence[uuid.UUID],
    *,
    usd_rate: tuple[float, bool] | None = None,
) -> ReserveAccounts:
    """고른 계좌 중 지금 활성인 허용 유형 계좌의 저장된 현금. 증권사 호출 없음(환율은 캐시 우선)."""
    if not account_ids:
        return ReserveAccounts()
    from app.services.accounts._snapshot_queries import latest_snapshot_rows
    from app.services.fx_plan_service import reserved_usd_by_account

    rows = (
        (
            await db.execute(
                select(AssetAccount).where(
                    AssetAccount.user_id == user_id,
                    AssetAccount.is_active == True,
                    AssetAccount.id.in_(list(account_ids)),
                    AssetAccount.asset_type.in_(ELIGIBLE_RESERVE_ASSET_TYPES),
                )
            )
        )
        .scalars()
        .all()
    )
    by_id = {a.id: a for a in rows}
    accounts = [by_id[i] for i in account_ids if i in by_id]
    bank_ids = [a.id for a in accounts if a.asset_type in CASH_EQUIVALENT_ACCOUNT_TYPES]
    snapshots = (
        {acc.id: snap for snap, acc in await latest_snapshot_rows(db, user_id, account_ids=bank_ids)}
        if bank_ids
        else {}
    )
    has_usd = any(float(a.deposit_usd or 0) > 0 for a in accounts if a.asset_type not in CASH_EQUIVALENT_ACCOUNT_TYPES)
    rate, rate_live = (usd_rate or await _usd_rate(cache)) if has_usd else (0.0, True)
    reserved_usd = await reserved_usd_by_account(db, user_id) if has_usd else {}

    out: list[ReserveAccount] = []
    for account in accounts:
        if account.asset_type in CASH_EQUIVALENT_ACCOUNT_TYPES:
            snap = snapshots.get(account.id)
            krw = float(snap.amount_krw) if snap is not None else 0.0
            usd = 0.0
        else:
            krw = float(account.deposit_krw or 0)
            usd = round(max(0.0, float(account.deposit_usd or 0) - reserved_usd.get(account.id, 0.0)), 2)
        as_of = _as_of(account, counts_usd=usd > 0)
        out.append(
            ReserveAccount(
                account_id=account.id,
                name=account.name,
                asset_type=account.asset_type,
                deposit_krw=krw,
                deposit_usd=usd,
                cash_krw=round(krw + usd * rate, 2),
                as_of=as_of,
                is_manual=account.data_source == DataSource.MANUAL,
            )
        )
    return ReserveAccounts(out, rate if has_usd else None, rate_live)


def resolve_from_accounts(
    settings: Any, loaded: ReserveAccounts, completed_lists: Iterable[Sequence[dict] | None]
) -> ReserveResolution:
    """불러 둔 계좌 현금과 완료 기록으로 ACCOUNTS 모드 여윳돈을 계산한다(순수)."""
    keep = float(getattr(settings, "reserve_keep_krw", 0) or 0)
    pending = pending_spent(completed_lists, loaded.as_of_by_account) if loaded.accounts else 0.0
    return ReserveResolution(
        source="ACCOUNTS",
        reserve_krw=round(max(0.0, loaded.gross_krw - keep - pending), 2),
        accounts=loaded.accounts,
        keep_krw=keep,
        pending_spent_krw=pending,
        usd_rate_is_live=loaded.usd_rate_is_live,
        missing_account_count=max(0, len(selected_account_ids(settings)) - len(loaded.accounts)),
    )


async def resolve_reserve(
    db: AsyncSession,
    cache: Any,
    user_id: uuid.UUID,
    settings: Any,
    completed_lists: Iterable[Sequence[dict] | None],
    *,
    usd_rate: tuple[float, bool] | None = None,
) -> ReserveResolution:
    """설정의 출처대로 지금 여윳돈. MANUAL이면 저장값 그대로(DB·시세 조회 없음).

    `usd_rate`를 넘기면 그 환율로 계산한다(저장값 계산은 `live_usd_rate_for_stored_reserve`)."""
    if settings is None:
        return ReserveResolution(source="MANUAL", reserve_krw=0.0)
    if reserve_source(settings) != "ACCOUNTS":
        return ReserveResolution(source="MANUAL", reserve_krw=float(settings.reserve_krw or 0))
    loaded = await load_reserve_accounts(db, cache, user_id, selected_account_ids(settings), usd_rate=usd_rate)
    return resolve_from_accounts(settings, loaded, completed_lists)


async def validate_reserve_accounts(db: AsyncSession, user_id: uuid.UUID, account_ids: Sequence[uuid.UUID]) -> None:
    """여윳돈 계좌 검증 — 내 활성 계좌이고 증권·은행/예금 계좌여야 한다."""
    unique = list(dict.fromkeys(account_ids))
    if not unique:
        raise BadRequestError("여윳돈으로 쓸 계좌를 하나 이상 골라주세요.")
    if len(unique) > MAX_RESERVE_ACCOUNTS:
        raise BadRequestError(f"계좌는 {MAX_RESERVE_ACCOUNTS}개까지 고를 수 있어요.")
    found = set(
        (
            await db.execute(
                select(AssetAccount.id).where(
                    AssetAccount.user_id == user_id,
                    AssetAccount.is_active == True,
                    AssetAccount.id.in_(unique),
                    AssetAccount.asset_type.in_(ELIGIBLE_RESERVE_ASSET_TYPES),
                )
            )
        )
        .scalars()
        .all()
    )
    if found != set(unique):
        raise BadRequestError("여윳돈으로 쓸 수 없는 계좌가 있어요. 증권·은행·예금 계좌만 고를 수 있어요.")
