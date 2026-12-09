"""자매 앱(nestlio) 등 외부 서비스가 같은 Supabase 프로젝트의 사용자 JWT로 호출하는
엔드포인트. growlio 자체 프론트엔드는 이 라우터를 사용하지 않는다.

계좌 조회(GET /accounts)는 읽기전용이지만, POST /transactions는 nestlio의 "저축/투자"
가계부 내역을 growlio 입출금 내역(Transaction)에 그대로 반영하고, 수동(MANUAL) 계좌라면
예수금(deposit_krw)까지 합산하는 쓰기 엔드포인트다 — KIS/키움처럼 자동 연동된 계좌는 다음
브로커 동기화가 deposit_krw를 실제 값으로 덮어쓰므로 여기서는 건드리지 않는다(이중 반영 방지).

GET /real-estate는 부동산 계좌의 시세(market_value_krw)와 담보대출 잔액(mortgage_balance_krw)을
분리해서 반환한다 — GET /accounts는 부동산도 담보대출을 뺀 순액 하나만 주므로, nestlio가
"자산 항목"과 "대출 항목"을 각각 등록하려면 이 엔드포인트가 필요하다.

GET /performance는 growlio 대시보드가 계산한 수익률 KPI(XIRR·연환산·누적, 목표 수익률과의 차이, 연 납입
달성률)를 읽기전용으로 노출하고, GET /goal-feasibility는 nestlio 재무목표 하나(현재 금액·목표 금액·남은 개월·월
적립액)에 대해 필요 연수익률과 가정 수익률별 필요 월 적립액을 역산한다 — nestlio가 선형 계산만으로는 보여줄 수 없는
"투자 수익을 반영하면 언제/얼마" 판단을 growlio의 계산으로 채우기 위함. GET /accounts는 스냅샷의 원금
(invested_amount_krw)·평가손익(unrealized_pnl_krw)도 함께 준다(nestlio가 "모은 돈 vs 시장이 벌어준 돈"을 분리).

POST /transactions는 `external_ref`(nestlio가 거래·동작마다 만든 키)를 받으면 멱등이다 — 같은 키로 다시 보내면 새로
기록하지 않고 기존 내역을 `duplicate=True`로 돌려준다(nestlio의 재전송 큐가 안전하게 재시도하도록).
GET /net-deposits는 계좌별 월 순입금에서 nestlio가 넣은 내역(external_ref 접두사)을 빼, 증권사에서 growlio로 직접
들어온 입금만 돌려준다. GET /net-worth-history는 대시보드 월별 총자산 추이(최근 12개월)를, GET /account-performance는
지정한 계좌만의 XIRR을 준다 — /performance는 사용자 전체 계좌 기준이다.

GET /goal은 사용자가 growlio 설정에서 입력한 투자목표(목표금액/목표수익률/연 납입목표 등)를
읽기전용으로 노출한다 — nestlio가 재무목표를 새로 만들 때 이 값으로 폼을 미리 채워준다.
대시보드 요약의 목표 진행 상황(부동산 제외 투자자산·달성률 등)도 함께 주는데, nestlio "부부 통합 목표"가
부부 각자의 growlio 목표를 합산하는 데 쓴다(nestlio는 배우자 JWT가 없어 각자 접속할 때 값을 저장해 둔다).
"""

from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.api.v1._account_deps import get_owned_account as _get_owned_account
from app.core.cache_store import get_cache_store
from app.core.job_runner import report_handled_failure
from app.enums import AssetType, DataSource, TransactionType
from app.limiter import limiter
from app.models.asset import Transaction
from app.models.user import User
from app.schemas.external import (
    ExternalAccountBalance,
    ExternalAccountPerformance,
    ExternalGoalSettings,
    ExternalNetDeposit,
    ExternalNetWorthPoint,
    ExternalPerformance,
    ExternalRealEstateItem,
    ExternalTransactionCreate,
    ExternalTransactionResult,
)
from app.schemas.invest import GoalFeasibilityPreview
from app.services._settings_queries import get_settings_row
from app.services.accounts.asset_service import list_accounts as _list_accounts
from app.services.accounts.snapshot_service import (
    get_latest_snapshot_with_positions,
    get_latest_snapshots_by_account,
    upsert_snapshot,
    write_manual_deposit_snapshot,
)
from app.services.accounts.transaction_import_service import claim_broker_row_for_external
from app.services.external_queries import (
    account_scoped_performance,
    find_by_external_ref,
    monthly_net_deposits_by_account,
)
from app.services.goal.goal_return_solver import build_feasibility_preview
from app.services.portfolio.asset_aggregator import get_dashboard_summary, get_monthly_trend
from app.utils.cache_invalidation import invalidate_asset_account_caches
from app.utils.currency import require_live_usd_krw
from app.utils.kst import KST, today_kst
from app.utils.numbers import opt_float

router = APIRouter(prefix="/external", tags=["external"])
logger = structlog.get_logger()

# 목표 실제 수익률 후보 — 앞에서부터 처음 있는 값(요약 키, nestlio에 알리는 지표 이름)
_ACTUAL_RETURN_SOURCES = (
    ("xirr_pct", "xirr"),
    ("annual_return_pct", "annualized"),
    ("cumulative_return_pct", "cumulative"),
)


@router.get("/accounts", response_model=list[ExternalAccountBalance])
@limiter.limit("20/minute")
async def list_account_balances(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """현재 사용자의 활성 계좌별 최신 평가액(KRW)을 반환한다.

    KIS/키움 실시간 재동기화를 트리거하지 않고, 매일 적재되는 스냅샷(`AssetSnapshot.amount_krw`)
    중 계좌별 최신 값을 그대로 돌려준다 — growlio 자체 조회 API와 달리 이 엔드포인트는
    외부 서비스가 자유 빈도로 호출할 수 있어야 하므로 평가 비용이 드는 실시간 재계산을 피한다.
    """
    accounts = await _list_accounts(current_user.id, db, skip=0, limit=200)
    # 외부 서비스가 자유 빈도로 부르는 엔드포인트라 계좌 수만큼 쿼리하지 않는다(최대 200)
    latest_by_account = await get_latest_snapshots_by_account(db, [a.id for a in accounts])
    result: list[ExternalAccountBalance] = []
    for account in accounts:
        latest_snap = latest_by_account.get(account.id)
        invested = pnl = None
        if latest_snap is not None:
            value = latest_snap.amount_krw
            as_of = latest_snap.snapshot_date
            invested = latest_snap.invested_amount
            pnl = latest_snap.unrealized_pnl
        else:
            value = account.manual_amount or 0
            as_of = None
        result.append(
            ExternalAccountBalance(
                id=str(account.id),
                name=account.name,
                asset_type=account.asset_type,
                current_value_krw=value,
                as_of=as_of,
                invested_amount_krw=opt_float(invested),
                unrealized_pnl_krw=opt_float(pnl),
                include_in_total=account.include_in_total is not False,
            )
        )
    return result


@router.get("/performance", response_model=ExternalPerformance)
@limiter.limit("20/minute")
async def get_performance(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """growlio 대시보드가 계산한 수익률 KPI만 추려 준다(대시보드 요약 캐시를 그대로 재사용 — 추가 계산 없음).
    nestlio는 이 실적 수익률을 목표의 "필요 수익률"(GET /goal-feasibility)과 나란히 보여준다."""
    cache = await get_cache_store()
    summary = await get_dashboard_summary(current_user.id, db, cache)
    return ExternalPerformance(**{field: summary.get(field) for field in ExternalPerformance.model_fields})


@router.get("/goal-feasibility", response_model=GoalFeasibilityPreview)
@limiter.limit("30/minute")
async def get_external_goal_feasibility(
    request: Request,
    goal_amount: float = Query(..., gt=0),
    current_amount: float = Query(..., ge=0),
    n_months: int = Query(..., ge=0, le=600),
    monthly_deposit_amount: float = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
):
    """nestlio 재무목표 하나의 달성 가능성 — 현재 금액·목표 금액·남은 개월·월 적립액으로 필요 연수익률과
    가정 수익률(보수/중립/공격)별 필요 월 적립액을 역산한다. `/invest/goal-feasibility`와 계산은 같고
    (build_feasibility_preview), 현재 자산과 기간을 growlio 총자산·목표 연말 대신 호출자가 넘긴 값으로 쓴다.
    아무것도 저장하지 않는다."""
    return build_feasibility_preview(current_amount, goal_amount, n_months, monthly_deposit_amount)


@router.get("/real-estate", response_model=list[ExternalRealEstateItem])
@limiter.limit("20/minute")
async def list_real_estate_items(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """현재 사용자의 활성 부동산 계좌를 시세/담보대출 분리 형태로 반환한다.

    GET /accounts는 부동산도 담보대출을 뺀 순액(net) 하나만 주지만, nestlio가 "자산 항목"과
    "대출 항목"을 각각 등록하려면 원본 시세와 대출잔액이 따로 필요하다.
    """
    accounts = await _list_accounts(current_user.id, db, skip=0, limit=200)
    result: list[ExternalRealEstateItem] = []
    for account in accounts:
        if account.asset_type != AssetType.REAL_ESTATE:
            continue
        details = account.real_estate_details or {}
        market_value = float(account.manual_amount or 0)
        mortgage = float(details.get("mortgage_balance_krw", 0) or 0)
        result.append(
            ExternalRealEstateItem(
                id=str(account.id),
                name=account.name,
                address=details.get("address"),
                property_type=details.get("property_type"),
                market_value_krw=market_value,
                mortgage_balance_krw=mortgage,
                net_equity_krw=market_value - mortgage,
                purchase_price_krw=details.get("purchase_price_krw"),
                purchase_date=details.get("purchase_date"),
                as_of=account.manual_updated_at.astimezone(KST).date() if account.manual_updated_at else None,
            )
        )
    return result


@router.get("/goal", response_model=ExternalGoalSettings)
@limiter.limit("20/minute")
async def get_investment_goal(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """사용자가 growlio에 설정한 투자목표 + 그 진행 상황. nestlio는 설정값으로 재무목표 폼을 미리 채우고,
    진행 상황(부동산 제외 투자자산·달성률·올해 입금·추정 배당·실제 수익률)은 "부부 통합 목표"에 부부 각자의
    growlio 목표로 저장해 합산한다. 진행 상황은 대시보드 요약 캐시를 재사용하고, 실패하면 그 필드만 비운다.

    포트폴리오 구성용 필드(candidate_tickers, risk_tolerance 등)는 목표 진행상황
    모니터링과 무관해 내려주지 않는다.
    """
    row = await get_settings_row(db, current_user.id)
    if row is None or row.goal_amount is None:
        return ExternalGoalSettings(is_configured=False)
    progress: dict = {}
    try:
        summary = await get_dashboard_summary(current_user.id, db, await get_cache_store())
        basis, actual_return = next(
            ((basis, summary[key]) for key, basis in _ACTUAL_RETURN_SOURCES if summary.get(key) is not None),
            (None, None),
        )
        progress = {
            "investable_assets_krw": summary.get("investable_assets_krw"),
            "goal_achievement_pct": summary.get("goal_achievement_pct"),
            "annual_deposit_current": summary.get("annual_deposit_current"),
            "estimated_annual_dividend": summary.get("estimated_annual_dividends"),
            "actual_return_pct": actual_return,
            "actual_return_basis": basis,
        }
    except Exception as e:
        # 진행 상황은 부가 정보 — 요약 계산이 실패해도 목표 설정값(폼 프리필)은 내려준다. 다만 실패가 조용히 묻히면
        # nestlio 부부 목표 진행률이 계속 비므로 Sentry에 남긴다(plans/116 B4, insight_service와 같은 방식).
        report_handled_failure("external_goal_progress_unavailable", e, user_id=str(current_user.id))
    return ExternalGoalSettings(
        is_configured=True,
        goal_amount=float(row.goal_amount),
        goal_annual_return_pct=opt_float(row.goal_annual_return_pct),
        goal_start_date=row.goal_start_date,
        goal_initial_amount=opt_float(row.goal_initial_amount),
        annual_deposit_goal=opt_float(row.annual_deposit_goal),
        annual_dividend_goal=opt_float(row.annual_dividend_goal),
        monthly_deposit_amount=opt_float(row.monthly_deposit_amount),
        retirement_target_year=row.retirement_target_year,
        **progress,
    )


def _duplicate_result(tx: Transaction, req: ExternalTransactionCreate) -> ExternalTransactionResult:
    # 응답 규약(201·duplicate=True)은 유지하되, 같은 키에 다른 내용이 오면 호출측 키 생성 버그일 수 있어 흔적을 남긴다.
    mismatched = [
        name
        for name, stored, sent in (
            ("account_id", getattr(tx, "account_id", None), req.account_id),
            ("transaction_type", getattr(tx, "transaction_type", None), req.transaction_type),
            ("transaction_date", getattr(tx, "transaction_date", None), req.transaction_date),
        )
        if stored is not None and stored != sent
    ]
    stored_amount = getattr(tx, "amount", None)
    if stored_amount is not None and float(stored_amount) != req.amount:
        mismatched.append("amount")
    if mismatched:
        logger.warning(
            "external_tx_idempotency_payload_mismatch",
            transaction_id=str(tx.id),
            external_ref=req.external_ref,
            fields=mismatched,
        )
    return ExternalTransactionResult(transaction_id=str(tx.id), deposit_krw_adjusted=False, duplicate=True)


@router.post("/transactions", response_model=ExternalTransactionResult, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_external_transaction(
    request: Request,
    req: ExternalTransactionCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """nestlio 가계부의 "저축/투자" 내역을 growlio 입출금 내역에 반영한다.

    DEPOSIT/WITHDRAWAL만 허용한다(DIVIDEND는 growlio 자체 배당 기능의 영역이라 이 경로로 들어오지 않는다).
    수동(MANUAL) 계좌는 잔액까지 함께 갱신하고 오늘자 스냅샷을 재계산한다 — 보유종목·예수금 계좌는 예수금
    (`PUT /assets/{account_id}`의 예수금 수정과 같은 계산), 금액 직접 입력 계좌는 manual_amount를 고친다.
    부동산은 시세가 기준이라 내역만 기록한다. KIS/키움 자동
    연동 계좌는 내역만 기록하고 예수금은 다음 브로커 동기화가 채우도록 그대로 둔다.
    """
    if req.transaction_type not in (TransactionType.DEPOSIT, TransactionType.WITHDRAWAL):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "transaction_type은 DEPOSIT 또는 WITHDRAWAL만 허용합니다.")

    # 멱등 조회가 계좌 확인보다 먼저다 — 첫 요청 뒤 계좌가 삭제(비활성)돼도 재시도는 404가 아니라 중복 응답이어야 한다.
    if req.external_ref is not None:
        existing = await find_by_external_ref(db, current_user.id, req.external_ref)
        if existing is not None:
            return _duplicate_result(existing, req)
    account = await _get_owned_account(req.account_id, current_user.id, db)
    if account.tx_import_enabled and req.external_ref is not None:
        # 증권사 거래내역에서 이미 가져온 같은 입출금 — 새로 만들면 두 번 잡힌다. 그 행에 nestlio 키를 붙여
        # /external/net-deposits의 "nestlio가 아는 입금" 필터가 그대로 맞게 한다(plans/203)
        broker_row = await claim_broker_row_for_external(
            db, account.id, req.transaction_type, req.amount, req.transaction_date
        )
        if broker_row is not None:
            broker_row.external_ref = req.external_ref
            await db.commit()
            return ExternalTransactionResult(
                transaction_id=str(broker_row.id), deposit_krw_adjusted=False, duplicate=True
            )
    if account.data_source == DataSource.MANUAL:
        # 예수금을 읽고 더해 쓰므로 동시 입금이 겹치면 한쪽 금액이 사라진다 — 계좌 행을 잠그고 최신 값을 읽는다
        await db.refresh(account, with_for_update=True)

    tx = Transaction(
        user_id=current_user.id,
        account_id=account.id,
        transaction_type=req.transaction_type,
        amount=req.amount,
        transaction_date=req.transaction_date,
        notes=req.notes or "nestlio 가계부 저축/투자 내역에서 자동 기록",
        external_ref=req.external_ref,
    )
    db.add(tx)

    deposit_krw_adjusted = False
    if account.data_source == DataSource.MANUAL and account.asset_type != AssetType.REAL_ESTATE:
        # 부동산은 사용자가 입력한 시세가 기준이라 내역만 기록한다.
        delta = req.amount if req.transaction_type == TransactionType.DEPOSIT else -req.amount
        latest_snap, pos_list = await get_latest_snapshot_with_positions(db, account.id)
        # manual_updated_at은 찍지 않는다 — 차액만 옮긴 잔액은 사용자가 확인한 값이 아니다(낙폭 추매 여윳돈이 아직 안 뺀
        # 추매를 반영된 것으로 보게 된다, plans/177 A1)
        # 잔액 출처는 ManualProvider와 같은 순서로 판정한다 — 보유종목·예수금이 있으면 예수금, 아니면 manual_amount.
        # manual_amount 계좌의 예수금을 건드리면 오늘 스냅샷이 입금액만 남고 이후 동기화도 예수금을 잔액으로
        # 써서 기존 잔액이 사라졌다(plans/116 B2).
        if pos_list or account.deposit_krw is not None or account.deposit_usd is not None:
            deposit_krw_adjusted = True
            account.deposit_krw = float(account.deposit_krw or 0) + delta
            cache = await get_cache_store()
            usd_rate = await require_live_usd_krw(cache) if account.deposit_usd else 1.0
            await write_manual_deposit_snapshot(
                db, account, latest_snap=latest_snap, positions=pos_list, usd_rate=usd_rate
            )
        else:
            account.manual_amount = float(account.manual_amount or 0) + delta
            await upsert_snapshot(
                db,
                account_id=account.id,
                user_id=account.user_id,
                snapshot_date=today_kst(),
                amount_krw=account.manual_amount,
                source="MANUAL",
            )

    try:
        await db.commit()
    except IntegrityError:
        # 같은 키가 동시에 두 번 들어온 경우 — 늦게 온 쪽은 예수금 변경까지 통째로 되돌리고 먼저 기록된 행을 돌려준다.
        await db.rollback()
        if req.external_ref is None:
            raise
        existing = await find_by_external_ref(db, current_user.id, req.external_ref)
        if existing is None:
            raise
        return _duplicate_result(existing, req)
    await db.refresh(tx)

    cache = await get_cache_store()
    # 입출금은 보유 종목·수량을 바꾸지 않는다 — 기본값은 무거운 추천·위험 캐시까지 지운다(plans/159 D2)
    await invalidate_asset_account_caches(cache, current_user.id, positions_changed=False, holdings_changed=False)

    return ExternalTransactionResult(
        transaction_id=str(tx.id),
        deposit_krw_adjusted=deposit_krw_adjusted,
        deposit_krw=account.deposit_krw if deposit_krw_adjusted else None,
    )


@router.get("/net-deposits", response_model=list[ExternalNetDeposit])
@limiter.limit("20/minute")
async def list_net_deposits(
    request: Request,
    account_ids: list[UUID] = Query(..., min_length=1, max_length=50),
    start_month: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    exclude_ref_prefix: str | None = Query("nestlio:", max_length=30),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """계좌별 월 순입금(DEPOSIT − WITHDRAWAL), start_month 이후. 기본으로 nestlio가 POST /transactions로 넣은 내역
    (external_ref가 "nestlio:"로 시작)은 뺀다 — nestlio는 그 거래를 이미 자기 가계부로 집계하므로, 이 응답을 더하면
    증권사 자동이체 등 growlio에만 있는 입금까지 목표 실적에 잡힌다. 빈 문자열을 넘기면 거르지 않는다."""
    return await monthly_net_deposits_by_account(
        db, current_user.id, account_ids, start_month, exclude_ref_prefix or None
    )


@router.get("/net-worth-history", response_model=list[ExternalNetWorthPoint])
@limiter.limit("20/minute")
async def get_net_worth_history(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """최근 12개월 월말 총자산(대시보드 월별 추이와 같은 값·캐시) — nestlio가 월초 스냅샷이 오래된 잔액으로 찍힌
    달의 투자분을 보정하는 데 쓴다. month는 "YYYY-MM-01"이 아니라 "YYYY-MM"으로 준다."""
    cache = await get_cache_store()
    trend = await get_monthly_trend(current_user.id, db, cache)
    return [ExternalNetWorthPoint(month=row["month"][:7], total_krw=row["total_krw"]) for row in trend]


@router.get("/account-performance", response_model=ExternalAccountPerformance)
@limiter.limit("20/minute")
async def get_account_performance(
    request: Request,
    account_ids: list[UUID] = Query(..., min_length=1, max_length=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """지정 계좌만의 XIRR·현재 평가액·순투자금 — nestlio 목표에 연동된 계좌들의 실제 수익률을 예상 달성월 계산의
    기본 수익률로 쓰기 위함. 호출자 소유·활성 계좌만 집계한다."""
    return ExternalAccountPerformance(**await account_scoped_performance(db, current_user.id, account_ids))
