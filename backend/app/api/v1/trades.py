"""매매 기록 CRUD + 기간별(월/연) 매수·매도 조회 + 추정 확정 API."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PaginationDep, get_current_user, get_db, get_owned_or_404
from app.api.v1._account_deps import get_owned_account
from app.core.cache_store import get_cache_store
from app.limiter import limiter
from app.models.trade import TradeRecord
from app.models.user import User
from app.schemas.trade import (
    TRADE_CLEARABLE_FIELDS,
    EstimateConfirmRequest,
    EstimateConfirmResponse,
    PeriodPurchaseSummary,
    SellTaxRateResponse,
    TradeCreate,
    TradeResponse,
    TradeUpdate,
)
from app.services.portfolio.period_purchase_service import confirm_estimates, get_period_purchases, resolve_period
from app.services.tax.securities_transaction_tax import is_sell_taxable, sell_tax_rate_bp
from app.utils.cache_invalidation import invalidate_tax_overseas_caches, invalidate_user_caches
from app.utils.cache_keys import insights_key
from app.utils.kst import today_kst

router = APIRouter(prefix="/trades", tags=["trades"])


@router.get("/period-summary", response_model=PeriodPurchaseSummary)
@limiter.limit("30/minute")
async def period_summary(
    request: Request,
    period: Literal["month", "year"] = "month",
    year: int | None = Query(None, ge=2000, le=2100),
    month: int | None = Query(None, ge=1, le=12),
    account_id: UUID | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    today = today_kst()
    year = year or today.year
    if period == "month" and month is None:
        month = today.month if year == today.year else 12
    if account_id:
        await get_owned_account(account_id, current_user.id, db)
    start, end = resolve_period(period, year, month)
    if start > today:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="미래 기간은 조회할 수 없습니다")
    return await get_period_purchases(db, current_user.id, start, end, today, account_id)


@router.get("/sell-tax-rate", response_model=SellTaxRateResponse)
@limiter.limit("60/minute")
async def sell_tax_rate(
    request: Request,
    trade_date: date,
    market: str = Query(min_length=1, max_length=20),
    name: str = Query("", max_length=200),
    current_user: User = Depends(get_current_user),
):
    """국내 주식 매도의 증권거래세율 — 매매 기록 창의 수수료·세금 자동 계산(plans/237)."""
    if not date(2000, 1, 1) <= trade_date <= today_kst():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="거래일을 확인해주세요")
    return SellTaxRateResponse(rate_bp=sell_tax_rate_bp(trade_date), taxable=is_sell_taxable(market, name))


@router.get("", response_model=list[TradeResponse])
@limiter.limit("60/minute")
async def list_trades(
    request: Request,
    pagination: PaginationDep,
    account_id: UUID | None = None,
    ticker: str | None = None,
    market: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(TradeRecord).where(TradeRecord.user_id == current_user.id)
    if account_id:
        stmt = stmt.where(TradeRecord.account_id == account_id)
    if ticker:
        stmt = stmt.where(TradeRecord.ticker == ticker)
    if market:
        stmt = stmt.where(TradeRecord.market == market)
    stmt = (
        stmt.order_by(TradeRecord.trade_date.desc(), TradeRecord.created_at.desc(), TradeRecord.id.desc())
        .offset(pagination.skip)
        .limit(pagination.limit)
    )
    result = await db.execute(stmt)
    return result.scalars().all()


@router.post("", response_model=TradeResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_trade(
    request: Request,
    req: TradeCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await get_owned_account(req.account_id, current_user.id, db)
    trade = TradeRecord(
        user_id=current_user.id,
        account_id=req.account_id,
        side=req.side,
        ticker=req.ticker.strip().upper(),
        market=req.market,
        name=req.name,
        qty=req.qty,
        price_krw=req.price_krw,
        price_usd=req.price_usd,
        fee=req.fee,
        trade_date=req.trade_date,
        notes=req.notes,
    )
    db.add(trade)
    await db.commit()
    await _invalidate_trade_caches(current_user.id)
    await db.refresh(trade)
    return trade


@router.post("/confirm-estimates", response_model=EstimateConfirmResponse)
@limiter.limit("30/minute")
async def confirm_trade_estimates(
    request: Request,
    req: EstimateConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    for account_id in {i.account_id for i in req.items}:
        await get_owned_account(account_id, current_user.id, db)
    created, skipped = await confirm_estimates(db, current_user.id, req.items, today_kst())
    if created:
        await _invalidate_trade_caches(current_user.id)
    return EstimateConfirmResponse(created=created, skipped=skipped)


@router.put("/{trade_id}", response_model=TradeResponse)
@limiter.limit("30/minute")
async def update_trade(
    request: Request,
    trade_id: UUID,
    req: TradeUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    trade = await get_owned_or_404(db, TradeRecord, trade_id, current_user.id, "매매 기록을 찾을 수 없습니다")
    for field_name, value in req.model_dump(exclude_unset=True).items():
        if value is not None or field_name in TRADE_CLEARABLE_FIELDS:
            setattr(trade, field_name, value)
    # 원화 단가만 바꾼 수정(옛 앱·원화 입력) — 남은 달러 단가는 더는 이 기록의 단가가 아니다
    if req.price_krw is not None and "price_usd" not in req.model_fields_set:
        trade.price_usd = None
    await db.commit()
    await _invalidate_trade_caches(current_user.id)
    await db.refresh(trade)
    return trade


@router.delete("/{trade_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
async def delete_trade(
    request: Request,
    trade_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    trade = await get_owned_or_404(db, TradeRecord, trade_id, current_user.id, "매매 기록을 찾을 수 없습니다")
    await db.delete(trade)
    await db.commit()
    await _invalidate_trade_caches(current_user.id)


async def _invalidate_trade_caches(user_id: UUID) -> None:
    # 해외 SELL 기록은 미지원 계좌(키움·토스·수기)의 올해 실현손익이 된다
    # — 양도세 요약·절세 액션과 절세 인사이트(같은 실현손익 사용)가 1시간 캐시에 묶이지 않게 지운다
    cache = await get_cache_store()
    await invalidate_tax_overseas_caches(cache, user_id)
    await invalidate_user_caches(cache, insights_key(user_id))
