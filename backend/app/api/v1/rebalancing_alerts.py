"""리밸런싱 알림 CRUD."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, get_db, get_owned_or_404
from app.api.v1._account_deps import get_owned_account
from app.constants import AUTO_EXECUTABLE_ASSET_TYPES
from app.core.cache_store import get_cache_store
from app.limiter import limiter
from app.models.alert import RebalancingAlert
from app.models.asset import AssetAccount
from app.models.portfolio import Portfolio
from app.models.user import User
from app.schemas.rebalancing import (
    AlertScopeUpdate,
    RebalancingAlertCreate,
    RebalancingAlertResponse,
    TestAlertResponse,
)
from app.services.accounts._account_queries import active_accounts_stmt
from app.services.rebalancing._alert_queries import (
    get_alert_by_portfolio,
    get_alert_by_portfolio_and_account,
    list_alerts_by_portfolio_accounts,
)
from app.services.rebalancing.plan_execution import cancel_pending_buy_legs
from app.utils.cache_invalidation import invalidate_user_caches
from app.utils.cache_keys import insights_key

router = APIRouter()


async def _get_portfolio_with_accounts(db: AsyncSession, portfolio_id: uuid.UUID, user_id: uuid.UUID) -> Portfolio:
    return await get_owned_or_404(
        db,
        Portfolio,
        portfolio_id,
        user_id,
        "포트폴리오를 찾을 수 없습니다",
        options=(selectinload(Portfolio.linked_accounts),),
    )


def _reject_if_per_account_scope(portfolio: Portfolio) -> None:
    if portfolio.alert_scope == "PER_ACCOUNT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="계좌별 독립 설정 포트폴리오입니다. /accounts/{account_id} 엔드포인트를 사용해주세요",
        )


async def _validate_auto_execution_account(db: AsyncSession, account_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """AUTO 모드 실행 계좌(account_id 지정됨)가 활성 KIS/키움/메리츠 연동 계좌인지 검증한다. 아니면 422.

    실행 경로(execution_service)는 활성 계좌만 주문하므로, 비활성 계좌를 받아두면 매번 조용히 실패한다.
    """
    exec_account = await db.scalar(active_accounts_stmt(user_id).where(AssetAccount.id == account_id))
    if not exec_account or exec_account.asset_type not in AUTO_EXECUTABLE_ASSET_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="자동 실행 계좌는 KIS/키움/메리츠 연동 계좌만 사용할 수 있습니다",
        )


def _validate_tax_gate_fields(body: RebalancingAlertCreate) -> None:
    """세금영향 게이트가 ENABLED인데 상한액이 비어있으면 422 — market_condition_mode와 달리 등급이 아닌
    금액 임계값이라 "켜져 있는데 상한 없음"은 항상 설정 실수다."""
    if body.tax_impact_gate_mode == "ENABLED" and body.max_tax_impact_krw is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="세금영향 게이트를 켜려면 상한 금액을 입력해야 합니다",
        )


async def _validate_tactical_gate(db: AsyncSession, body: RebalancingAlertCreate, portfolio_id: uuid.UUID) -> None:
    """`TACTICAL` 게이트는 같은 포트폴리오에 전술 배분이 켜져 있어야 동작한다 — 없으면 422(조용히 무효인 설정 방지)."""
    if body.market_condition_mode != "TACTICAL":
        return
    from app.models.tactical import TacticalStrategy

    exists = await db.scalar(select(TacticalStrategy.id).where(TacticalStrategy.portfolio_id == portfolio_id))
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="전술 연동은 비중 조정 › 전술에서 전술 배분을 먼저 켜야 사용할 수 있습니다",
        )


_ALERT_BODY_FIELDS = (
    "threshold_pct",
    "relative_threshold_pct",
    "schedule_type",
    "schedule_day_of_week",
    "schedule_day_of_month",
    "trigger_condition",
    "mode",
    "strategy",
    "order_type",
    "market_condition_mode",
    "auto_execution_time",
    "notify_time",
    "buy_wait_minutes",
    "tax_impact_gate_mode",
    "max_tax_impact_krw",
    "dca_amount_krw",
    "dca_allocation_mode",
    "trade_to_band",
    "min_trade_krw",
)
"""요청 본문에서 그대로 옮기는 알림 설정 필드 — account_id/alert_scope는 호출부 책임."""

_AUTO_RUN_FIELDS = (
    "schedule_type",
    "schedule_day_of_week",
    "schedule_day_of_month",
    "trigger_condition",
    "auto_execution_time",
)
"""바뀌면 AUTO가 도는 날·시각이 달라지는 필드 — 지난 날짜를 새 조건으로 "놓침" 판정하지 않게 시작 시각을 다시 찍는다."""


def _auto_run_restarts(alert: RebalancingAlert, body: RebalancingAlertCreate) -> bool:
    """이 저장으로 AUTO 실행 조건이 새로 시작되는지 — 신규·NOTIFY→AUTO·재활성·실행 날짜/시각 변경."""
    if body.mode != "AUTO":
        return False
    if alert.mode != "AUTO" or not alert.is_active:
        return True
    return any(getattr(alert, f) != getattr(body, f) for f in _AUTO_RUN_FIELDS)


async def _cancel_pending_buys_if_auto_turned_off(
    db: AsyncSession, alert: RebalancingAlert, body: RebalancingAlertCreate
) -> None:
    """AUTO에서 다른 모드로 바꾸면 이미 대기 중인 매수도 함께 멈춘다 — commit은 호출자의 저장과 같이 한다."""
    if alert.mode == "AUTO" and body.mode != "AUTO":
        await cancel_pending_buy_legs(db, alert_id=alert.id)


async def _invalidate_insights(user_id: uuid.UUID) -> None:
    """인사이트는 알림의 이탈 기준을 따른다(plans/145 A4) — 기준을 바꾸면 1시간 캐시가 옛 판정을 보이지 않게 지운다."""
    await invalidate_user_caches(await get_cache_store(), insights_key(user_id))


def _apply_alert_fields(alert: RebalancingAlert, body: RebalancingAlertCreate) -> None:
    """AGGREGATE/PER_ACCOUNT 양쪽 upsert가 공유하는 필드 할당."""
    # 홈 "자동 실행 빠짐"은 이 시각부터 센다(plans/161 B) — 비교는 값을 덮기 전에
    if _auto_run_restarts(alert, body):
        alert.auto_enabled_at = datetime.now(UTC)
    for field in _ALERT_BODY_FIELDS:
        setattr(alert, field, getattr(body, field))
    alert.is_active = True


def _test_alert_response(result: dict) -> TestAlertResponse:
    email_sent, push_sent = result["email_sent"], result["push_sent"]
    return TestAlertResponse(
        email_sent=email_sent, push_sent=push_sent, message=_format_test_alert_message(email_sent, push_sent)
    )


def _format_test_alert_message(email_sent: bool, push_sent: bool) -> str:
    if email_sent and push_sent:
        return "테스트 알림 발송 완료 (이메일 ✓, 푸시 ✓)"
    if email_sent:
        return "테스트 이메일 발송 완료 (FCM 미설정 또는 토큰 없음)"
    if push_sent:
        return "테스트 푸시 발송 완료 (SMTP 미설정)"
    return "알림 채널 없음 — 이메일 또는 FCM 설정을 확인해주세요"


def _build_response(alert: RebalancingAlert) -> RebalancingAlertResponse:
    return RebalancingAlertResponse.model_validate(alert, from_attributes=True)


@router.get("/rebalancing", response_model=list[RebalancingAlertResponse])
@limiter.limit("30/minute")
async def list_rebalancing_alerts(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """내 리밸런싱 알림 목록 조회."""
    result = await db.execute(
        select(RebalancingAlert)
        .where(RebalancingAlert.user_id == current_user.id)
        .order_by(RebalancingAlert.created_at)
    )
    alerts = result.scalars().all()
    return [_build_response(a) for a in alerts]


@router.get("/rebalancing/{portfolio_id}", response_model=RebalancingAlertResponse)
@limiter.limit("30/minute")
async def get_rebalancing_alert(
    request: Request,
    portfolio_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """포트폴리오 리밸런싱 알림 설정 조회 (AGGREGATE 스코프 전용)."""
    portfolio = await get_owned_or_404(db, Portfolio, portfolio_id, current_user.id, "포트폴리오를 찾을 수 없습니다")
    _reject_if_per_account_scope(portfolio)

    alert = await get_alert_by_portfolio(db, portfolio_id, current_user.id)
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="알림이 설정되지 않았습니다")
    return _build_response(alert)


@router.put("/rebalancing/{portfolio_id}", response_model=RebalancingAlertResponse)
@limiter.limit("30/minute")
async def upsert_rebalancing_alert(
    request: Request,
    portfolio_id: uuid.UUID,
    body: RebalancingAlertCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """포트폴리오 리밸런싱 알림 생성 또는 수정 (upsert, AGGREGATE 스코프 전용)."""
    portfolio = await get_owned_or_404(db, Portfolio, portfolio_id, current_user.id, "포트폴리오를 찾을 수 없습니다")
    _reject_if_per_account_scope(portfolio)

    if body.mode == "AUTO":
        if body.account_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="자동 실행 모드에는 KIS/키움/메리츠 연동 계좌를 선택해야 합니다",
            )
        await _validate_auto_execution_account(db, body.account_id, current_user.id)
    elif body.account_id is not None:
        # NOTIFY도 원클릭 실행 때 이 계좌를 쓰고 계좌명이 응답에 실린다 — 남의 계좌 UUID를 받지 않는다
        await get_owned_account(body.account_id, current_user.id, db)
    _validate_tax_gate_fields(body)
    await _validate_tactical_gate(db, body, portfolio_id)

    alert = await get_alert_by_portfolio(db, portfolio_id, current_user.id)
    if not alert:
        alert = RebalancingAlert(user_id=current_user.id, portfolio_id=portfolio_id, alert_scope="AGGREGATE")
        db.add(alert)
    else:
        await _cancel_pending_buys_if_auto_turned_off(db, alert, body)
    _apply_alert_fields(alert, body)
    alert.account_id = body.account_id

    await db.commit()
    await _invalidate_insights(current_user.id)
    await db.refresh(alert)
    return _build_response(alert)


# 테스트는 실제 메일을 검증 안 된 notification_email로 보낸다. 분당 한도만으론 두 라우트 합쳐 하루 8천 통이 가능해
# /settings/test-email과 같은 시간·일 상한을 두 라우트가 한 버킷으로 나눠 쓴다(plans/159 A2)
ALERT_TEST_EMAIL_LIMIT = "3/minute;10/hour;20/day"


@router.post("/rebalancing/{portfolio_id}/test", response_model=TestAlertResponse)
@limiter.shared_limit(ALERT_TEST_EMAIL_LIMIT, scope="rebalancing_alert_test")
async def trigger_rebalancing_alert_test(
    request: Request,
    portfolio_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    cache=Depends(get_cache_store),
):
    """리밸런싱 자동화 알림 테스트 발송 (AGGREGATE 스코프 전용).

    스케줄/드리프트 조건 없이 즉시 현재 포트폴리오 데이터로 이메일+FCM 발송.
    """
    from app.services.rebalancing.alert_test import send_test_rebalancing_alert

    portfolio = await get_owned_or_404(db, Portfolio, portfolio_id, current_user.id, "포트폴리오를 찾을 수 없습니다")
    _reject_if_per_account_scope(portfolio)

    alert = await get_alert_by_portfolio(db, portfolio_id, current_user.id)
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="알림이 설정되지 않았습니다")

    result = await send_test_rebalancing_alert(
        portfolio_id=portfolio_id,
        user_id=current_user.id,
        db=db,
        cache=cache,
    )
    return _test_alert_response(result)


@router.delete("/rebalancing/{portfolio_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("20/minute")
async def delete_rebalancing_alert(
    request: Request,
    portfolio_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """포트폴리오 리밸런싱 알림 삭제 (AGGREGATE 스코프 전용)."""
    portfolio = await get_owned_or_404(db, Portfolio, portfolio_id, current_user.id, "포트폴리오를 찾을 수 없습니다")
    _reject_if_per_account_scope(portfolio)

    alert = await get_alert_by_portfolio(db, portfolio_id, current_user.id)
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="알림을 찾을 수 없습니다")
    await cancel_pending_buy_legs(db, alert_id=alert.id)
    await db.delete(alert)
    await db.commit()
    await _invalidate_insights(current_user.id)


# ── 계좌별 독립 설정 (PER_ACCOUNT 스코프) ──────────────────────


@router.put("/rebalancing/{portfolio_id}/scope", response_model=None, status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def update_alert_scope(
    request: Request,
    portfolio_id: uuid.UUID,
    body: AlertScopeUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """포트폴리오의 알림 스코프를 AGGREGATE ↔ PER_ACCOUNT로 전환한다."""
    from app.services.rebalancing.alert_scope import switch_alert_scope

    portfolio = await _get_portfolio_with_accounts(db, portfolio_id, current_user.id)
    await switch_alert_scope(db, portfolio, body.alert_scope)


@router.get("/rebalancing/{portfolio_id}/accounts", response_model=list[RebalancingAlertResponse])
@limiter.limit("30/minute")
async def list_account_rebalancing_alerts(
    request: Request,
    portfolio_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """PER_ACCOUNT 스코프 포트폴리오의 계좌별 알림 목록 조회."""
    await get_owned_or_404(db, Portfolio, portfolio_id, current_user.id, "포트폴리오를 찾을 수 없습니다")
    alerts = await list_alerts_by_portfolio_accounts(db, portfolio_id, current_user.id)
    return [_build_response(a) for a in alerts]


@router.put("/rebalancing/{portfolio_id}/accounts/{account_id}", response_model=RebalancingAlertResponse)
@limiter.limit("30/minute")
async def upsert_account_rebalancing_alert(
    request: Request,
    portfolio_id: uuid.UUID,
    account_id: uuid.UUID,
    body: RebalancingAlertCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """특정 계좌 전용 리밸런싱 알림 생성 또는 수정 (upsert, PER_ACCOUNT 스코프 전용)."""
    portfolio = await _get_portfolio_with_accounts(db, portfolio_id, current_user.id)
    if portfolio.alert_scope != "PER_ACCOUNT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="이 포트폴리오는 계좌별 독립 설정(PER_ACCOUNT)이 아닙니다. 먼저 스코프를 전환해주세요",
        )
    linked_account_ids = {pa.account_id for pa in portfolio.linked_accounts}
    if account_id not in linked_account_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="이 계좌는 포트폴리오에 연결되어 있지 않습니다",
        )

    if body.mode == "AUTO":
        await _validate_auto_execution_account(db, account_id, current_user.id)
    _validate_tax_gate_fields(body)
    await _validate_tactical_gate(db, body, portfolio_id)

    alert = await get_alert_by_portfolio_and_account(db, portfolio_id, account_id, current_user.id)
    if not alert:
        alert = RebalancingAlert(user_id=current_user.id, portfolio_id=portfolio_id, alert_scope="PER_ACCOUNT")
        db.add(alert)
    else:
        await _cancel_pending_buys_if_auto_turned_off(db, alert, body)
    _apply_alert_fields(alert, body)
    # account_id는 PER_ACCOUNT 행에서 "분석 스코프 + AUTO 실행 계좌" 역할 — 항상 path의 계좌로 고정한다.
    alert.account_id = account_id
    alert.alert_scope = "PER_ACCOUNT"

    await db.commit()
    await _invalidate_insights(current_user.id)
    await db.refresh(alert)
    return _build_response(alert)


@router.delete("/rebalancing/{portfolio_id}/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("20/minute")
async def delete_account_rebalancing_alert(
    request: Request,
    portfolio_id: uuid.UUID,
    account_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """특정 계좌 전용 리밸런싱 알림 삭제."""
    await get_owned_or_404(db, Portfolio, portfolio_id, current_user.id, "포트폴리오를 찾을 수 없습니다")
    alert = await get_alert_by_portfolio_and_account(db, portfolio_id, account_id, current_user.id)
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="알림을 찾을 수 없습니다")
    await cancel_pending_buy_legs(db, alert_id=alert.id)
    await db.delete(alert)
    await db.commit()
    await _invalidate_insights(current_user.id)


@router.post("/rebalancing/{portfolio_id}/accounts/{account_id}/test", response_model=TestAlertResponse)
@limiter.shared_limit(ALERT_TEST_EMAIL_LIMIT, scope="rebalancing_alert_test")
async def trigger_account_rebalancing_alert_test(
    request: Request,
    portfolio_id: uuid.UUID,
    account_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    cache=Depends(get_cache_store),
):
    """특정 계좌 전용 리밸런싱 자동화 알림 테스트 발송."""
    from app.services.rebalancing.alert_test import send_test_rebalancing_alert

    alert = await get_alert_by_portfolio_and_account(db, portfolio_id, account_id, current_user.id)
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="알림이 설정되지 않았습니다")

    result = await send_test_rebalancing_alert(
        portfolio_id=portfolio_id,
        user_id=current_user.id,
        db=db,
        account_id=account_id,
        cache=cache,
    )
    return _test_alert_response(result)
