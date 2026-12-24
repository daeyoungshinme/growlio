"""환전 계획의 보유 달러 — 계좌별 보유·추가 환전 예약 차감·환전 대기(WAITING_FX) 부족분(plans/120·123·128)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from types import SimpleNamespace
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import AUTO_EXECUTABLE_ASSET_TYPES, uses_krw_overseas_order
from app.models.asset import AssetAccount
from app.models.portfolio import Portfolio
from app.models.rebalancing_plan import RebalancingPlan, RebalancingPlanLeg

HeldUsdSource = Literal["SYNCED", "MANUAL"]


@dataclass(frozen=True)
class HeldUsdAccount:
    account: AssetAccount
    usd: float
    source: HeldUsdSource
    synced_at: datetime | None = None  # 브로커 계좌의 마지막 동기화 시각(수기는 None)
    reserved_usd: float = 0.0  # 추가 환전 항목이 이 계좌에 둔 달러 — `usd`는 이미 이만큼 뺀 값이다


def minus_reserved(held: HeldUsdAccount, reserved: float) -> HeldUsdAccount:
    """여행 등으로 둔 달러를 적립용 보유 달러에서 뺀다(계좌별 0 하한)."""
    if reserved <= 0:
        return held
    return replace(held, usd=max(0.0, held.usd - reserved), reserved_usd=round(reserved, 2))


def held_synced_at(held: list[HeldUsdAccount]) -> datetime | None:
    """달러가 있는 브로커 계좌 중 가장 오래된 동기화 시각 — 보유 달러가 언제 기준인지."""
    times = [h.synced_at for h in held if h.source == "SYNCED" and h.usd + h.reserved_usd > 0 and h.synced_at]
    return min(times) if times else None


async def waiting_fx_required_usd(
    db: AsyncSession, user_id: uuid.UUID, portfolio: Portfolio
) -> list[tuple[uuid.UUID | None, float]]:
    """이 포트폴리오에서 환전을 기다리는(WAITING_FX, plans/120) 적립 해외 매수 leg들의 실행 계좌별 필요 달러.

    키움 원화주문 계좌의 leg는 뺀다 — 그 계좌는 달러 부족분을 원화로 결제하므로 아직 대기 중이면 원화까지 모자란
    것이고, 풀 방법은 달러 환전이 아니라 원화 입금이다(plans/129 A2).
    """
    rows = (
        await db.execute(
            select(
                RebalancingPlan.account_id,
                AssetAccount.asset_type,
                AssetAccount.krw_overseas_order,
                func.coalesce(func.sum(RebalancingPlanLeg.required_usd), 0),
            )
            .join(RebalancingPlan, RebalancingPlan.id == RebalancingPlanLeg.plan_id)
            .outerjoin(AssetAccount, AssetAccount.id == RebalancingPlan.account_id)
            .where(
                RebalancingPlan.user_id == user_id,
                RebalancingPlan.portfolio_id == portfolio.id,
                RebalancingPlanLeg.status == "WAITING_FX",
            )
            .group_by(RebalancingPlan.account_id, AssetAccount.asset_type, AssetAccount.krw_overseas_order)
        )
    ).all()
    return [
        (account_id, float(usd or 0))
        for account_id, asset_type, krw_order, usd in rows
        if not uses_krw_overseas_order(SimpleNamespace(asset_type=asset_type, krw_overseas_order=krw_order))
    ]


def waiting_fx_shortfall(waiting: list[tuple[uuid.UUID | None, float]], held: list[HeldUsdAccount]) -> float:
    """환전 대기 매수를 진행하려면 지금 더 필요한 달러 — leg의 **실행 계좌** 달러로만 상쇄한다.

    재매수 판정(`usd_buying_power`)은 그 계좌의 달러만 본다. 다른 계좌(다른 증권사·수기 계좌)에 달러가 있어도
    그 leg는 진행되지 않으므로, 합쳐서 상쇄하면 "지금" 구간이 사라진 채 leg가 만료된다(plans/128 C2).
    계좌를 모르는 옛 플랜(account_id 없음)만 주문 실행 계좌 달러 합으로 상쇄한다.
    """
    executable = {h.account.id: h.usd for h in held if h.account.asset_type in AUTO_EXECUTABLE_ASSET_TYPES}
    total_executable = sum(executable.values())
    return sum(
        max(0.0, need - (executable.get(account_id, 0.0) if account_id is not None else total_executable))
        for account_id, need in waiting
    )
