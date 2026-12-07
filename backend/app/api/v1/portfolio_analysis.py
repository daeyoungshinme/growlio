"""포트폴리오 API — 전체 계좌 통합 조회."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.api.v1._account_deps import get_owned_account
from app.core.cache_store import get_cache_store
from app.limiter import limiter
from app.models.user import User
from app.schemas.portfolio import DailyChangesResponse, IndexExposureResponse, PortfolioRiskMetrics
from app.services.etf.index_exposure_service import get_index_exposure
from app.services.market_data.daily_change import get_holdings_daily_changes
from app.services.portfolio.portfolio_history_service import get_allocation_history
from app.services.portfolio.portfolio_service import build_portfolio_overview
from app.services.rebalancing.strategy_service import get_rebalancing_strategy
from app.services.risk_service import get_portfolio_risk_metrics

router = APIRouter(prefix="/portfolio", tags=["portfolio"])

# 캐시 키 suffix가 id를 이어 붙인다 — 길이를 묶는다
_MAX_OVERVIEW_ACCOUNT_IDS = 50


@router.get("/allocation-history")
@limiter.limit("20/minute")
async def portfolio_allocation_history(
    request: Request,
    months: int = Query(default=12, ge=3, le=36),
    account_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """월별 자산 유형별 배분 이력 — 최근 N개월. account_id 미지정 시 전체 계좌 통합 기준."""
    cache = await get_cache_store()
    return await get_allocation_history(
        current_user.id,
        db,
        months=months,
        cache=cache,
        account_id=account_id,
    )


@router.get("/overview")
@limiter.limit("10/minute")
async def portfolio_overview(
    request: Request,
    lite: bool = Query(default=False),
    account_id: uuid.UUID | None = Query(default=None),
    account_ids: list[uuid.UUID] | None = Query(default=None, max_length=_MAX_OVERVIEW_ACCOUNT_IDS),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """계좌 자산을 통합해 포트폴리오 현황을 반환한다. account_id 미지정 시 전체 계좌 통합 기준.

    `account_ids`(반복 파라미터)는 여러 계좌를 한 번에 — 포트폴리오 편집기 "보유 종목으로 채우기"가 계좌마다
    따로 부르면 이 라우트 한도(10/분)에 걸린다(plans/161 A). 지정 조회라 합산 제외 계좌도 포함한다.
    """
    if account_id and account_ids:
        raise HTTPException(status_code=400, detail="account_id와 account_ids는 함께 쓸 수 없습니다.")
    cache = await get_cache_store()
    if account_id:
        account_ids = [account_id]
    elif account_ids:
        account_ids = list(dict.fromkeys(account_ids))
    return await build_portfolio_overview(
        current_user.id, db, account_ids=account_ids, cache=cache, lite=lite, exclude_out_of_total=True
    )


@router.get("/daily-changes", response_model=DailyChangesResponse)
@limiter.limit("20/minute")
async def portfolio_daily_changes(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """보유 종목의 전일 대비 등락률 — 종목 현황 화면이 overview와 따로(늦게) 받는다. 대상은 서버가 보유에서 고른다."""
    cache = await get_cache_store()
    return {"items": await get_holdings_daily_changes(current_user.id, db, cache)}


@router.get("/index-exposure", response_model=IndexExposureResponse)
@limiter.limit("10/minute")
async def portfolio_index_exposure(
    request: Request,
    account_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IndexExposureResponse:
    """추종 지수별 비중 — 같은 지수를 추종하는 국내·해외 ETF를 합산. account_id 미지정 시 전체 계좌 통합."""
    if account_id is not None:
        await get_owned_account(account_id, current_user.id, db)
    cache = await get_cache_store()
    account_ids = [account_id] if account_id else None
    return await get_index_exposure(cache, db, current_user.id, account_ids, exclude_out_of_total=True)


# ---------------------------------------------------------------------------
# 위험 분석
# ---------------------------------------------------------------------------


@router.get("/risk", response_model=PortfolioRiskMetrics)
@limiter.limit("5/minute")
async def portfolio_risk(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """전체 계좌 통합 위험 지표 — 원화 기준 VaR·최대 낙폭·S&P500 대비 변동성·베타·지수 쏠림.

    예전 `portfolio_id` 파라미터는 캐시 키에만 쓰이고 계산엔 반영되지 않아(임의 문자열로 캐시 키 무한 생성)
    제거했다(계획 57 C7). 쓰던 호출부도 없었다.
    """
    cache = await get_cache_store()
    return await get_portfolio_risk_metrics(current_user.id, db, cache)


@router.get("/rebalancing-strategy")
@limiter.limit("3/minute")
async def portfolio_rebalancing_strategy(
    request: Request,
    portfolio_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """팩터·프론티어 분석 기반 리밸런싱 전략 제시."""
    cache = await get_cache_store()
    # str 그대로 UUID 컬럼과 비교하면 형식이 틀린 값이 DB 오류 500이 됐다 — 422로 거부한 뒤 문자열로 넘긴다
    return await get_rebalancing_strategy(current_user.id, str(portfolio_id), db, cache)
