"""화면 사용 기록 (plans/158 C) — 어떤 화면·도구를 실제로 쓰는지 보고 정리 결정을 내리기 위한 내부 계측."""

from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.limiter import limiter
from app.models.user import User
from app.schemas.usage import UsageReport, UsageSummaryItem, UsageSummaryResponse
from app.services.usage_service import record_usage, summarize_usage

router = APIRouter(prefix="/usage", tags=["usage"])


@router.post("", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
async def report_usage(
    request: Request,
    body: UsageReport,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """프론트가 모아 둔 화면별 횟수를 오늘(KST) 행에 더한다."""
    counts: Counter[str] = Counter()
    for event in body.events:
        counts[event.screen] += event.count
    await record_usage(db, current_user.id, dict(counts))


@router.get("/summary", response_model=UsageSummaryResponse)
@limiter.limit("30/minute")
async def get_usage_summary(
    request: Request,
    days: int = Query(30, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await summarize_usage(db, current_user.id, days)
    return UsageSummaryResponse(
        days=days,
        items=[UsageSummaryItem(screen=s, total=t, days_used=d, last_day=last) for s, t, d, last in rows],
    )
