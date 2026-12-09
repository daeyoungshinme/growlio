"""이메일 발송 서비스 (Resend HTTP API).

계약: 모든 `send_*` 함수는 예외를 삼키고 bool을 반환한다(True=발송 성공,
False=이메일 미설정 또는 발송 실패). 예외는 설정 확인 진단이 필요한
`send_test_email`의 "미설정" 케이스에서만 RuntimeError로 표면화된다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlencode

import httpx
import structlog
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings
from app.core.job_runner import report_handled_failure
from app.services.notifications.email_templates import (
    DipBuyMailRule,
    account_deletion_template,
    challenge_reminder_template,
    challenge_wrap_template,
    daily_value_cap_gate_blocked_template,
    dca_cash_shortfall_template,
    dca_fx_required_template,
    dca_missed_template,
    dip_buy_template,
    exchange_rate_alert_template,
    goal_achievement_template,
    market_signal_change_template,
    market_signal_daily_digest_template,
    market_signal_gate_blocked_template,
    monthly_report_template,
    rebalancing_alert_template,
    rebalancing_execution_template,
    rebalancing_plan_execution_failed_template,
    rebalancing_plan_pending_template,
    recommendation_drift_alert_template,
    stale_snapshot_blocked_template,
    stock_price_alert_template,
    tactical_dip_template,
    tactical_regime_change_template,
    tax_impact_gate_blocked_template,
    test_email_template,
    year_end_tax_reminder_template,
)
from app.utils.masking import mask_email

logger = structlog.get_logger()


def _is_retryable_email_error(exc: BaseException) -> bool:
    """연결·타임아웃·5xx·429만 재시도한다. 그 밖의 4xx(잘못된 주소·키·도메인)는 다시 보내도 같은 결과라
    재시도하면 Resend 호출과 Sentry 이벤트만 두 배가 된다(plans/115 A6)."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code >= 500 or code == 429
    return isinstance(exc, (httpx.ConnectError, httpx.TimeoutException))


def email_configured() -> bool:
    """Resend 키가 있으면 True — 사용자 루프 전에 미설정을 판정해 헛도는 집계를 막는 데 쓴다."""
    return bool(settings.resend_api_key)


@retry(
    retry=retry_if_exception(_is_retryable_email_error),
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    reraise=True,
)
async def _send_html_email(to_email: str, subject: str, html: str) -> None:
    """HTML 이메일을 Resend API로 발송한다. 실패 시 예외를 그대로 전파한다."""
    async with httpx.AsyncClient(timeout=settings.email_timeout) as client:
        resp = await client.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            json={"from": settings.email_from, "to": [to_email], "subject": subject, "html": html},
        )
        resp.raise_for_status()


async def _send_templated(
    to_email: str,
    build_template: Callable[[], tuple[str, str]],
    *,
    event: str,
    not_configured_event: str = "email_not_configured_skip_email",
    **log_fields: Any,
) -> bool:
    """모든 `send_*` 알림 함수의 공통 골격.

    이메일 미설정 시 `False`(발송 안 함), 발송 성공 시 `True`, 발송 실패 시 예외를
    삼키고 `False`. `build_template`은 미설정이 아닐 때만 호출된다(불필요한 템플릿
    렌더 방지). 로그 이벤트는 `{event}_email_sent` / `{event}_email_failed`.
    `log_fields`는 성공 로그에 추가로 실리는 구조화 키.
    """
    if not email_configured():
        logger.warning(not_configured_event, to=mask_email(to_email))
        return False
    subject, html = build_template()
    try:
        await _send_html_email(to_email, subject, html)
        logger.info(f"{event}_email_sent", to=mask_email(to_email), **log_fields)
        return True
    except Exception as e:
        report_handled_failure(f"{event}_email_failed", e, to=mask_email(to_email))
        return False


def fx_plan_link() -> str:
    """앱 계획 › 환전 탭 링크(plans/149). 탭 이름은 frontend `constants/tabs.ts`의
    INVEST_PLAN_TABS와 같아야 한다. 메일 href라 한글을 인코딩한다(`_rebalancing_link`와 같은 방식)."""
    return f"{settings.frontend_url}/invest-plan?{urlencode({'tab': '환전'})}"


def dip_buy_link() -> str:
    """앱 계획 › 적립 계획의 낙폭 추매 카드 링크. `#dip-buy`는 프론트 InvestPlanPage `DIP_BUY_ANCHOR`와 같아야 한다."""
    return f"{settings.frontend_url}/invest-plan?{urlencode({'tab': '적립 계획'})}#dip-buy"


def _rebalancing_link(tab: str, **params: str) -> str:
    """앱 리밸런싱 페이지 링크. 탭 이름은 frontend `utils/rebalancingUrl.ts`의 REBALANCING_TABS와 같아야 한다."""
    return f"{settings.frontend_url}/rebalancing?{urlencode({'rtab': tab, **params})}"


async def send_exchange_rate_alert(
    to_email: str,
    target_rate: float,
    direction: str,
    current_rate: float,
    planned_usd: float | None = None,
    plan_label: str | None = None,
) -> bool:
    """목표환율 도달 알림 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환.

    `planned_usd`가 있으면 환전 계획 구간 알림으로 금액·계획 화면 링크를 싣는다(plans/121).
    `plan_label`은 추가 환전 항목 이름(plans/123) — 적립 계획 알림이면 None.
    """
    plan_link = fx_plan_link() if planned_usd is not None else None
    return await _send_templated(
        to_email,
        lambda: exchange_rate_alert_template(target_rate, direction, current_rate, planned_usd, plan_link, plan_label),
        event="exchange_rate_alert",
        target_rate=target_rate,
        current_rate=current_rate,
    )


async def send_rebalancing_alert(
    to_email: str,
    portfolio_name: str,
    threshold_pct: float,
    items_to_show: list,
    drifting_count: int,
    is_scheduled_report: bool = False,
    schedule_type: str = "DAILY",
    is_test: bool = False,
    is_composite_triggered: bool = False,
    composite_reason: str | None = None,
    order_preview_items: list | None = None,
    automation_note: str | None = None,
    portfolio_id: str | None = None,
    relative_threshold_pct: float | None = None,
) -> bool:
    """리밸런싱 알림 이메일 발송. 발송 성공 시 True, 이메일 미설정 시 False 반환.

    portfolio_id가 있으면 푸시와 같은 목적지(포트폴리오 탭의 해당 포트폴리오)로, 없으면(복합신호 단독 등)
    진단 탭으로 연다(plans/63 P3-4, plans/64 S1).
    """
    app_link = _rebalancing_link("포트폴리오", portfolioId=portfolio_id) if portfolio_id else _rebalancing_link("진단")
    return await _send_templated(
        to_email,
        lambda: rebalancing_alert_template(
            portfolio_name,
            threshold_pct,
            items_to_show,
            drifting_count,
            is_scheduled_report,
            schedule_type,
            is_test=is_test,
            is_composite_triggered=is_composite_triggered,
            composite_reason=composite_reason,
            order_preview_items=order_preview_items,
            app_link=app_link,
            automation_note=automation_note,
            relative_threshold_pct=relative_threshold_pct,
        ),
        event="rebalancing_alert",
        portfolio=portfolio_name,
        items=len(items_to_show),
        drifting=drifting_count,
        is_scheduled=is_scheduled_report,
    )


async def send_rebalancing_execution_email(
    to_email: str,
    portfolio_name: str,
    executed_at,
    result_items: list,
    total_success: int,
    total_fail: int,
    total_skipped: int,
) -> bool:
    """리밸런싱 자동 실행 완료 이메일 발송. 발송 성공 시 True, 이메일 미설정 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: rebalancing_execution_template(
            portfolio_name, executed_at, result_items, total_success, total_fail, total_skipped
        ),
        event="rebalancing_execution",
        portfolio=portfolio_name,
        success=total_success,
        fail=total_fail,
    )


async def send_rebalancing_plan_execution_failed_email(
    to_email: str, portfolio_name: str, side: str, error_message: str | None, *, outcome_unknown: bool = False
) -> bool:
    """AUTO 매수/매도 leg 실행 자체가 예외로 실패했을 때 발송. 발송 성공 시 True, 이메일 미설정 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: rebalancing_plan_execution_failed_template(
            portfolio_name, side, error_message, outcome_unknown=outcome_unknown
        ),
        event="rebalancing_plan_execution_failed",
        portfolio=portfolio_name,
        side=side,
    )


async def send_dca_fx_required_email(
    to_email: str,
    portfolio_name: str,
    required_usd: float,
    available_usd: float,
    retry_until_label: str,
    *,
    krw_order: bool = False,
) -> bool:
    """정액 적립 해외 매수 달러 부족(환전 대기) 안내. 발송 성공 시 True, 이메일 미설정 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: dca_fx_required_template(
            portfolio_name, required_usd, available_usd, retry_until_label, krw_order=krw_order
        ),
        event="dca_fx_required",
        portfolio=portfolio_name,
    )


async def send_tax_impact_gate_blocked_email(
    to_email: str, portfolio_name: str, estimated_tax_krw: float, max_tax_impact_krw: float
) -> bool:
    """세금영향 게이트로 AUTO 계획 생성이 보류됐을 때 발송. 발송 성공 시 True, 이메일 미설정 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: tax_impact_gate_blocked_template(portfolio_name, estimated_tax_krw, max_tax_impact_krw),
        event="tax_impact_gate_blocked",
        portfolio=portfolio_name,
    )


async def send_market_signal_gate_blocked_email(
    to_email: str, portfolio_name: str, composite_level: str, market_condition_mode: str
) -> bool:
    """시장신호 게이트로 AUTO 계획 생성이 보류됐을 때 발송. 발송 성공 시 True, 이메일 미설정 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: market_signal_gate_blocked_template(portfolio_name, composite_level, market_condition_mode),
        event="market_signal_gate_blocked",
        portfolio=portfolio_name,
    )


async def send_stale_snapshot_blocked_email(
    to_email: str, portfolio_name: str, account_name: str, days_since_sync: int
) -> bool:
    """동기화 끊김으로 AUTO 계획 생성이 보류됐을 때 발송. 발송 성공 시 True, 이메일 미설정 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: stale_snapshot_blocked_template(portfolio_name, account_name, days_since_sync),
        event="stale_snapshot_blocked",
        portfolio=portfolio_name,
    )


async def send_daily_value_cap_gate_blocked_email(
    to_email: str, portfolio_name: str, today_total_krw: float, attempted_value_krw: float, cap_krw: float
) -> bool:
    """하루 합산 거래한도 게이트로 AUTO 계획 생성이 보류됐을 때 발송. 발송 성공 시 True, 이메일 미설정 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: daily_value_cap_gate_blocked_template(portfolio_name, today_total_krw, attempted_value_krw, cap_krw),
        event="daily_value_cap_gate_blocked",
        portfolio=portfolio_name,
    )


async def send_rebalancing_plan_pending_email(
    to_email: str,
    portfolio_name: str,
    account_name: str | None,
    buy_legs: list,
    sell_legs: list,
) -> bool:
    """AUTO 모드 플랜 생성 직후 발송하는 실행 전 계획 안내 이메일. 발송 성공 시 True.

    `buy_legs`/`sell_legs`는 `RebalancingPlanLeg` 객체 리스트(각각 `.market`/`.items`/
    `.deadline_at`/`.action_token_hash`에 대응하는 원문 토큰이 필요) — 국내(KR)/해외(US)
    주문이 섞여 있으면 side당 leg가 최대 2개(KR/US)일 수 있다. 각 leg는 `token` 속성으로
    원문 토큰을 함께 받는다(모델 자체엔 해시만 저장되므로 호출부가 별도로 실어 전달).
    """

    def _to_section(leg) -> dict:
        return {
            "market": leg.market,
            "items": leg.items,
            "deadline_at": leg.deadline_at,
            "link": f"{settings.frontend_url}/rebalancing/plan-confirm?token={leg.token}",
        }

    return await _send_templated(
        to_email,
        lambda: rebalancing_plan_pending_template(
            portfolio_name,
            account_name,
            [_to_section(leg) for leg in buy_legs],
            [_to_section(leg) for leg in sell_legs],
        ),
        event="rebalancing_plan_pending",
        portfolio=portfolio_name,
        buy_items=sum(len(leg.items) for leg in buy_legs),
        sell_items=sum(len(leg.items) for leg in sell_legs),
    )


async def send_stock_price_alert(
    to_email: str,
    ticker: str,
    name: str,
    target_price: float,
    current_price: float,
    direction: str,
    currency: str = "KRW",
) -> bool:
    """주가 목표가 도달 알림 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: stock_price_alert_template(ticker, name, target_price, current_price, direction, currency),
        event="stock_price_alert",
        ticker=ticker,
        current_price=current_price,
    )


async def send_monthly_report_email(
    to_email: str,
    report_month: str,
    total_assets_krw: float,
    mom_change_krw: float | None,
    mom_change_pct: float | None,
    annual_return_pct: float | None,
    xirr_pct: float | None,
    goal_amount: float | None,
    goal_achievement_pct: float | None,
    annual_deposit_goal: float | None,
    deposit_achievement_pct: float | None,
    annual_dividends_received: float,
    asset_allocation: list[dict],
    mom_net_deposit_krw: float | None = None,
) -> bool:
    """월별 포트폴리오 요약 리포트 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: monthly_report_template(
            report_month,
            total_assets_krw,
            mom_change_krw,
            mom_change_pct,
            annual_return_pct,
            xirr_pct,
            goal_amount,
            goal_achievement_pct,
            annual_deposit_goal,
            deposit_achievement_pct,
            annual_dividends_received,
            asset_allocation,
            mom_net_deposit_krw=mom_net_deposit_krw,
        ),
        event="monthly_report",
        month=report_month,
    )


async def send_goal_achievement_email(
    to_email: str,
    goal_type: str,
    goal_amount: float,
    current_amount: float,
    achievement_pct: float,
) -> bool:
    """투자 목표 달성 알림 이메일 발송. goal_type: 'ASSET' | 'DEPOSIT' | 'DIVIDEND'.

    발송 성공 시 True, 이메일 미설정/실패 시 False 반환.
    """
    return await _send_templated(
        to_email,
        lambda: goal_achievement_template(goal_type, goal_amount, current_amount, achievement_pct),
        event="goal_achievement",
        goal_type=goal_type,
        pct=achievement_pct,
    )


async def send_test_email(to_email: str) -> bool:
    """이메일 설정 확인용 테스트 이메일 발송.

    이메일 미설정 시에는 호출부(설정 진단 API)가 구분된 응답을 내려줄 수 있도록
    RuntimeError("email_not_configured")를 발생시킨다. 발송 자체가 실패하면
    다른 send_* 함수와 동일하게 예외를 삼키고 False를 반환한다.
    """
    if not email_configured():
        raise RuntimeError("email_not_configured")
    return await _send_templated(to_email, test_email_template, event="test")


async def send_account_deletion_email(to_email: str, login_account_deleted: bool = False) -> bool:
    """회원 탈퇴 완료 안내 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: account_deletion_template(login_account_deleted),
        event="account_deletion",
        not_configured_event="email_not_configured_skip_account_deletion_email",
    )


async def send_market_signal_change_alert(
    to_email: str,
    old_level: str,
    new_level: str,
    reason: str | None = None,
) -> bool:
    """시장 위험 신호등 등급 변경 알림 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: market_signal_change_template(old_level, new_level, reason),
        event="market_signal_change",
        old_level=old_level,
        new_level=new_level,
    )


async def send_year_end_tax_reminder_email(to_email: str, content: Mapping[str, Any]) -> bool:
    """연말 절세 리마인더 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: year_end_tax_reminder_template(content),
        event="year_end_tax_reminder",
    )


async def send_market_signal_daily_digest_alert(to_email: str, level: str, reason: str | None) -> bool:
    """매일 시장 신호 요약 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환."""
    return await _send_templated(
        to_email,
        lambda: market_signal_daily_digest_template(level, reason),
        event="market_signal_daily_digest",
        level=level,
    )


async def send_recommendation_drift_alert_email(to_email: str, portfolio_names: list[str]) -> bool:
    """추천 비중 변화 알림 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환."""
    app_link = _rebalancing_link("목표 조정", gmode="추천")
    return await _send_templated(
        to_email,
        lambda: recommendation_drift_alert_template(portfolio_names, app_link),
        event="recommendation_drift_alert",
        portfolio_count=len(portfolio_names),
    )


async def send_tactical_regime_change_email(
    to_email: str,
    portfolio_name: str,
    old_label: str,
    new_label: str,
    weights_text: str,
    reasons: list[str],
    portfolio_id: str | None = None,
) -> bool:
    """전술 배분 국면 변경 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환."""
    params = {"gmode": "전술", **({"portfolioId": portfolio_id} if portfolio_id else {})}
    app_link = _rebalancing_link("목표 조정", **params)
    return await _send_templated(
        to_email,
        lambda: tactical_regime_change_template(portfolio_name, old_label, new_label, weights_text, reasons, app_link),
        event="tactical_regime_change",
        new_regime=new_label,
    )


async def send_tactical_dip_email(
    to_email: str,
    portfolio_name: str,
    stage_label: str,
    deploy_pct: float,
    weights_text: str,
    reasons: list[str],
    portfolio_id: str | None = None,
) -> bool:
    """웅덩이(눌림목) 투입 단계 상승 이메일 발송. 발송 성공 시 True, 이메일 미설정/실패 시 False 반환."""
    params = {"gmode": "전술", **({"portfolioId": portfolio_id} if portfolio_id else {})}
    app_link = _rebalancing_link("목표 조정", **params)
    return await _send_templated(
        to_email,
        lambda: tactical_dip_template(portfolio_name, stage_label, deploy_pct, weights_text, reasons, app_link),
        event="tactical_dip",
        stage=stage_label,
    )


async def send_challenge_reminder_email(
    to_email: str,
    title: str,
    month_label: str,
    this_month_net_krw: float,
    target_amount: float | None,
    current_streak: int,
) -> bool:
    """적립 챌린지 독려 이메일 발송(매월 25일). 발송 성공 시 True, 미설정/실패 시 False."""
    return await _send_templated(
        to_email,
        lambda: challenge_reminder_template(title, month_label, this_month_net_krw, target_amount, current_streak),
        event="challenge_reminder",
        title=title,
    )


async def send_challenge_wrap_email(
    to_email: str,
    title: str,
    month_label: str,
    prev_month_net_krw: float,
    target_met: bool,
    current_streak: int,
    longest_streak: int,
    milestone: int | None,
    completed: bool,
) -> bool:
    """적립 챌린지 월간 결산 이메일 발송(매월 1일). 발송 성공 시 True, 미설정/실패 시 False."""
    return await _send_templated(
        to_email,
        lambda: challenge_wrap_template(
            title, month_label, prev_month_net_krw, target_met, current_streak, longest_streak, milestone, completed
        ),
        event="challenge_wrap",
        title=title,
    )


async def send_dca_cash_shortfall_email(
    to_email: str,
    portfolio_name: str,
    account_name: str,
    run_date_label: str,
    cash_krw: float,
    expected_krw: float | None,
    synced_label: str | None,
) -> bool:
    """정기 적립식 자동매수 예수금 부족 사전 알림 이메일. 발송 성공 시 True, 미설정/실패 시 False."""
    return await _send_templated(
        to_email,
        lambda: dca_cash_shortfall_template(
            portfolio_name, account_name, run_date_label, cash_krw, expected_krw, synced_label
        ),
        event="dca_cash_shortfall",
        portfolio_name=portfolio_name,
    )


async def send_dca_missed_email(to_email: str, portfolio_name: str, day_label: str) -> bool:
    """서버 중단으로 빠진 정기 적립 자동매수 안내(plans/163 A2). 발송 성공 시 True, 미설정/실패 시 False."""
    return await _send_templated(
        to_email,
        lambda: dca_missed_template(portfolio_name, day_label),
        event="dca_missed",
        portfolio_name=portfolio_name,
    )


async def send_dip_buy_email(
    to_email: str,
    phase: str,
    run_date_label: str | None,
    rules: list[DipBuyMailRule],
    reserve_krw: float,
    held_portfolios: list[str],
    *,
    is_catchup: bool = False,
    reserve_from_accounts: bool = False,
) -> bool:
    """낙폭 추매 안내 이메일(plans/147·148). 발송 성공 시 True, 미설정/실패 시 False."""
    return await _send_templated(
        to_email,
        lambda: dip_buy_template(
            phase,
            run_date_label,
            rules,
            reserve_krw,
            held_portfolios,
            dip_buy_link(),
            is_catchup=is_catchup,
            reserve_from_accounts=reserve_from_accounts,
        ),
        event="dip_buy",
        phase=phase,
    )
