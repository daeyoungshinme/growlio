"""달러 평균 환전 환율과 환차손익(plans/228).

환차손익 = 달러 × (현재 환율 − 평균 환전 환율). 달러는 예수금(`deposit_usd`)과 미국 주식 매입금액(수량 × USD 평단)을
나눠 계산한다. 앱의 평가손익은 매입원가를 **현재 환율**로 환산해 환율 효과가 없으므로 이 값과 겹치지 않는다.
총자산에는 이미 현재 환율로 들어 있어 더하지 않는다.

추정인 부분: 배당·매매 수익·이체로 생기거나 나간 달러도 같은 평균으로 보고, 주가 상승분에 붙은 환율 효과와 이미
원화로 되판 달러의 손익은 넣지 않는다.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import FX_HISTORY_DATA_SOURCES, POSITION_STOCK_ASSET_TYPES
from app.core.database import release_read_connection
from app.models.app_state import AppState
from app.models.asset import AssetAccount, Position
from app.providers.base import BrokerProvider, FxConversion
from app.services.accounts._account_queries import active_accounts_stmt
from app.utils.cache_keys import CacheStoreType
from app.utils.currency import get_live_or_cached_usd_krw

logger = structlog.get_logger()

SOURCE_BROKER = "BROKER"
SOURCE_MANUAL = "MANUAL"
_USD_EPSILON = 0.005


class UnmatchedCancellationError(ValueError):
    """취소 행의 원거래를 찾지 못했다 — 평균을 믿을 수 없으므로 저장하지 않는다."""


def _without_cancelled(conversions: Sequence[FxConversion]) -> list[FxConversion]:
    """취소 행과, 금액이 같은 가장 가까운 앞선 환전을 함께 뺀다."""
    kept: list[FxConversion] = []
    for conversion in conversions:
        if conversion.side != "CANCEL":
            kept.append(conversion)
            continue
        for i in range(len(kept) - 1, -1, -1):
            if abs(kept[i].usd - conversion.usd) < _USD_EPSILON and abs(kept[i].krw - conversion.krw) < 1:
                del kept[i]
                break
        else:
            raise UnmatchedCancellationError("환전 취소의 원거래를 찾지 못했습니다")
    return kept


def average_rate(conversions: Sequence[FxConversion]) -> float | None:
    """이동평균 환전 환율(시간순 입력). 산 달러를 다 판 뒤엔 다시 살 때까지 마지막 평균을 유지한다."""
    usd = krw = 0.0
    average: float | None = None
    for conversion in _without_cancelled(conversions):
        if conversion.usd <= 0:
            continue
        if conversion.side == "BUY":
            usd += conversion.usd
            krw += conversion.krw
            average = krw / usd
        elif average is not None:
            usd = max(0.0, usd - conversion.usd)
            if usd < _USD_EPSILON:
                usd = 0.0
            krw = usd * average
    return round(average, 4) if average is not None else None


def supports_fx_history(data_source: str) -> bool:
    return data_source in FX_HISTORY_DATA_SOURCES


async def forget_fx_history(account: AssetAccount, db: AsyncSession) -> None:
    """저장한 환전 내역을 지워 다음 동기화가 처음부터 다시 읽게 한다. 커밋은 호출부가 한다."""
    scope = f"_fx_history:{account.user_id}:{account.id}:"
    await db.execute(delete(AppState).where(AppState.key.contains(scope, autoescape=True)))


async def refresh_account_fx_rate(
    account: AssetAccount, provider: BrokerProvider, db: AsyncSession, cache: CacheStoreType
) -> None:
    """환전 내역 전체로 평균 환율을 다시 계산해 저장한다(멱등). 직접 입력한 계좌는 건드리지 않는다."""
    if not supports_fx_history(account.data_source) or account.fx_avg_rate_source == SOURCE_MANUAL:
        return
    if not account.deposit_usd and not (await _stock_cost_usd(db, [account.id])).get(account.id):
        return  # 달러가 없으면 환차손익도 없다 — 환전한 적 없는 계좌가 전체 내역(키움 18초)을 거듭 읽지 않게
    await release_read_connection(db)  # 증권사 호출 동안 커넥션을 붙잡지 않는다
    conversions = await provider.fetch_fx_conversions(account, db, cache)
    if not conversions and account.fx_avg_rate_source == SOURCE_BROKER:
        # 환전 내역은 사라지지 않는다 — 잠깐 온 빈 응답으로 보고 평균을 지키고, 다음 동기화가 처음부터 다시 읽는다
        logger.warning("fx_avg_rate_empty_history", account_id=str(account.id))
        await forget_fx_history(account, db)
        await db.commit()
        return
    try:
        rate = average_rate(conversions)
    except UnmatchedCancellationError:
        logger.warning("fx_avg_rate_unmatched_cancellation", account_id=str(account.id))
        return
    # 증권사를 기다리는 동안 사용자가 직접 입력했을 수 있다 — 읽어 둔 객체가 아니라 DB 값으로 거른다
    await db.execute(
        update(AssetAccount)
        .where(
            AssetAccount.id == account.id,
            or_(AssetAccount.fx_avg_rate_source.is_(None), AssetAccount.fx_avg_rate_source != SOURCE_MANUAL),
        )
        .values(
            fx_avg_rate=rate,
            fx_avg_rate_source=SOURCE_BROKER if rate is not None else None,
            fx_avg_rate_updated_at=datetime.now(UTC) if rate is not None else None,
        )
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    logger.info("fx_avg_rate_refreshed", account_id=str(account.id), conversions=len(conversions))


async def _stock_cost_usd(db: AsyncSession, account_ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
    rows = (
        await db.execute(
            select(Position.account_id, func.sum(Position.qty * Position.avg_price_usd))
            .where(
                Position.account_id.in_(account_ids),
                Position.snapshot_id.is_(None),
                Position.currency == "USD",
                Position.avg_price_usd.is_not(None),
            )
            .group_by(Position.account_id)
        )
    ).all()
    return {account_id: float(total or 0) for account_id, total in rows}


def _gain(usd: float, rate: float | None, average: float | None) -> float | None:
    return round(usd * (rate - average)) if rate is not None and average is not None else None


async def get_fx_gain(
    user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType, account_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """달러가 있는 증권 계좌의 환차손익. 전체 합계는 합산 제외 계좌를 뺀다(계좌를 지정하면 그 계좌 그대로).

    실환율이 없으면(fallback 1300) 손익은 None — 고정 환율로 계산한 손익은 실제 값처럼 보인다.
    """
    stmt = active_accounts_stmt(user_id).where(AssetAccount.asset_type.in_(POSITION_STOCK_ASSET_TYPES))
    if account_id is not None:
        stmt = stmt.where(AssetAccount.id == account_id)
    accounts = list((await db.execute(stmt.order_by(AssetAccount.sort_order, AssetAccount.created_at))).scalars().all())
    costs = await _stock_cost_usd(db, [a.id for a in accounts]) if accounts else {}
    await release_read_connection(db)  # 환율 캐시 미스면 외부 조회를 기다린다
    live_rate, is_live = await get_live_or_cached_usd_krw(cache)
    rate = live_rate if is_live else None

    rows: list[dict[str, Any]] = []
    deposit_total = stock_total = cost_krw = missing_usd = 0.0
    missing_count = 0
    for account in accounts:
        deposit, stock = float(account.deposit_usd or 0), costs.get(account.id, 0.0)
        if deposit + stock <= 0:
            continue
        average = float(account.fx_avg_rate) if account.fx_avg_rate is not None else None
        in_total = account_id is not None or bool(account.include_in_total)
        rows.append(
            {
                "account_id": account.id,
                "name": account.name,
                "avg_rate": average,
                "source": account.fx_avg_rate_source,
                "deposit_usd": round(deposit, 2),
                "stock_usd": round(stock, 2),
                "deposit_gain_krw": _gain(deposit, rate, average),
                "stock_gain_krw": _gain(stock, rate, average),
                "auto_supported": supports_fx_history(account.data_source),
                "in_total": in_total,
            }
        )
        if not in_total:
            continue
        if average is None:
            missing_count += 1
            missing_usd += deposit + stock
            continue
        deposit_total += deposit
        stock_total += stock
        cost_krw += (deposit + stock) * average

    covered = deposit_total + stock_total
    avg_rate = cost_krw / covered if covered > 0 else None
    total = _gain(covered, rate, avg_rate)
    # 예수금 + 주식 = 합계가 화면에서 맞게 — 계좌마다 평균이 달라 가중평균으로 나누면 어긋난다
    deposit_gain = sum(r["deposit_gain_krw"] or 0 for r in rows if r["in_total"]) if total is not None else None
    return {
        "current_rate": round(rate, 2) if rate is not None else None,
        "avg_rate": round(avg_rate, 4) if avg_rate is not None else None,
        "deposit_usd": round(deposit_total, 2),
        "stock_usd": round(stock_total, 2),
        "deposit_gain_krw": deposit_gain,
        "stock_gain_krw": total - deposit_gain if total is not None and deposit_gain is not None else None,
        "total_gain_krw": total,
        "gain_pct": round((rate / avg_rate - 1) * 100, 2) if rate is not None and avg_rate else None,
        "missing_rate_count": missing_count,
        "missing_rate_usd": round(missing_usd, 2),
        "accounts": rows,
    }
