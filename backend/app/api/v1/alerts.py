"""알림 API — 환율/리밸런싱/주가 알림 집계 + 이력 조회."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.api.v1 import exchange_rate_alerts, rebalancing_alerts, stock_price_alerts
from app.limiter import limiter
from app.models.user import User
from app.schemas.alert import AlertHistoryItem, AlertSeenResponse, AlertUnreadCount
from app.services.alerts.alert_inbox_service import count_unread, list_inbox, mark_seen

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
    """알림 발송 이력 조회 (최신순). `alert_type`을 주면 그 유형만. 행마다 `unread`(마지막 확인 뒤에 온 알림)."""
    return await list_inbox(current_user.id, db, skip=skip, limit=limit, alert_type=alert_type)


@router.get("/unread-count", response_model=AlertUnreadCount)
@limiter.limit("30/minute")
async def get_unread_count(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """새 알림 수(배지용, 최대 100)."""
    return {"count": await count_unread(current_user.id, db)}


@router.post("/seen", response_model=AlertSeenResponse)
@limiter.limit("30/minute")
async def mark_alerts_seen(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """수신함을 열었다 — 지금까지 온 알림을 모두 확인한 것으로."""
    return {"seen_at": await mark_seen(current_user.id, db)}
