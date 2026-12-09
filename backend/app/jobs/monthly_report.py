"""월별 포트폴리오 리포트 Job — 매월 1일 09:00 KST 실행."""

from __future__ import annotations

from datetime import date, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.job_runner import run_per_user
from app.jobs._job_helpers import run_alert_job
from app.models.alert import AlertHistory
from app.models.user import User, UserSettings
from app.services.dividend.aggregator import get_annual_dividends_received
from app.services.notifications.email_service import email_configured, send_monthly_report_email
from app.services.portfolio.asset_aggregator import (
    get_dashboard_summary,
    get_monthly_trend,
    get_net_deposits_between,
    get_net_deposits_for_year,
)
from app.utils.cache_keys import TTL_MONTHLY_REPORT_SENT, CacheStoreType, monthly_report_sent_key
from app.utils.durable_state import claim_durable, delete_durable, set_durable
from app.utils.kst import today_kst
from app.utils.masking import mask_email

logger = structlog.get_logger()

_SENDING_CLAIM_TTL = 30 * 60
"""발송 중 선점 TTL — 리포트 생성·발송이 이보다 오래 걸리지 않는다. 발송 성공 시 전체 TTL로 덮어쓴다."""

_MONTHLY_REPORT_CONCURRENCY = 3


def _prev_month_label(today: date) -> str:
    if today.month == 1:
        return f"{today.year - 1}년 12월"
    return f"{today.year}년 {today.month - 1}월"


def _prev_month_key(today: date) -> str:
    return (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def _mom_change(monthly_trend: list[dict], month_key: str) -> tuple[float | None, float | None]:
    """리포트 대상 월(`month_key`, YYYY-MM)과 그 직전 항목의 전월 대비 변화.

    위치(`[-2]`·`[-1]`)로 집으면, 발송 전에 당월 스냅샷(계좌 수정·수동 sync)이 생겼을 때
    당월 부분합과 비교해 "지난달 급락"으로 보인다 — 반드시 월 키로 찾는다.
    """
    idx = next((i for i, row in enumerate(monthly_trend) if str(row["month"]).startswith(month_key)), None)
    if idx is None or idx == 0:
        return None, None
    prev_val = float(monthly_trend[idx - 1]["total_krw"])
    curr_val = float(monthly_trend[idx]["total_krw"])
    change = curr_val - prev_val
    return change, (change / prev_val * 100) if prev_val else None


def _month_bounds(month_key: str) -> tuple[date, date]:
    """YYYY-MM → (그달 1일, 다음 달 1일)."""
    start = date.fromisoformat(f"{month_key}-01")
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start, end


async def _report_year_figures(user_id, db: AsyncSession, summary: dict, report_year: int) -> dict:
    """리포트 대상 연도의 연간 배당·입금 달성률.

    대시보드 요약은 올해 기준이라, 1월 초에 보내는 12월 리포트에서는 새해 값(≈0)이 된다.
    대상 연도가 올해가 아니면 그 연도로 다시 집계한다."""
    if report_year == today_kst().year:
        return {
            "annual_dividends_received": float(summary.get("annual_dividends_received") or 0),
            "deposit_achievement_pct": summary.get("deposit_achievement_pct"),
        }
    goal = summary.get("annual_deposit_goal")
    net_deposits = await get_net_deposits_for_year(user_id, db, report_year)
    return {
        "annual_dividends_received": await get_annual_dividends_received(user_id, db, report_year),
        "deposit_achievement_pct": (net_deposits / float(goal) * 100) if goal else None,
    }


async def _run_monthly_report(db: AsyncSession, cache: CacheStoreType) -> None:
    # 메일 미설정이면 유저마다 대시보드를 집계해 놓고 발송만 실패한다 — catch-up이 1~3일 매시간 다시 돌리므로
    # 루프 전에 빠져나온다(plans/115 A6). 인앱 이력도 메일 발송 성공 후에만 남기므로 잃는 것이 없다.
    if not email_configured():
        logger.warning("monthly_report_skipped_email_not_configured")
        return
    today = today_kst()
    report_month = _prev_month_label(today)
    month_key = _prev_month_key(today)

    result = await db.execute(
        select(User, UserSettings).join(UserSettings, User.id == UserSettings.user_id).where(User.is_active == True)
    )
    users = result.all()

    await run_per_user(
        users,
        lambda user, settings_row, to_email: _send_report_for_user(
            user, settings_row, to_email, cache, report_month, month_key
        ),
        concurrency=_MONTHLY_REPORT_CONCURRENCY,
        failure_event="monthly_report_failed",
        release_session=db,
    )


async def run_monthly_report() -> None:
    """매월 1일 — 활성 유저에게 전월 포트폴리오 요약 리포트 이메일 발송."""
    await run_alert_job(_run_monthly_report, "monthly_report_job", needs_cache=True)


async def _send_report_for_user(
    user: User, settings_row: UserSettings, to_email: str, cache: CacheStoreType, report_month: str, month_key: str
) -> None:
    # monthly_report_enabled=False이면 이메일 및 인앱 알림 건너뜀
    if not getattr(settings_row, "monthly_report_enabled", True):
        logger.info("monthly_report_skipped_disabled", user_id=str(user.id))
        return

    dedup_key = monthly_report_sent_key(user.id, month_key)
    async with AsyncSessionLocal() as db:
        # 재시작·misfire·catch-up 잡과 겹쳐도 한 번만 보낸다 — 확인 후 발송이 아니라 먼저 선점한다(plans/122 A4).
        # 선점은 짧게 잡는다: 발송 중 프로세스가 죽어도 그달 리포트가 영영 막히지 않게(발송 후 전체 TTL로 연장)
        if not await claim_durable(db, dedup_key, ttl=_SENDING_CLAIM_TTL):
            logger.info("monthly_report_skipped_already_sent", user_id=str(user.id), month=month_key)
            return
    try:
        sent = await _build_and_send(user, to_email, report_month, month_key, cache)
    except BaseException:
        await _release_claim(dedup_key)
        raise
    if not sent:
        await _release_claim(dedup_key)
        return

    # 발송 확정(선점 연장)을 인앱 기록과 분리해 먼저 커밋한다 — 둘을 한 커밋에 묶으면 그 커밋 실패 시 30분 선점만
    # 남아 1~3일 시간별 catch-up이 같은 리포트를 다시 보낸다(plans/156 A6). 일시 오류에 대비해 한 번 더 시도한다.
    await _confirm_claim(dedup_key)
    async with AsyncSessionLocal() as db:
        db.add(
            AlertHistory(
                user_id=user.id,
                alert_type="MONTHLY_REPORT",
                message=f"{report_month} 월간 포트폴리오 리포트가 발송되었습니다.",
            )
        )
        await db.commit()

    logger.info("monthly_report_sent", user_id=str(user.id), to=mask_email(to_email), month=report_month)


async def _confirm_claim(dedup_key: str, attempts: int = 2) -> None:
    for attempt in range(attempts):
        try:
            async with AsyncSessionLocal() as db:
                await set_durable(db, dedup_key, "1", ttl=TTL_MONTHLY_REPORT_SENT)
            return
        except Exception:
            if attempt == attempts - 1:
                raise
            logger.warning("monthly_report_claim_confirm_retry", key=dedup_key)


async def _release_claim(dedup_key: str) -> None:
    async with AsyncSessionLocal() as db:
        await delete_durable(db, dedup_key)


async def _build_and_send(user, to_email: str, report_month: str, month_key: str, cache: CacheStoreType) -> bool:
    async with AsyncSessionLocal() as db:
        summary = await get_dashboard_summary(user.id, db, cache)
        year_figures = await _report_year_figures(user.id, db, summary, int(month_key[:4]))
        # 대시보드 요약은 화면에 안 쓰는 월별 추이를 더 이상 담지 않는다(plans/151 B1)
        monthly_trend: list[dict] = await get_monthly_trend(user.id, db, cache)
        mom_change_krw, mom_change_pct = _mom_change(monthly_trend, month_key)
        # 전월 대비를 순입금과 시장 손익으로 나눈다 — 입금만 해도 "수익"처럼 보이지 않게(plans/212 D4).
        # 월별 추이는 그달 마지막 동기화 값이라 경계가 며칠 어긋날 수 있는 근사다
        mom_net_deposit_krw = (
            await get_net_deposits_between(user.id, db, *_month_bounds(month_key))
            if mom_change_krw is not None
            else None
        )

    sent = await send_monthly_report_email(
        to_email=to_email,
        report_month=report_month,
        total_assets_krw=float(summary.get("total_assets_krw") or 0),
        mom_change_krw=mom_change_krw,
        mom_change_pct=mom_change_pct,
        mom_net_deposit_krw=mom_net_deposit_krw,
        annual_return_pct=summary.get("annual_return_pct"),
        xirr_pct=summary.get("xirr_pct"),
        goal_amount=summary.get("goal_amount"),
        goal_achievement_pct=summary.get("goal_achievement_pct"),
        annual_deposit_goal=summary.get("annual_deposit_goal"),
        deposit_achievement_pct=year_figures["deposit_achievement_pct"],
        annual_dividends_received=year_figures["annual_dividends_received"],
        asset_allocation=summary.get("asset_allocation") or [],
    )
    return sent
