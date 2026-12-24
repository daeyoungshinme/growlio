"""연간 투자 결산 (plans/261 E) — 계산만, 저장 없음."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.cache_store import get_cache_store
from app.limiter import limiter
from app.models.user import User
from app.schemas.report import AnnualReportResponse
from app.services.portfolio.annual_report_service import get_annual_report
from app.utils.kst import today_kst

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/annual", response_model=AnnualReportResponse)
@limiter.limit("10/minute")
async def read_annual_report(
    request: Request,
    year: int = Query(..., ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    cache=Depends(get_cache_store),
):
    if year > today_kst().year:
        raise HTTPException(status_code=400, detail="아직 오지 않은 해입니다.")
    return await get_annual_report(current_user.id, year, db, cache)
