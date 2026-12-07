"""적립식 투자 챌린지 서비스 — 진행률/스트릭 계산 + CRUD.

진행률·스트릭은 저장하지 않고 매 조회 시 `transactions`/스냅샷에서 재계산한다.
스트릭 기본 단위는 "해당 월 순입금 > 0" — 목표액(target_amount)을 나중에 수정해도 과거
스트릭이 소급 변경되지 않도록 한다(dca_service의 소급 재계산 함정 회피).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from dateutil.relativedelta import relativedelta
from sqlalchemy import ColumnElement, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import release_read_connection
from app.exceptions import BadRequestError
from app.models.challenge import (
    CHALLENGE_ACTIVE,
    CHALLENGE_DEPOSIT,
    CHALLENGE_RETURN_PCT,
    CHALLENGE_TARGET_VALUE,
    InvestmentChallenge,
)
from app.schemas.challenge import (
    ChallengeCreate,
    ChallengeMonth,
    ChallengeProgress,
    ChallengeResponse,
    ChallengeSummary,
    ChallengeUpdate,
)
from app.services._settings_queries import get_or_create_settings
from app.services.portfolio.composition_calculator import build_asset_totals, exclude_real_estate
from app.utils.cache_invalidation import invalidate_user_caches
from app.utils.cache_keys import (
    TTL_CHALLENGE_PROGRESS,
    CacheStoreType,
    challenge_progress_key,
    get_cached_json,
    set_cached_json,
)
from app.utils.kst import month_key as _month_key
from app.utils.kst import today_kst
from app.utils.numbers import opt_float

_NUDGE_DAY_OF_MONTH = 20  # 이 날짜 이후부터 "이번 달 아직 적립 안 함"을 네비 배지로 노출


def not_expired_clause(month: str) -> ColumnElement[bool]:
    """마감월이 없거나 `month` 이후인 챌린지 — 마감 지난 챌린지에 독려·결산·배지를 내지 않는다."""
    return or_(InvestmentChallenge.deadline_month.is_(None), InvestmentChallenge.deadline_month >= month)


def _months_between(from_month: str, to_month: str) -> int:
    fy, fm = (int(x) for x in from_month.split("-"))
    ty, tm = (int(x) for x in to_month.split("-"))
    return (ty - fy) * 12 + (tm - fm)


def _add_months(month_str: str, delta: int) -> str:
    y, m = (int(x) for x in month_str.split("-"))
    return _month_key(date(y, m, 1) + relativedelta(months=delta))


def _iter_months(start_month: str, end_month: str) -> list[str]:
    """start_month..end_month(포함) 월 키 리스트. start > end면 빈 리스트."""
    if start_month > end_month:
        return []
    out = []
    cur = start_month
    while cur <= end_month:
        out.append(cur)
        cur = _add_months(cur, 1)
    return out


async def _monthly_net_deposits(
    user_id: uuid.UUID,
    db: AsyncSession,
    start_month: str,
    account_id: uuid.UUID | None,
) -> dict[str, float]:
    """start_month 이후 각 월의 순입금(DEPOSIT - WITHDRAWAL) 합계. {"2026-01": 500000.0, ...}"""
    base_sql = """
        SELECT to_char(t.transaction_date, 'YYYY-MM') AS month,
               SUM(CASE WHEN t.transaction_type = 'DEPOSIT' THEN t.amount ELSE -t.amount END) AS net
        FROM transactions t
        LEFT JOIN asset_accounts a ON a.id = t.account_id
        WHERE t.user_id = :user_id
          AND t.transaction_type IN ('DEPOSIT', 'WITHDRAWAL')
          AND t.transaction_date >= :start_date
    """
    # 월 문자열 비교(to_char) 대신 날짜 비교 — transaction_date 인덱스를 탄다
    params: dict[str, Any] = {"user_id": str(user_id), "start_date": date.fromisoformat(f"{start_month}-01")}
    if account_id is not None:
        base_sql += " AND t.account_id = :account_id"
        params["account_id"] = str(account_id)
    else:
        # 전체 계좌 챌린지: 계좌 미지정 입출금은 유지, 삭제(soft)된 계좌 입출금은 제외
        base_sql += " AND (t.account_id IS NULL OR a.is_active = TRUE)"
    sql = text(base_sql + " GROUP BY 1")
    result = await db.execute(sql, params)
    return {row.month: float(row.net) for row in result.all()}


def _compute_streaks(
    monthly_net: dict[str, float], start_month: str, current_month: str, end_month: str | None = None
) -> tuple[int, int]:
    """(current_streak, longest_streak) 반환.

    current_streak: 가장 최근 월부터 연속으로 순입금>0인 개월수(이번 달이 아직 미입금이면 이번 달은 건너뜀).
    longest_streak: start_month..current_month 전체에서 순입금>0의 최장 연속 구간.
    end_month(마감월)가 current_month보다 이르면 그 달까지만 센다 — 마감 뒤 입금은 챌린지와 무관하다.
    """
    last = min(current_month, end_month) if end_month else current_month
    months = _iter_months(start_month, last)
    if not months:
        return 0, 0

    def satisfied(m: str) -> bool:
        return monthly_net.get(m, 0.0) > 0

    current_streak = 0
    for m in reversed(months):
        if satisfied(m):
            current_streak += 1
        elif m == current_month:
            continue  # 이번 달은 아직 입금 기회가 남아 스트릭을 끊지 않음
        else:
            break

    longest_streak = 0
    run = 0
    for m in months:
        if satisfied(m):
            run += 1
            longest_streak = max(longest_streak, run)
        else:
            run = 0
    return current_streak, longest_streak


def _build_months(
    monthly_net: dict[str, float],
    start_month: str,
    current_month: str,
    target_amount: float | None,
    end_month: str | None = None,
) -> list[ChallengeMonth]:
    out = []
    last = min(current_month, end_month) if end_month else current_month
    for m in _iter_months(start_month, last):
        net = monthly_net.get(m, 0.0)
        satisfied = net > 0
        target_met = (net >= target_amount) if target_amount else satisfied
        out.append(ChallengeMonth(month=m, net_krw=net, satisfied=satisfied, target_met=target_met))
    return out


def _current_return_pct(summary: dict[str, Any]) -> float | None:
    xirr = summary.get("xirr_pct")
    annual = summary.get("annual_return_pct")
    cumulative = summary.get("cumulative_return_pct")
    if xirr is not None:
        return float(xirr)
    if annual is not None:
        return float(annual)
    return opt_float(cumulative)


async def compute_progress(
    challenge: InvestmentChallenge,
    user_id: uuid.UUID,
    db: AsyncSession,
    cache: CacheStoreType = None,
    monthly_net: dict[str, float] | None = None,
    as_of_month: str | None = None,
) -> ChallengeProgress:
    """`monthly_net`(계좌별 월 순입금, 시작월 이전 키가 섞여도 무방)을 넘기면 입금 챌린지 조회를 건너뛴다.

    `as_of_month`(YYYY-MM)는 마감 판정 기준 월 — 다음 달 1일에 지난달을 결산하는 잡이 넘긴다. 없으면 이번 달.
    오늘 기준으로 판정하면 지난달이 마감인 수익률·목표 금액 챌린지는 이미 만료라 진행률이 비어 결산이 완료를 못 본다.
    """
    current_month = _month_key(today_kst())
    expiry_month = as_of_month or current_month
    deadline = challenge.deadline_month
    deadline_fields: dict[str, Any] = {}
    if deadline:
        deadline_fields = {
            "is_expired": deadline < expiry_month,
            "months_left": max(0, _months_between(current_month, deadline)),
        }

    if challenge.challenge_type == CHALLENGE_DEPOSIT:
        target_amount = float(challenge.target_amount) if challenge.target_amount else None
        if monthly_net is None:
            monthly_net = await _monthly_net_deposits(user_id, db, challenge.start_month, challenge.account_id)
        current_streak, longest_streak = _compute_streaks(monthly_net, challenge.start_month, current_month, deadline)
        months = _build_months(monthly_net, challenge.start_month, current_month, target_amount, deadline)
        this_month = next((mo for mo in months if mo.month == current_month), None)
        progress_pct: float | None = None
        if challenge.target_months:
            progress_pct = round(min(current_streak / challenge.target_months * 100, 100.0), 1)
        return ChallengeProgress(
            progress_pct=progress_pct,
            current_streak=current_streak,
            longest_streak=longest_streak,
            this_month_net_krw=this_month.net_krw if this_month else 0.0,
            this_month_satisfied=this_month.satisfied if this_month else False,
            this_month_target_met=this_month.target_met if this_month else False,
            months=months,
            **deadline_fields,
        )

    if deadline_fields.get("is_expired") and challenge.challenge_type in (CHALLENGE_RETURN_PCT, CHALLENGE_TARGET_VALUE):
        # 마감이 지난 수익률·목표 금액 챌린지는 지금 자산으로 진행률을 다시 계산하지 않는다 — 마감 뒤 상승분으로
        # "기한 종료"와 "100%"가 함께 보였다. 마감 당시 값은 저장하지 않는 설계라 진행률을 비운다(plans/146 B5)
        return ChallengeProgress(**deadline_fields)

    if challenge.challenge_type == CHALLENGE_RETURN_PCT:
        from app.services.portfolio.asset_aggregator import get_dashboard_summary

        summary = await get_dashboard_summary(user_id, db, cache)
        cur = _current_return_pct(summary)
        target_pct = opt_float(challenge.target_pct)
        progress_pct = None
        if target_pct and target_pct > 0 and cur is not None:
            progress_pct = round(cur / target_pct * 100, 1)
        return ChallengeProgress(progress_pct=progress_pct, current_return_pct=cur, **deadline_fields)

    if challenge.challenge_type == CHALLENGE_TARGET_VALUE:
        total, _, _, by_type = await build_asset_totals(user_id, db, cache)
        cur_val = exclude_real_estate(total, by_type)
        target_amount = float(challenge.target_amount) if challenge.target_amount else None
        progress_pct = round(cur_val / target_amount * 100, 1) if target_amount else None
        return ChallengeProgress(progress_pct=progress_pct, current_value_krw=cur_val, **deadline_fields)

    return ChallengeProgress(**deadline_fields)


def _serialize(challenge: InvestmentChallenge, progress: ChallengeProgress) -> ChallengeResponse:
    return ChallengeResponse(
        id=challenge.id,
        title=challenge.title,
        challenge_type=challenge.challenge_type,
        target_amount=opt_float(challenge.target_amount),
        target_pct=opt_float(challenge.target_pct),
        target_months=challenge.target_months,
        account_id=challenge.account_id,
        start_month=challenge.start_month,
        deadline_month=challenge.deadline_month,
        reminder_enabled=challenge.reminder_enabled,
        status=challenge.status,
        completed_at=challenge.completed_at.isoformat() if challenge.completed_at else None,
        created_at=challenge.created_at.isoformat() if challenge.created_at else "",
        progress=progress,
    )


async def _fetch_challenges(user_id: uuid.UUID, db: AsyncSession) -> list[InvestmentChallenge]:
    result = await db.execute(
        select(InvestmentChallenge)
        .where(InvestmentChallenge.user_id == user_id)
        .order_by(InvestmentChallenge.created_at.desc())
    )
    return list(result.scalars().all())


async def list_challenges_with_progress(
    user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType = None
) -> list[ChallengeResponse]:
    cached = await get_cached_json(cache, challenge_progress_key(user_id))
    if cached is not None:
        return [ChallengeResponse(**item) for item in cached]

    challenges = await _fetch_challenges(user_id, db)
    # RETURN_PCT는 대시보드 single-flight(최대 15초)를 기다린다 — 앱 시작 때 대시보드와 겹치므로 그동안
    # 커넥션을 쥐지 않게 먼저 반납한다(plans/125 A6). 이후 쿼리는 새 트랜잭션을 연다
    await release_read_connection(db)
    # 입금 챌린지는 계좌(또는 전체)마다 가장 이른 시작월부터 한 번만 조회해 나눠 쓴다 — 챌린지마다 SQL 1회였다
    earliest_start: dict[uuid.UUID | None, str] = {}
    for ch in challenges:
        if ch.challenge_type == CHALLENGE_DEPOSIT:
            prev = earliest_start.get(ch.account_id)
            earliest_start[ch.account_id] = min(prev, ch.start_month) if prev else ch.start_month
    net_by_account = {
        account_id: await _monthly_net_deposits(user_id, db, start, account_id)
        for account_id, start in earliest_start.items()
    }
    responses = []
    for ch in challenges:
        net = net_by_account.get(ch.account_id) if ch.challenge_type == CHALLENGE_DEPOSIT else None
        progress = await compute_progress(ch, user_id, db, cache, monthly_net=net)
        responses.append(_serialize(ch, progress))

    await set_cached_json(
        cache,
        challenge_progress_key(user_id),
        [r.model_dump(mode="json") for r in responses],
        TTL_CHALLENGE_PROGRESS,
    )
    return responses


async def get_challenge_response(
    challenge: InvestmentChallenge, user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType = None
) -> ChallengeResponse:
    progress = await compute_progress(challenge, user_id, db, cache)
    return _serialize(challenge, progress)


async def create_challenge(
    user_id: uuid.UUID, db: AsyncSession, payload: ChallengeCreate, cache: CacheStoreType = None
) -> InvestmentChallenge:
    challenge = InvestmentChallenge(
        user_id=user_id,
        title=payload.title,
        challenge_type=payload.challenge_type,
        target_amount=payload.target_amount,
        target_pct=payload.target_pct,
        target_months=payload.target_months,
        account_id=payload.account_id,
        start_month=payload.start_month,
        deadline_month=payload.deadline_month,
        reminder_enabled=payload.reminder_enabled,
        status=CHALLENGE_ACTIVE,
    )
    db.add(challenge)
    if payload.reminder_enabled:
        # 챌린지별 알림 토글은 기본 ON이라, 사용자가 이걸 켠 채로 챌린지를 만든 시점에
        # "알림을 받고 싶다"는 의사가 이미 표현된 것으로 보고 전역 옵트인도 함께 켠다.
        # 이걸 안 하면 발송 잡이 전역 플래그(기본 OFF)로 먼저 걸러져 알림이 조용히 안 나간다.
        settings_row = await get_or_create_settings(db, user_id)
        if not settings_row.challenge_reminders_enabled:
            settings_row.challenge_reminders_enabled = True
    await db.commit()
    await db.refresh(challenge)
    await invalidate_challenge_cache(cache, user_id)
    return challenge


async def update_challenge(
    challenge: InvestmentChallenge, db: AsyncSession, payload: ChallengeUpdate, cache: CacheStoreType = None
) -> InvestmentChallenge:
    data = payload.model_dump(exclude_unset=True)
    new_deadline = data.get("deadline_month")
    if new_deadline is not None and new_deadline < challenge.start_month:
        # 시작월보다 이른 마감은 진행 월이 비어 진행률 0인 챌린지가 영구히 남는다
        raise BadRequestError("마감 월은 시작 월보다 빠를 수 없습니다")
    for field in ("title", "target_amount", "target_pct", "target_months", "deadline_month", "reminder_enabled"):
        if field in data:
            setattr(challenge, field, data[field])
    if "status" in data and data["status"] is not None:
        challenge.status = data["status"]
        if data["status"] == "COMPLETED" and challenge.completed_at is None:
            challenge.completed_at = datetime.now(UTC)
        elif data["status"] != "COMPLETED":
            # 완료 → 진행 중 복귀 시 완료 시각이 남으면 "완료됨"처럼 보인다
            challenge.completed_at = None
    await db.commit()
    await db.refresh(challenge)
    await invalidate_challenge_cache(cache, challenge.user_id)
    return challenge


async def delete_challenge(challenge: InvestmentChallenge, db: AsyncSession, cache: CacheStoreType = None) -> None:
    user_id = challenge.user_id
    await db.delete(challenge)
    await db.commit()
    await invalidate_challenge_cache(cache, user_id)


async def get_challenge_summary(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType = None) -> ChallengeSummary:
    today = today_kst()
    if today.day < _NUDGE_DAY_OF_MONTH:
        # 배지·지금 할 일 모두 needs_attention만 본다 — 20일 전엔 결과가 정해져 있으니 쿼리하지 않는다(plans/125 B6)
        return ChallengeSummary(needs_attention=False, count=0)
    current_month = _month_key(today)
    result = await db.execute(
        select(InvestmentChallenge).where(
            InvestmentChallenge.user_id == user_id,
            InvestmentChallenge.status == CHALLENGE_ACTIVE,
            InvestmentChallenge.challenge_type == CHALLENGE_DEPOSIT,
            InvestmentChallenge.reminder_enabled == True,
            # 아직 시작 전(다음 달부터)인 챌린지에 "이번 달 미완료" 배지를 띄우지 않는다
            InvestmentChallenge.start_month <= current_month,
            not_expired_clause(current_month),
        )
    )
    challenges = list(result.scalars().all())
    # 같은 계좌(또는 전체 계좌) 챌린지가 여러 개여도 이번 달 순입금은 계좌당 한 번만 조회한다
    net_by_account: dict[uuid.UUID | None, float] = {}
    unmet = 0
    for ch in challenges:
        if ch.account_id not in net_by_account:
            monthly_net = await _monthly_net_deposits(user_id, db, current_month, ch.account_id)
            net_by_account[ch.account_id] = monthly_net.get(current_month, 0.0)
        if net_by_account[ch.account_id] <= 0:
            unmet += 1
    return ChallengeSummary(needs_attention=(unmet > 0 and today.day >= _NUDGE_DAY_OF_MONTH), count=unmet)


async def invalidate_challenge_cache(cache: CacheStoreType, user_id: uuid.UUID) -> None:
    await invalidate_user_caches(cache, challenge_progress_key(user_id))
