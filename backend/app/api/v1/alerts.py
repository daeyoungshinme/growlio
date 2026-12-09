"""알림 API — 환율/리밸런싱/주가 알림 집계 + 이력 조회."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.api.v1 import exchange_rate_alerts, rebalancing_alerts, stock_price_alerts
from app.limiter import limiter
from app.models.user import User
from app.schemas.alert import AlertHistoryItem
from app.services.alerts.alert_service import list_alert_history as _list_alert_history

router = APIRouter(prefix="/alerts", tags=["alerts"])

router.include_router(exchange_rate_alerts.router)
router.include_router(rebalancing_alerts.router)
router.include_router(stock_price_alerts.router)


@router.get("/history", response_model=list[AlertHistoryItem])
@limiter.limit("30/minute")
async def list_alert_history(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    alert_type: str | None = Query(None, min_length=1, max_length=40),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """알림 발송 이력 조회 (최신순). `alert_type`을 주면 그 유형만."""
    return await _list_alert_history(current_user.id, db, skip=skip, limit=limit, alert_type=alert_type)
