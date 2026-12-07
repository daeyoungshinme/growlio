"""적립 챌린지 독려 알림 Job — 매월 25일 09:00 KST 실행.

이번 달 아직 목표를 채우지 못한 활성 입금 챌린지에 대해 이메일/푸시로 독려한다.
"""

from __future__ import annotations

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.job_runner import report_job_failure, run_per_user
from app.jobs._job_helpers import challenge_reminder_recipients, run_alert_job
from app.models.challenge import CHALLENGE_ACTIVE, CHALLENGE_DEPOSIT, InvestmentChallenge
from app.models.user import User, UserSettings
from app.services import challenge_service
from app.services.alerts._dispatch import dispatch_dual_channel_alert
from app.services.notifications.email_service import send_challenge_reminder_email
from app.utils.cache_keys import CacheStoreType
from app.utils.durable_state import claim_durable, delete_durable
from app.utils.kst import month_label as _month_label
from app.utils.kst import now_kst

logger = structlog.get_logger()

_CONCURRENCY = 3
_DEDUP_TTL = 45 * 24 * 3600  # 45일 — 다음 달 발송 전까지만 유지되면 충분


def _reminder_dedup_key(challenge_id, month: str) -> str:
    return f"challenge_reminder:{challenge_id}:{month}"


async def run_challenge_deposit_reminder() -> None:
    """매월 25일 09:00 KST — 이번 달 적립을 아직 안 한 입금 챌린지 독려."""
    await run_alert_job(_run_challenge_deposit_reminder, "challenge_deposit_reminder_job", needs_cache=True)


async def _run_challenge_deposit_reminder(db: AsyncSession, cache: CacheStoreType) -> None:
    users = await challenge_reminder_recipients(db)
    await run_per_user(
        users,
        lambda user, settings_row, to_email: _check_user(user, settings_row, to_email, cache),
        concurrency=_CONCURRENCY,
        failure_event="challenge_deposit_reminder_failed",
        release_session=db,
    )


async def _check_user(user: User, settings_row: UserSettings, to_email: str, cache: CacheStoreType) -> None:
    month = now_kst().strftime("%Y-%m")
    async with AsyncSessionLocal() as db:
        challenges = (
            (
                await db.execute(
                    select(InvestmentChallenge).where(
                        InvestmentChallenge.user_id == user.id,
                        InvestmentChallenge.status == CHALLENGE_ACTIVE,
                        InvestmentChallenge.challenge_type == CHALLENGE_DEPOSIT,
                        InvestmentChallenge.reminder_enabled == True,
                        challenge_service.not_expired_clause(month),
                    )
                )
            )
            .scalars()
            .all()
        )
        for challenge in challenges:
            # 챌린지 단위 savepoint — 한 챌린지의 예외가 같은 유저의 나머지 챌린지 발송을 막지 않게.
            # 내부 헬퍼는 전부 commit=False라 savepoint 해제 뒤 챌린지마다 커밋한다.
            try:
                async with db.begin_nested():
                    await _remind_one(db, user, settings_row, challenge, to_email, month)
                await db.commit()
            except Exception as e:
                report_job_failure(
                    "challenge_deposit_reminder_failed", e, user_id=str(user.id), challenge_id=str(challenge.id)
                )


async def _remind_one(db, user, settings_row, challenge, to_email: str, month: str) -> None:
    if challenge.start_month > month:
        return  # 아직 시작 전(다음 달부터) — 이번 달 적립을 독려할 대상이 아니다
    progress = await challenge_service.compute_progress(challenge, user.id, db)
    done = progress.this_month_target_met if challenge.target_amount else progress.this_month_satisfied
    if done:
        return
    key = _reminder_dedup_key(challenge.id, month)
    # 확인 후 발송이면 catch-up 잡과 겹칠 때 두 번 보낸다 — savepoint 안에서 먼저 선점한다(plans/122 A4)
    if not await claim_durable(db, key, ttl=_DEDUP_TTL, commit=False):
        return

    target_amount = float(challenge.target_amount) if challenge.target_amount else None
    body = "이번 달 적립을 아직 완료하지 않았어요 — 습관을 이어가세요."
    sent = await dispatch_dual_channel_alert(
        db,
        user.id,
        event_prefix="challenge_reminder",
        alert_type="CHALLENGE_REMINDER",
        history_message=f"[{challenge.title}] {_month_label(month)} 적립 미완료 — 이번 달 안에 적립하세요",
        send_email=lambda: send_challenge_reminder_email(
            to_email=to_email,
            title=challenge.title,
            month_label=_month_label(month),
            this_month_net_krw=progress.this_month_net_krw,
            target_amount=target_amount,
            current_streak=progress.current_streak,
        ),
        push_title="이번 달 적립 잊지 마세요",
        push_body=f"{challenge.title} — {body}",
        push_type="CHALLENGE_REMINDER",
        fcm_token=settings_row.fcm_token,
        commit=False,
    )
    if not sent:
        await delete_durable(db, key, commit=False)  # 다음 실행이 다시 시도하게 선점을 푼다
        return
    logger.info("challenge_reminder_sent", user_id=str(user.id), challenge_id=str(challenge.id))
