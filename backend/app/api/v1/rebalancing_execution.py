"""리밸런싱 실행 API — 주문 실행, 이력 조회."""

import uuid
from collections import defaultdict
from collections.abc import Callable

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, get_db, get_owned_or_404
from app.api.v1._account_deps import get_owned_account
from app.core.cache_store import get_cache_store
from app.exceptions import OrderAlreadyAcceptedError
from app.limiter import limiter
from app.models.asset import RebalancingExecution, RebalancingExecutionResult
from app.models.portfolio import Portfolio
from app.models.user import User
from app.schemas.rebalancing import (
    DirectOrderLine,
    ExecutionPlanOverride,
    ExecutionPlanResult,
    ExecutionRequest,
    ExecutionResult,
    ExecutionTrigger,
    OrderCancelResponse,
    OrderResult,
    RebalancingExecutionDetail,
    RebalancingExecutionSummary,
)
from app.services.rebalancing.execution_service import execute_rebalancing
from app.services.rebalancing.order_cancel_rules import CANCELED, active_account_asset_types, cancel_block_reason
from app.services.rebalancing.order_cancel_service import cancel_execution_order
from app.services.rebalancing.quick_execute_service import (
    QuickExecuteOutcome,
    QuickExecuteStatus,
    quick_execute_plan,
)
from app.utils.cache_keys import TTL_REBALANCING_EXECUTE_CLAIM, rebalancing_execute_claim_key
from app.utils.durable_state import claim_durable

router = APIRouter(prefix="/rebalancing", tags=["rebalancing"])
logger = structlog.get_logger()


def _plan_generated_message(o: QuickExecuteOutcome) -> str:
    if o.email_sent:
        message = f"계획이 생성되어 이메일로 발송되었습니다 — 매수 {o.buy_count}건"
    elif o.has_email:
        message = f"계획이 생성되었지만 이메일 발송에 실패했습니다 — 매수 {o.buy_count}건"
    else:
        message = f"계획이 생성되었습니다 (등록된 이메일이 없어 알림은 발송되지 않았습니다) — 매수 {o.buy_count}건"
    if o.sell_count:
        message += f", 매도 승인대기 {o.sell_count}건"
    return message


def _tax_blocked_message(o: QuickExecuteOutcome) -> str:
    if o.tax_gate is None:
        raise RuntimeError("TAX_BLOCKED outcome without tax_gate")
    return (
        f"매도로 인한 추정 양도세(약 {o.tax_gate.estimated_tax_krw:,.0f}원)가 설정하신 상한"
        f"({o.tax_gate.max_tax_impact_krw:,.0f}원)을 초과해 실행이 보류됩니다. "
        "자동화 설정의 세금영향 상한을 확인해주세요."
    )


def _daily_cap_blocked_message(o: QuickExecuteOutcome) -> str:
    if o.daily_cap is None:
        raise RuntimeError("DAILY_CAP_BLOCKED outcome without daily_cap")
    return (
        f"오늘 자동 실행된 금액(약 {o.daily_cap.today_total_krw:,.0f}원)에 이번 계획 예상 금액"
        f"(약 {o.daily_cap.attempted_value_krw:,.0f}원)을 더하면 설정하신 하루 합산 상한"
        f"({o.daily_cap.cap_krw:,.0f}원)을 초과해 실행이 보류됩니다."
    )


_QUICK_EXECUTE_MESSAGES: dict[QuickExecuteStatus, Callable[[QuickExecuteOutcome], str]] = {
    QuickExecuteStatus.ALREADY_PENDING: lambda _o: (
        "이미 대기중인 계획이 있습니다. 리밸런싱 계획 목록에서 확인해주세요."
    ),
    QuickExecuteStatus.MARKET_BLOCKED: lambda o: (
        "전술 배분이 방어 국면이라 실행이 보류됩니다. 자동화 설정의 '전술 연동'을 확인해주세요."
        if o.tactical_blocked
        else f"현재 시장 위험 신호({o.composite_level})로 인해 실행이 보류됩니다. "
        "자동화 설정의 시장 상황 조건을 확인해주세요."
    ),
    QuickExecuteStatus.TAX_BLOCKED: _tax_blocked_message,
    QuickExecuteStatus.DAILY_CAP_BLOCKED: _daily_cap_blocked_message,
    QuickExecuteStatus.GENERATION_IN_PROGRESS: lambda _o: "다른 요청이 이미 처리 중입니다. 잠시 후 다시 시도해주세요.",
    QuickExecuteStatus.USD_RATE_UNAVAILABLE: lambda _o: (
        "환율을 불러오지 못해 해외 주문 수량을 계산할 수 없습니다. 잠시 후 다시 시도해주세요."
    ),
    QuickExecuteStatus.SYNC_REQUIRED: lambda o: (
        f"{o.sync_account_name} 계좌의 최근 주문이 아직 잔고에 반영되지 않았습니다. "
        "계좌를 동기화한 뒤 다시 실행해주세요. 같은 주문이 두 번 나가는 것을 막기 위한 확인입니다."
    ),
    QuickExecuteStatus.NO_DRIFT: lambda _o: "포트폴리오가 이미 균형을 이루고 있거나 실행할 주문이 없습니다.",
    QuickExecuteStatus.PLAN_GENERATED: _plan_generated_message,
}


@router.post("/portfolios/{portfolio_id}/execute", response_model=list[ExecutionResult])
@limiter.limit("2/minute")
async def execute_portfolio_rebalancing(
    request: Request,
    portfolio_id: uuid.UUID,
    body: ExecutionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    cache=Depends(get_cache_store),
):
    """선택된 주문 항목을 KIS API를 통해 실제로 매수/매도 실행한다."""
    await get_owned_or_404(db, Portfolio, portfolio_id, current_user.id, "포트폴리오를 찾을 수 없습니다")
    if body.account_id:
        await get_owned_account(body.account_id, current_user.id, db)

    if body.idempotency_key and not await claim_durable(
        db, rebalancing_execute_claim_key(current_user.id, body.idempotency_key), TTL_REBALANCING_EXECUTE_CLAIM
    ):
        raise OrderAlreadyAcceptedError()

    results, _execution_id = await execute_rebalancing(
        user_id=current_user.id,
        account_id=body.account_id,
        orders=body.orders,
        db=db,
        cache=cache,
        portfolio_id=portfolio_id,
        triggered_by="MANUAL",
        strategy=getattr(body, "strategy", "FULL") or "FULL",
    )
    return results


@router.post(
    "/portfolios/{portfolio_id}/quick-execute",
    response_model=ExecutionPlanResult,
    summary="리밸런싱 대기 계획 생성 (즉시 체결 아님)",
)
@limiter.limit("2/minute")
async def create_rebalancing_execution_plan(
    request: Request,
    portfolio_id: uuid.UUID,
    body: ExecutionPlanOverride | None = None,
    account_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    cache=Depends(get_cache_store),
):
    """저장된(또는 화면 미저장) 자동화 알림 설정 기준으로 지금 바로 대기 플랜을 생성한다.

    실제 스케줄 AUTO 실행과 동일한 파이프라인(드리프트 분석 → 대기 플랜 생성 → 계획 안내
    이메일 발송)을 태운다 — 즉시 체결이 아니라 매수는 대기시간 후 자동 실행, 매도는 이메일
    승인이 필요하다. `body`에 값이 있으면 저장된 설정 대신 화면에서 선택한 값을 우선 사용한다.
    `alert_scope == PER_ACCOUNT`인 포트폴리오는 쿼리파라미터 `account_id`로 어느 계좌 전용
    알림 행을 실행할지 반드시 지정해야 한다.
    """
    outcome = await quick_execute_plan(
        portfolio_id,
        account_id,
        body,
        current_user.id,
        db,
        cache,
        verify_account_owned=lambda acc_id: get_owned_account(acc_id, current_user.id, db),
    )
    return ExecutionPlanResult(
        status=outcome.status.value,
        message=_QUICK_EXECUTE_MESSAGES[outcome.status](outcome),
        email_sent=outcome.email_sent,
        plan_id=outcome.plan_id,
        buy_count=outcome.buy_count,
        sell_count=outcome.sell_count,
    )


@router.get("/history", response_model=list[RebalancingExecutionSummary])
@limiter.limit("20/minute")
async def get_rebalancing_history(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    skip: int = Query(default=0, ge=0),
    triggered_by: ExecutionTrigger | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """리밸런싱 실행 이력 목록을 반환한다 (최신순). `skip`으로 다음 페이지를 이어 받는다.

    `triggered_by`로 수동·자동·직접 주문만 거를 수 있고, 직접 주문 행에는 주문 한 줄 요약(`direct_order`)을 붙인다.
    """
    result = await db.execute(
        select(RebalancingExecution)
        .where(
            RebalancingExecution.user_id == current_user.id,
            *([RebalancingExecution.triggered_by == triggered_by] if triggered_by else []),
        )
        .order_by(desc(RebalancingExecution.executed_at))
        .offset(skip)
        .limit(limit)
    )
    executions = list(result.scalars().all())
    summaries = [RebalancingExecutionSummary.model_validate(e) for e in executions]
    direct_ids = [e.id for e in executions if e.triggered_by == "DIRECT"]
    if direct_ids:
        lines = await _direct_order_lines(db, direct_ids)
        for summary in summaries:
            summary.direct_order = lines.get(summary.id)
    return summaries


async def _direct_order_lines(db: AsyncSession, execution_ids: list[uuid.UUID]) -> dict[uuid.UUID, DirectOrderLine]:
    """직접 주문 실행별 첫 주문 행(직접 주문은 한 건) — 목록 한 번에 한 쿼리."""
    rows = (
        (
            await db.execute(
                select(RebalancingExecutionResult).where(RebalancingExecutionResult.execution_id.in_(execution_ids))
            )
        )
        .scalars()
        .all()
    )
    lines: dict[uuid.UUID, DirectOrderLine] = {}
    for r in rows:
        lines.setdefault(
            r.execution_id,
            DirectOrderLine(ticker=r.ticker, name=r.name, action=r.action, quantity=r.quantity),
        )
    return lines


@router.get("/history/{execution_id}", response_model=RebalancingExecutionDetail)
@limiter.limit("30/minute")
async def get_rebalancing_execution_detail(
    request: Request,
    execution_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """리밸런싱 실행 이력 상세 (주문 결과 포함)."""
    result = await db.execute(
        select(RebalancingExecution)
        .options(selectinload(RebalancingExecution.result_items))
        .where(
            RebalancingExecution.id == execution_id,
            RebalancingExecution.user_id == current_user.id,
        )
    )
    execution = result.scalar_one_or_none()
    if not execution:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="실행 이력을 찾을 수 없습니다")

    detail = RebalancingExecutionDetail.model_validate(execution)
    if execution.result_items:
        asset_types = await active_account_asset_types(
            db, current_user.id, (ri.account_id for ri in execution.result_items)
        )
        by_account: dict[str, dict] = defaultdict(
            lambda: {"orders": [], "is_mock": False, "account_name": "", "executed_at": ""}
        )
        for ri in execution.result_items:
            key = ri.account_id or ""
            by_account[key]["account_name"] = ri.account_name or ""
            by_account[key]["is_mock"] = ri.is_mock
            by_account[key]["executed_at"] = execution.executed_at.isoformat()
            by_account[key]["orders"].append(
                OrderResult(
                    ticker=ri.ticker or "",
                    name=ri.name or "",
                    market=ri.market or "",
                    side=ri.action,
                    quantity=ri.quantity or 0,
                    status=ri.status,
                    order_no=ri.order_no,
                    error_msg=ri.error_message,
                    order_type=ri.order_type,
                    price=ri.price,
                    result_id=ri.id,
                    cancel_status=ri.cancel_status,
                    cancel_message=ri.cancel_message,
                    cancelable=cancel_block_reason(ri, execution.executed_at, asset_types.get(key)) is None,
                )
            )
        detail.results = [
            ExecutionResult(
                account_id=acc_id,
                account_name=data["account_name"],
                is_mock=data["is_mock"],
                orders=data["orders"],
                success_count=sum(1 for o in data["orders"] if o.status == "SUCCESS"),
                fail_count=sum(1 for o in data["orders"] if o.status == "FAILED"),
                executed_at=data["executed_at"],
            )
            for acc_id, data in by_account.items()
        ]
    return detail


@router.post("/history/results/{result_id}/cancel", response_model=OrderCancelResponse)
@limiter.limit("10/minute")
async def cancel_rebalancing_order(
    request: Request,
    result_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    cache=Depends(get_cache_store),
):
    """실행 이력의 주문 한 건에서 아직 체결되지 않은 수량을 취소한다(이미 체결된 수량은 취소되지 않음)."""
    row = await cancel_execution_order(current_user.id, result_id, db, cache)
    if row.cancel_status == CANCELED:
        return OrderCancelResponse(
            result_id=row.id, cancel_status=CANCELED, cancel_message=None, message="미체결 수량이 취소되었습니다."
        )
    reason = row.cancel_message or "증권사가 거부했습니다."
    return OrderCancelResponse(
        result_id=row.id,
        cancel_status=row.cancel_status or "",
        cancel_message=reason,
        message=f"취소하지 못했습니다: {reason}",
    )
