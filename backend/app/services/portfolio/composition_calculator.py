"""자산 구성 계산 — 최신 스냅샷 기반 총자산·유형별 금액 집계."""

from __future__ import annotations

import uuid

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import POSITION_STOCK_ASSET_TYPES
from app.core.timing import StepTimer
from app.enums import AssetType
from app.models.asset import AssetAccount, Position
from app.services.accounts._account_queries import active_accounts_stmt
from app.services.accounts._snapshot_queries import latest_snapshot_rows
from app.services.portfolio.account_valuation import value_account
from app.utils.cache_keys import CacheStoreType
from app.utils.currency import fetch_usd_krw

_STOCK_TYPES = POSITION_STOCK_ASSET_TYPES


async def get_latest_snapshot_rows(user_id: uuid.UUID, db: AsyncSession) -> tuple[list, set]:
    """활성 계좌의 최신 스냅샷 행과 스냅샷이 있는 계좌 ID 집합을 반환한다."""
    rows = await latest_snapshot_rows(db, user_id)
    snapped_ids = {acc.id for _, acc in rows}
    return rows, snapped_ids


async def get_no_snap_accounts(user_id: uuid.UUID, db: AsyncSession, snapped_ids: set) -> list:
    """스냅샷 없이 manual_amount/deposit만 있는 활성 계좌를 반환한다."""
    stmt = active_accounts_stmt(user_id).where(
        or_(
            and_(AssetAccount.manual_amount.isnot(None), AssetAccount.manual_amount > 0),
            AssetAccount.deposit_krw > 0,
            AssetAccount.deposit_usd > 0,
        )
    )
    if snapped_ids:
        stmt = stmt.where(AssetAccount.id.not_in(snapped_ids))
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def _fetch_snapshot_positions(snap_ids: list, db: AsyncSession) -> dict[uuid.UUID, list[Position]]:
    """스냅샷 포지션만 조회 (snapshot_id IN snap_ids)."""
    snap_positions: dict[uuid.UUID, list[Position]] = {}
    if snap_ids:
        pos_result = await db.execute(select(Position).where(Position.snapshot_id.in_(snap_ids)))
        for pos in pos_result.scalars().all():
            if pos.snapshot_id is not None:
                snap_positions.setdefault(pos.snapshot_id, []).append(pos)
    return snap_positions


async def _fetch_current_positions(stock_acc_ids: list, db: AsyncSession) -> dict[uuid.UUID, list[Position]]:
    """현재 포지션만 조회 (snapshot_id IS NULL, account_id IN stock_acc_ids)."""
    current_positions: dict[uuid.UUID, list[Position]] = {}
    if stock_acc_ids:
        cur_result = await db.execute(
            select(Position).where(
                Position.account_id.in_(stock_acc_ids),
                Position.snapshot_id.is_(None),
            )
        )
        for pos in cur_result.scalars().all():
            current_positions.setdefault(pos.account_id, []).append(pos)
    return current_positions


async def fetch_position_maps(snap_ids: list, stock_acc_ids: list, db: AsyncSession) -> tuple[dict, dict]:
    """스냅샷별·계좌별 포지션을 각각 dict로 batch 조회한다."""
    # 같은 AsyncSession은 동시 사용 불가(SQLAlchemy) — asyncpg가 어차피 한 연결에서 직렬화하므로
    # 순차 실행해도 느려지지 않는다.
    snap_positions = await _fetch_snapshot_positions(snap_ids, db)
    current_positions = await _fetch_current_positions(stock_acc_ids, db)
    return snap_positions, current_positions


async def build_asset_totals(
    user_id: uuid.UUID,
    db: AsyncSession,
    cache: CacheStoreType = None,
) -> tuple[float, float, float, dict[str, float]]:
    """최신 스냅샷 기준 총자산·투자금·주식평가액·유형별 금액을 집계한다.
    Returns: (total_assets_krw, total_invested, stock_value, by_type)
    """
    # 대시보드·DCA·챌린지가 각자 부른다(무캐시) — 한 요청·한 화면에서 몇 번 도는지 세려는 로그(plans/151)
    timer = StepTimer("asset_totals_timing")
    usd_rate = await fetch_usd_krw(cache)
    rows, snapped_ids = await get_latest_snapshot_rows(user_id, db)  # Q1

    snap_ids = [snap.id for snap, acc in rows if acc.asset_type in _STOCK_TYPES]
    stock_acc_ids_from_rows = [acc.id for _, acc in rows if acc.asset_type in _STOCK_TYPES]

    # Q2(no_snap 계좌)·Q3(스냅샷 포지션) — 같은 세션이라 순차 실행(AsyncSession 동시 사용 불가)
    no_snap_accounts = await get_no_snap_accounts(user_id, db, snapped_ids)
    snap_positions = await _fetch_snapshot_positions(snap_ids, db)

    # Q4: 현재 포지션 (no_snap 계좌 포함 전체 stock 계좌 대상)
    all_stock_acc_ids = stock_acc_ids_from_rows + [acc.id for acc in no_snap_accounts if acc.asset_type in _STOCK_TYPES]
    current_positions = await _fetch_current_positions(all_stock_acc_ids, db)

    total_assets_krw = 0.0
    total_invested = 0.0
    stock_value = 0.0
    by_type: dict[str, float] = {}

    # 계좌 한 개의 금액은 account_valuation 한 곳에서만 낸다 — overview와 같은 규칙(plans/193)
    entries = [(acc, snap, snap_positions.get(snap.id) or current_positions.get(acc.id) or []) for snap, acc in rows]
    entries += [(acc, None, current_positions.get(acc.id) or []) for acc in no_snap_accounts]
    for acc, snap, pos_list in entries:
        if not acc.include_in_total:
            continue
        v = value_account(acc, snap, pos_list, usd_rate)
        if acc.asset_type in _STOCK_TYPES:
            stock_value += v.stock_equity
            # 홈 주식 수익률은 보유종목 평가액 ÷ 그 매입원가 — 보유종목 행이 없는 계좌의 저장 매입원가를 더하면
            # 평가액 없는 원가가 생겨 수익률이 떨어진다. 예전 manual 전용 계좌(보유 없음·예수금 없음)만 금액이 원가
            if v.positions or v.stock_equity:
                total_invested += v.invested_krw
            by_type[acc.asset_type] = by_type.get(acc.asset_type, 0) + v.stock_equity
            by_type["CASH_STOCK"] = by_type.get("CASH_STOCK", 0) + v.cash_krw
        else:
            by_type[acc.asset_type] = by_type.get(acc.asset_type, 0) + v.amount_krw
        total_assets_krw += v.amount_krw

    timer.log(accounts=len(rows) + len(no_snap_accounts))
    return total_assets_krw, total_invested, stock_value, by_type


def exclude_real_estate(total_assets_krw: float, by_type: dict[str, float]) -> float:
    """목표 진행율·필요수익률 등 '투자자산' 기준 계산에서 부동산 순자산을 제외한다.

    부동산은 목표 역산 추천(MVO)의 후보에 포함되지 않고 DCA 복리 곡선도 부동산 가치
    상승을 모델링하지 않으므로, 부동산을 포함한 총자산을 그대로 쓰면 부동산 추가만으로
    진행율이 왜곡된다. 대시보드 총자산/자산배분 등 순자산 표시에는 영향 없음(호출부 한정).
    """
    return total_assets_krw - by_type.get(AssetType.REAL_ESTATE, 0.0)
