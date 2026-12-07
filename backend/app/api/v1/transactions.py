"""입출금 및 배당금 내역 관리 API."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PaginationDep, get_current_user, get_db, get_owned_or_404
from app.api.v1._account_deps import get_owned_account
from app.core.cache_store import get_cache_store
from app.limiter import limiter
from app.models.asset import Transaction
from app.models.user import User
from app.schemas.transaction import TransactionCreate, TransactionResponse, TransactionTotal, TransactionUpdate
from app.services.dividend.ticker_label import resolve_dividend_ticker
from app.utils.cache_invalidation import (
    invalidate_dividend_caches,
    invalidate_tax_action_items_cache,
    invalidate_user_caches,
)
from app.utils.cache_keys import (
    challenge_progress_key,
    dashboard_home_extras_key,
    dashboard_summary_key,
    insights_key,
    monthly_trend_key,
)
from app.utils.kst import today_kst

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.get("", response_model=list[TransactionResponse])
@limiter.limit("60/minute")
async def list_transactions(
    request: Request,
    pagination: PaginationDep,
    account_id: UUID | None = None,
    year: int | None = Query(None, ge=1900, le=2100),
    transaction_type: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Transaction).where(Transaction.user_id == current_user.id)
    if account_id:
        stmt = stmt.where(Transaction.account_id == account_id)
    if year:
        stmt = stmt.where(Transaction.transaction_date.between(date(year, 1, 1), date(year, 12, 31)))
    if transaction_type:
        stmt = stmt.where(Transaction.transaction_type == transaction_type)
    stmt = (
        stmt.order_by(Transaction.transaction_date.desc(), Transaction.created_at.desc(), Transaction.id.desc())
        .offset(pagination.skip)
        .limit(pagination.limit)
    )
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/summary", response_model=list[TransactionTotal])
@limiter.limit("60/minute")
async def summarize_transactions(
    request: Request,
    account_id: UUID | None = None,
    year: int | None = Query(None, ge=1900, le=2100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """계좌·거래 유형별 금액 합계와 건수 — 필터는 목록(`GET /transactions`)과 같다."""
    stmt = select(
        Transaction.account_id,
        Transaction.transaction_type,
        func.coalesce(func.sum(Transaction.amount), 0),
        func.count(Transaction.id),
    ).where(Transaction.user_id == current_user.id)
    if account_id:
        stmt = stmt.where(Transaction.account_id == account_id)
    if year:
        stmt = stmt.where(Transaction.transaction_date.between(date(year, 1, 1), date(year, 12, 31)))
    stmt = stmt.group_by(Transaction.account_id, Transaction.transaction_type)
    rows = (await db.execute(stmt)).all()
    return [
        TransactionTotal(account_id=acc_id, transaction_type=tx_type, total_amount=float(total), count=int(cnt))
        for acc_id, tx_type, total, cnt in rows
    ]


@router.post("", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_transaction(
    request: Request,
    req: TransactionCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if req.account_id is not None:
        await get_owned_account(req.account_id, current_user.id, db)
    ticker, ticker_name = req.ticker, req.ticker_name
    if req.transaction_type == "DIVIDEND":
        ticker, ticker_name = await resolve_dividend_ticker(db, current_user.id, req.account_id, ticker, ticker_name)
    tx = Transaction(
        user_id=current_user.id,
        account_id=req.account_id,
        transaction_type=req.transaction_type,
        amount=req.amount,
        transaction_date=req.transaction_date,
        ticker=ticker,
        ticker_name=ticker_name,
        notes=req.notes,
        fee=req.fee,
    )
    db.add(tx)
    await _commit_or_conflict(db)
    await db.refresh(tx)
    await _invalidate_tx_caches(current_user.id, _tx_year(tx))
    return tx


@router.put("/{tx_id}", response_model=TransactionResponse)
@limiter.limit("30/minute")
async def update_transaction(
    request: Request,
    tx_id: UUID,
    req: TransactionUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    tx = await _get_owned_tx(tx_id, current_user.id, db)
    old_year = _tx_year(tx)
    if req.transaction_type is not None:
        tx.transaction_type = req.transaction_type
    if req.amount is not None:
        tx.amount = req.amount
    if req.transaction_date is not None:
        tx.transaction_date = req.transaction_date
    # 선택 항목은 보낸 값 그대로 반영한다 — null은 "지움"이고, 안 보낸 항목(구버전 APK 포함)만 유지한다
    for field in ("notes", "fee"):
        if field in req.model_fields_set:
            setattr(tx, field, getattr(req, field))
    fields_set = req.model_fields_set
    if "ticker" in fields_set or "ticker_name" in fields_set:
        new_ticker = req.ticker if "ticker" in fields_set else tx.ticker
        # 이름을 안 보낸 구버전 앱이 같은 종목을 다시 보내면 저장된 이름을 지키고, 종목을 바꾸면 새로 찾는다
        if "ticker_name" in fields_set:
            new_name = req.ticker_name
        else:
            new_name = tx.ticker_name if new_ticker == tx.ticker else None
        if tx.transaction_type == "DIVIDEND":
            new_ticker, new_name = await resolve_dividend_ticker(
                db, current_user.id, tx.account_id, new_ticker, new_name
            )
        tx.ticker, tx.ticker_name = new_ticker, new_name
    await _commit_or_conflict(db)
    await db.refresh(tx)
    await _invalidate_tx_caches(current_user.id, old_year, _tx_year(tx))
    return tx


@router.delete("/{tx_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
async def delete_transaction(
    request: Request,
    tx_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    tx = await _get_owned_tx(tx_id, current_user.id, db)
    tx_year = _tx_year(tx)
    await db.delete(tx)
    await db.commit()
    await _invalidate_tx_caches(current_user.id, tx_year)


_DIVIDEND_DUPLICATE_INDEX = "uq_div_account_ticker_date"


async def _commit_or_conflict(db: AsyncSession) -> None:
    """같은 계좌·날짜·종목 배당 중복은 500 대신 409.

    두 입력 폼이 모두 종목코드를 저장해 이제 실제로 걸린다(plans/187)."""
    try:
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        if _DIVIDEND_DUPLICATE_INDEX in str(e.orig):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="같은 날 같은 종목의 배당 기록이 이미 있습니다. 기존 기록의 금액을 수정해 주세요",
            ) from e
        raise


def _tx_year(tx: Transaction) -> int | None:
    return tx.transaction_date.year if tx.transaction_date else None


async def _invalidate_tx_caches(user_id: UUID, *tx_years: int | None) -> None:
    """거래 변경 캐시 무효화 — 배당 종목별 캐시는 연도 키라 올해와 거래 연도(수정이면 옛·새 연도) 모두 지운다."""
    cache = await get_cache_store()
    await invalidate_user_caches(
        cache,
        dashboard_summary_key(user_id),
        dashboard_home_extras_key(user_id),
        monthly_trend_key(user_id),
        challenge_progress_key(user_id),
        # 인사이트는 입금으로 계산하는 대시보드 요약(XIRR)을 쓴다 — 빠뜨리면 입출금을 고쳐도 TTL 동안 옛 수익률
        insights_key(user_id),
    )
    for year in {today_kst().year, *(y for y in tx_years if y is not None)}:
        await invalidate_dividend_caches(cache, user_id, year)
    # 입금·배당은 연금/ISA 납입·금융소득 판정에 들어간다
    await invalidate_tax_action_items_cache(cache, user_id)


async def _get_owned_tx(tx_id: UUID, user_id: UUID, db: AsyncSession) -> Transaction:
    return await get_owned_or_404(db, Transaction, tx_id, user_id)
