"""계좌별 직접 주문 API (plans/208) — 포트폴리오·리밸런싱 없이 계좌 하나에서 종목 하나를 매수/매도한다.

주문 실행은 리밸런싱과 같은 `execute_rebalancing`을 탄다 — 보유 수량·예수금 clamp, 운영 서버 키움 차단,
절세 계좌 해외 매수 차단, 이력 저장(`triggered_by="DIRECT"`, `portfolio_id=None`)이 그대로 적용된다.
장 시간은 막지 않는다(리밸런싱 수동 실행과 같음) — 화면이 `market-status`로 경고만 띄운다.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.api.v1._account_deps import get_owned_account
from app.constants import ORDER_EXECUTABLE_ASSET_TYPES
from app.core.cache_store import get_cache_store
from app.limiter import limiter
from app.models.user import User
from app.schemas.rebalancing import DirectOrderRequest, ExecutionResult, MarketStatus
from app.services.rebalancing.execution_service import execute_rebalancing
from app.utils.cache_keys import TTL_REBALANCING_EXECUTE_CLAIM, rebalancing_execute_claim_key
from app.utils.durable_state import claim_durable
from app.utils.market_hours import is_korean_market_open, is_us_market_open

router = APIRouter(prefix="/orders", tags=["orders"])

DIRECT_TRIGGER = "DIRECT"


@router.get("/market-status", response_model=MarketStatus)
async def get_market_status(current_user: User = Depends(get_current_user)) -> MarketStatus:
    """국내·미국 정규장이 지금 열려 있는지(휴장일 포함) — 주문 화면 경고 표시용."""
    return MarketStatus(kr_open=is_korean_market_open(), us_open=is_us_market_open())


@router.post("/direct", response_model=list[ExecutionResult])
@limiter.limit("5/minute")
async def place_direct_order(
    request: Request,
    body: DirectOrderRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    cache=Depends(get_cache_store),
):
    """선택한 계좌에서 종목 하나를 즉시 매수/매도한다(실주문)."""
    account = await get_owned_account(body.account_id, current_user.id, db)
    if account.asset_type not in ORDER_EXECUTABLE_ASSET_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="KIS·키움·메리츠 연동 계좌만 주문할 수 있습니다.",
        )

    if not await claim_durable(
        db, rebalancing_execute_claim_key(current_user.id, body.idempotency_key), TTL_REBALANCING_EXECUTE_CLAIM
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="이미 접수된 주문입니다. 실행 이력에서 결과를 확인해주세요.",
        )

    results, _execution_id = await execute_rebalancing(
        user_id=current_user.id,
        account_id=body.account_id,
        orders=[body.order],
        db=db,
        cache=cache,
        portfolio_id=None,
        triggered_by=DIRECT_TRIGGER,
        strategy="FULL",
    )
    return results
