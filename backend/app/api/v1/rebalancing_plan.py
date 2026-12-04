"""리밸런싱 대기 플랜 조회/취소/승인 — 인증 필요 (앱 내 사용)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.limiter import limiter
from app.models.rebalancing_plan import RebalancingPlan, RebalancingPlanLeg
from app.models.user import User
from app.schemas.rebalancing import PlanActionResponse, RebalancingPlanLegSummary
from app.services.rebalancing.plan_execution import APPROVED_STATUS, LOCAL_EXECUTION_MESSAGE, leg_executed_message
from app.services.rebalancing.plan_service import (
    approve_buy_leg,
    approve_sell_leg,
    build_leg_summary,
    cancel_buy_leg,
    executed_plan_ids,
    list_recent_plan_legs,
    reject_sell_leg,
    retry_fx_waiting_leg,
)

router = APIRouter(prefix="/rebalancing/plans", tags=["rebalancing-plans"])


async def _get_owned_leg(
    plan_id: uuid.UUID, leg_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession
) -> RebalancingPlanLeg:
    leg = await db.scalar(
        select(RebalancingPlanLeg)
        .join(RebalancingPlan, RebalancingPlan.id == RebalancingPlanLeg.plan_id)
        .where(
            RebalancingPlanLeg.id == leg_id,
            RebalancingPlanLeg.plan_id == plan_id,
            RebalancingPlan.user_id == user_id,
        )
    )
    if leg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="계획을 찾을 수 없습니다")
    return leg


@router.get("", response_model=list[RebalancingPlanLegSummary])
@limiter.limit("20/minute")
async def list_plans(
    request: Request,
    limit: int = Query(30, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """내 최근 대기중/종료된 리밸런싱 플랜 leg 목록 (EXECUTED는 실행 이력에서 확인)."""
    rows = await list_recent_plan_legs(current_user.id, db, limit=limit)
    executed = await executed_plan_ids({plan.id for _, plan, _, _ in rows}, db)
    return [
        build_leg_summary(leg, plan, name, acc_name, sibling_executed=plan.id in executed)
        for leg, plan, name, acc_name in rows
    ]


@router.post("/{plan_id}/legs/{leg_id}/cancel", response_model=PlanActionResponse)
@limiter.limit("10/minute")
async def cancel_plan_leg(
    request: Request,
    plan_id: uuid.UUID,
    leg_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """대기중인 매수/매도 계획을 앱에서 취소한다."""
    leg = await _get_owned_leg(plan_id, leg_id, current_user.id, db)
    if leg.side == "BUY":
        await cancel_buy_leg(leg, db, decided_by="USER_APP")
        return PlanActionResponse(status="CANCELED", message="매수 대기가 취소되었습니다")
    await reject_sell_leg(leg, db, decided_by="USER_APP")
    return PlanActionResponse(status="REJECTED", message="매도 계획이 거부되었습니다")


@router.post("/{plan_id}/legs/{leg_id}/approve", response_model=PlanActionResponse)
@limiter.limit("5/minute")
async def approve_plan_leg(
    request: Request,
    plan_id: uuid.UUID,
    leg_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """대기중인 매수/매도 계획을 앱에서 즉시 실행한다. 매수는 대기시간을 건너뛰고 바로 체결한다."""
    from app.core.cache_store import get_cache_store

    leg = await _get_owned_leg(plan_id, leg_id, current_user.id, db)
    cache = await get_cache_store()
    label = "매수" if leg.side == "BUY" else "매도"
    approve_fn = approve_buy_leg if leg.side == "BUY" else approve_sell_leg
    execution_id = await approve_fn(leg, db, cache, decided_by="USER_APP")
    if leg.status == APPROVED_STATUS:
        return PlanActionResponse(status="SCHEDULED", message=LOCAL_EXECUTION_MESSAGE)
    # 실행 기록 저장만 실패한 경우 execution_id는 없지만 주문은 나갔다 — leg 상태로 판정(plans/62 A7)
    if execution_id is None and leg.status != "EXECUTED":
        return PlanActionResponse(status="FAILED", message=f"{label} 주문 실행에 실패했습니다")
    return PlanActionResponse(status="EXECUTED", message=leg_executed_message(label, execution_id))


@router.post("/{plan_id}/legs/{leg_id}/retry-fx", response_model=PlanActionResponse)
@limiter.limit("5/minute")
async def retry_fx_plan_leg(
    request: Request,
    plan_id: uuid.UUID,
    leg_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """환전 대기 중인 적립 해외 매수를 다시 시도한다 — 달러가 충분하면 바로 매수(장 마감이면 다음 개장에 예약)."""
    from app.core.cache_store import get_cache_store

    leg = await _get_owned_leg(plan_id, leg_id, current_user.id, db)
    cache = await get_cache_store()
    outcome, execution_id, latest = await retry_fx_waiting_leg(leg, db, cache, decided_by="USER_APP")
    if outcome == "STILL_SHORT":
        required = float(latest.required_usd or 0)
        available = float(latest.available_usd or 0)
        return PlanActionResponse(
            status="STILL_SHORT",
            message=(
                f"달러가 아직 부족합니다 (필요 ${required:,.2f}, 보유 ${available:,.2f}). 환전 후 다시 시도해주세요."
            ),
            required_usd=required,
            available_usd=available,
        )
    if outcome == "SCHEDULED":
        return PlanActionResponse(status="SCHEDULED", message="달러가 확인됐습니다. 미국장이 열리면 매수합니다.")
    if outcome == "LOCAL":
        return PlanActionResponse(
            status="SCHEDULED", message="다시 매수로 돌렸어요. 키움은 로컬 PC 서버가 달러를 확인해 장중에 매수해요."
        )
    if outcome == "FAILED":
        return PlanActionResponse(status="FAILED", message="매수 주문 실행에 실패했습니다")
    return PlanActionResponse(status="EXECUTED", message=leg_executed_message("매수", execution_id))
