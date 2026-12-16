"""자산 집계 대시보드 오케스트레이터."""

from __future__ import annotations

import asyncio
import uuid
from datetime import date
from typing import Any

import structlog
from sqlalchemy import bindparam, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import POSITION_STOCK_ASSET_TYPES
from app.core.database import AsyncSessionLocal
from app.core.job_runner import report_handled_failure
from app.core.timing import StepTimer
from app.models.user import UserSettings
from app.services._settings_queries import get_settings_row
from app.services.dca_service import compute_goal_expected_month
from app.services.dividend.aggregator import get_dividend_summary
from app.services.fx_gain_service import get_fx_gain
from app.services.portfolio.composition_calculator import (
    build_asset_totals,
    exclude_real_estate,
)
from app.services.portfolio.portfolio_service import build_portfolio_overview
from app.services.portfolio.returns_calculator import calc_returns
from app.services.portfolio.returns_calculator import calc_xirr as _calc_xirr
from app.utils.cache_keys import (
    TTL_DASHBOARD_HOME_EXTRAS,
    TTL_DASHBOARD_HOME_EXTRAS_FAILED,
    TTL_DASHBOARD_SUMMARY,
    TTL_MONTHLY_TREND,
    CacheStoreType,
    dashboard_home_extras_key,
    dashboard_summary_key,
    dividend_summary_key,
    dividend_ticker_summary_key,
    get_cached_json,
    monthly_trend_key,
    set_cached_json,
)
from app.utils.inproc_lock import single_flight_fetch
from app.utils.kst import today_kst

logger = structlog.get_logger()


def _trend_window_start(today: date) -> date:
    """12개월 창의 시작(11개월 전 월 1일). DB CURRENT_DATE는 UTC라 KST 1일 새벽에 한 달 밀린다."""
    months = today.year * 12 + today.month - 1 - 11
    return date(months // 12, months % 12 + 1, 1)


async def get_monthly_trend(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType = None) -> list[dict]:
    """최근 12개월 월별 총자산 추이. is_active/include_in_total 계좌만 집계."""
    cache_key = monthly_trend_key(user_id)
    cached = await get_cached_json(cache, cache_key)
    if cached is not None:
        return cached

    result = await db.execute(
        text("""
            WITH ranked AS (
                SELECT
                    date_trunc('month', s.snapshot_date)::date AS month,
                    s.amount_krw,
                    ROW_NUMBER() OVER (
                        PARTITION BY s.account_id, date_trunc('month', s.snapshot_date)
                        ORDER BY s.snapshot_date DESC
                    ) AS rn
                FROM asset_snapshots s
                JOIN asset_accounts a ON a.id = s.account_id
                WHERE s.user_id = :uid
                    AND a.is_active = TRUE
                    AND a.include_in_total = TRUE
                    AND s.snapshot_date >= :start_date
            )
            SELECT month, SUM(amount_krw) AS total_krw
            FROM ranked
            WHERE rn = 1
            GROUP BY month
            ORDER BY month
        """),
        {"uid": str(user_id), "start_date": _trend_window_start(today_kst())},
    )
    data = [{"month": str(row.month), "total_krw": float(row.total_krw)} for row in result]

    await set_cached_json(cache, cache_key, data, TTL_MONTHLY_TREND)
    return data


async def _get_scalar_init_data(
    user_id: uuid.UUID, db: AsyncSession, year: int | None = None
) -> tuple[date | None, float, float, float]:
    """first_snap_date + net_deposits_ytd + non_stock_first_total +
    non_stock_net_flows_after를 CTE 단일 쿼리로 조회.

    non_stock_first_total/non_stock_net_flows_after: 주식 계좌(constants.POSITION_STOCK_ASSET_TYPES)를
    제외한 계좌만의 첫 스냅샷 합계·순입금 — 주식은 매입원가(avg_price 기반 total_invested)로 별도
    계산하므로(get_dashboard_summary 참고) 여기서는 이중계산 방지를 위해 제외한다.
    first_snap_date는 연환산 기간 계산용으로 전체 계좌 기준을 유지한다.
    순입금은 `year`(기본 올해) 기준이다.
    """
    if year is None:
        year = today_kst().year
    row = (
        await db.execute(
            text("""
                WITH
                  paf AS (
                    SELECT s.account_id, MIN(s.snapshot_date) AS first_date
                    FROM asset_snapshots s
                    JOIN asset_accounts a ON a.id = s.account_id
                    WHERE s.user_id = :uid
                      AND a.is_active = TRUE
                      AND a.include_in_total = TRUE
                    GROUP BY s.account_id
                  ),
                  fs AS (
                    SELECT MIN(paf.first_date) AS first_date
                    FROM paf
                  ),
                  paf_ns AS (
                    SELECT s.account_id, MIN(s.snapshot_date) AS first_date
                    FROM asset_snapshots s
                    JOIN asset_accounts a ON a.id = s.account_id
                    WHERE s.user_id = :uid
                      AND a.is_active = TRUE
                      AND a.include_in_total = TRUE
                      AND a.asset_type NOT IN :stock_types
                    GROUP BY s.account_id
                  ),
                  fs_ns AS (
                    SELECT COALESCE(SUM(s.amount_krw), 0) AS non_stock_first_total
                    FROM paf_ns
                    JOIN asset_snapshots s ON s.account_id = paf_ns.account_id
                      AND s.snapshot_date = paf_ns.first_date
                  ),
                  nd AS (
                    -- 계좌 미지정 입출금(account_id NULL)은 유지하고, 삭제(soft)·합산 제외 계좌는 뺀다
                    SELECT COALESCE(
                      SUM(CASE WHEN t.transaction_type = 'DEPOSIT' THEN t.amount ELSE -t.amount END), 0
                    ) AS net
                    FROM transactions t
                    LEFT JOIN asset_accounts a ON a.id = t.account_id
                    WHERE t.user_id = :uid
                      -- 범위 조건 — EXTRACT(year)는 transaction_date 인덱스를 타지 못한다(plans/129 B4)
                      AND t.transaction_date >= :year_start AND t.transaction_date < :next_year_start
                      AND t.transaction_type IN ('DEPOSIT', 'WITHDRAWAL')
                      AND (t.account_id IS NULL OR (a.is_active = TRUE AND a.include_in_total = TRUE))
                  ),
                  net_after_ns AS (
                    SELECT COALESCE(
                      SUM(CASE WHEN t.transaction_type = 'DEPOSIT' THEN t.amount ELSE -t.amount END), 0
                    ) AS non_stock_net_flows_after
                    FROM transactions t
                    JOIN paf_ns ON paf_ns.account_id = t.account_id
                    WHERE t.user_id = :uid
                      AND t.transaction_type IN ('DEPOSIT', 'WITHDRAWAL')
                      AND t.transaction_date > paf_ns.first_date
                  )
                SELECT fs.first_date, nd.net,
                       fs_ns.non_stock_first_total, net_after_ns.non_stock_net_flows_after
                FROM fs, nd, fs_ns, net_after_ns
            """).bindparams(bindparam("stock_types", expanding=True)),
            {
                "uid": str(user_id),
                "year_start": date(year, 1, 1),
                "next_year_start": date(year + 1, 1, 1),
                "stock_types": sorted(POSITION_STOCK_ASSET_TYPES),
            },
        )
    ).first()
    first_snap = row.first_date if row else None
    net_deposits = float(row.net) if row else 0.0
    non_stock_first_total = float(row.non_stock_first_total) if row else 0.0
    non_stock_net_flows_after = float(row.non_stock_net_flows_after) if row else 0.0
    return (
        first_snap,
        net_deposits,
        non_stock_first_total,
        non_stock_net_flows_after,
    )


async def _get_daily_change(user_id: uuid.UUID, db: AsyncSession, total_assets_krw: float) -> dict[str, Any]:
    """홈 "어제보다" — 최근 스냅샷일과 계좌별 직전 스냅샷의 차이에서 그 사이 기록된 입출금을 뺀 값.

    가장 최근 스냅샷일(보통 오늘)에 스냅샷이 있는 계좌만 비교한다 — 그날 동기화되지 않은 계좌는 변동 0,
    직전 스냅샷이 없는 새 계좌는 비교에서 뺀다(추가한 금액이 수익으로 보이지 않게). 거래 기록이 없는 입출금
    (자동 가져오기를 끈 증권 계좌 입금, 수기 계좌 `manual_amount` 수정 — 예수금 수정만 입출금으로 남는다)은 빼지 못해
    변동에 섞인다. 거래에는 시각이 없어, 그날 마지막 동기화 뒤의 입금은 다음 날 변동에 섞인다.
    비율의 분모는 전체 자산에서 변동을 뺀 값(어제 자산 + 그 사이 입출금)이다.
    """
    empty: dict[str, Any] = {"daily_change_krw": None, "daily_change_pct": None, "daily_change_base_date": None}
    rows = (
        await db.execute(
            text("""
                WITH
                  acc AS (
                    SELECT id FROM asset_accounts
                    WHERE user_id = :uid AND is_active = TRUE AND include_in_total = TRUE
                  ),
                  ref AS (
                    SELECT MAX(s.snapshot_date) AS d
                    FROM asset_snapshots s JOIN acc ON acc.id = s.account_id
                    WHERE s.snapshot_date <= :today
                  ),
                  cur AS (
                    SELECT s.account_id, s.amount_krw
                    FROM asset_snapshots s JOIN acc ON acc.id = s.account_id, ref
                    WHERE s.snapshot_date = ref.d
                  ),
                  prev AS (
                    SELECT DISTINCT ON (s.account_id) s.account_id, s.snapshot_date, s.amount_krw
                    FROM asset_snapshots s JOIN cur ON cur.account_id = s.account_id, ref
                    WHERE s.snapshot_date < ref.d
                    ORDER BY s.account_id, s.snapshot_date DESC
                  ),
                  flows AS (
                    SELECT t.account_id, SUM(
                      CASE WHEN t.transaction_type = 'DEPOSIT' THEN t.amount ELSE -t.amount END
                    ) AS net
                    FROM transactions t JOIN prev ON prev.account_id = t.account_id, ref
                    WHERE t.user_id = :uid
                      AND t.transaction_type IN ('DEPOSIT', 'WITHDRAWAL')
                      AND t.transaction_date > prev.snapshot_date AND t.transaction_date <= ref.d
                    GROUP BY t.account_id
                  )
                SELECT prev.snapshot_date AS prev_date, cur.amount_krw AS cur_amount,
                       prev.amount_krw AS prev_amount, COALESCE(flows.net, 0) AS net_flow
                FROM cur
                JOIN prev ON prev.account_id = cur.account_id
                LEFT JOIN flows ON flows.account_id = cur.account_id
            """),
            {"uid": str(user_id), "today": today_kst()},
        )
    ).all()
    if not rows:
        return empty
    change = sum(float(r.cur_amount) - float(r.prev_amount) - float(r.net_flow) for r in rows)
    base = total_assets_krw - change
    return {
        "daily_change_krw": round(change),
        "daily_change_pct": round(change / base * 100, 2) if base > 0 else None,
        # 계좌마다 직전 스냅샷일이 다를 수 있다 — 화면은 가장 최근 것으로 "어제보다"/"M/D 대비"를 고른다
        "daily_change_base_date": max(r.prev_date for r in rows).isoformat(),
    }


async def get_net_deposits_for_year(user_id: uuid.UUID, db: AsyncSession, year: int) -> float:
    """`year`의 순입금(입금 − 출금) — 대시보드 `deposit_achievement_pct`와 같은 집계 기준."""
    _, net_deposits, _, _ = await _get_scalar_init_data(user_id, db, year)
    return net_deposits


async def get_net_deposits_between(user_id: uuid.UUID, db: AsyncSession, start: date, end: date) -> float:
    """`start` 이상 `end` 미만의 순입금(입금 − 출금) — 연간 순입금(`_get_scalar_init_data` nd)과 같은 계좌 조건.

    계좌 미지정 입출금은 넣고, 삭제(soft)·합산 제외 계좌는 뺀다. 월간 리포트가 "전월 대비"를 순입금과 시장 손익으로
    나눌 때 쓴다(월별 추이도 같은 계좌만 합산한다).
    """
    row = (
        await db.execute(
            text("""
                SELECT COALESCE(
                  SUM(CASE WHEN t.transaction_type = 'DEPOSIT' THEN t.amount ELSE -t.amount END), 0
                ) AS net
                FROM transactions t
                LEFT JOIN asset_accounts a ON a.id = t.account_id
                WHERE t.user_id = :uid
                  AND t.transaction_date >= :start AND t.transaction_date < :end
                  AND t.transaction_type IN ('DEPOSIT', 'WITHDRAWAL')
                  AND (t.account_id IS NULL OR (a.is_active = TRUE AND a.include_in_total = TRUE))
            """),
            {"uid": str(user_id), "start": start, "end": end},
        )
    ).first()
    return float(row.net) if row else 0.0


async def get_dashboard_summary(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType = None) -> dict[str, Any]:
    """전체 자산 집계 + 목표 달성률 + 수익률 계산.

    `/dashboard`·`/insights`·`/challenges`가 앱 시작 시 동시에 이 함수를 부른다 — 콜드 캐시에서 셋이
    각자 계산하면 종목별 배당 외부 API 체인이 최대 3중으로 돌았으므로 single-flight로 한 건만 계산한다.
    """
    cache_key = dashboard_summary_key(user_id)

    async def _read_cache() -> dict[str, Any] | None:
        return await get_cached_json(cache, cache_key)

    cached = await _read_cache()
    if cached is not None:
        return cached
    if cache is None:
        return await _compute_dashboard_summary(user_id, db, cache)

    async def _fetch_and_cache() -> dict[str, Any]:
        return await _compute_dashboard_summary(user_id, db, cache)

    result: dict[str, Any] = await single_flight_fetch(cache, cache_key, _read_cache, _fetch_and_cache)
    return result


async def _compute_dashboard_summary(
    user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType, *, pending_dividends: bool = False
) -> dict[str, Any]:
    """`pending_dividends`면 종목별 배당 외부 조회를 건너뛴 홈 전용 부분 결과 — 배당 칸은 비우고 캐시하지 않는다
    (공용 요약 키에 넣으면 챌린지·인사이트·nestlio가 빈 배당을 받는다)."""
    # 1단계: 서로 논리적으로는 독립적이지만 같은 AsyncSession을 쓰므로 순차 실행
    # (asyncpg/SQLAlchemy AsyncSession은 하나의 커넥션에서 동시 쿼리 실행을 지원하지
    # 않음 — asyncio.gather로 묶으면 병렬화 이득 없이 간헐적 InterfaceError 위험만 생김)
    timer = StepTimer("dashboard_summary_timing")
    (
        first_snap_date,
        net_deposits_ytd,
        non_stock_first_total,
        non_stock_net_flows_after,
    ) = await _get_scalar_init_data(user_id, db)
    settings_row = await get_settings_row(db, user_id)
    timer.mark("init")
    # 월별 추이는 응답 스키마에 없다 — 월간 리포트 잡이 get_monthly_trend로 직접 읽는다(plans/151 B1)
    if pending_dividends:
        # 응답 스키마에 남는 배당 값은 추정 연배당·목표 달성률뿐이라 받은 배당 집계도 건너뛴다
        div_summary: dict[str, Any] = {"annual_received": None, "monthly_breakdown": [], "estimated_annual": None}
    else:
        div_summary = await get_dividend_summary(user_id, db, cache)
    timer.mark("dividends")

    # 2단계: 내부에서 4개 쿼리를 실행하므로 1단계와 분리해 session 충돌 방지
    total_assets_krw, total_invested, stock_value, by_type = await build_asset_totals(user_id, db, cache)
    timer.mark("asset_totals")

    # 3단계: total_assets_krw에 의존
    xirr_pct, xirr_is_estimated = await _calc_xirr(user_id, total_assets_krw, db)
    timer.mark("xirr")

    if (total_invested > 0 or non_stock_first_total > 0) and first_snap_date:
        # 혼합 수익률: 주식은 매입원가(avg_price 기반 total_invested) 기준 실제 손익을,
        # 현금성/부동산 등 나머지는 Growlio 추적 시작 시점 기준 Modified Dietz를 각각 계산해 합산.
        # base = total_invested + non_stock_first_total, net_flows는 비-주식 계좌 거래만 반영
        # (주식 계좌는 거래 기록이 거의 없어 total_invested와 겹치지 않음 — 이중계산 없음).
        # 주식 계좌 예수금(CASH_STOCK)은 total_assets_krw에는 포함되지만 total_invested에는
        # 매입원가만 반영돼 빠져 있으므로, base와 기준을 맞추기 위해 current 쪽에서도 제외한다
        # — 그렇지 않으면 미투자 예수금만큼 대응 원금 없는 가짜 이익이 발생해 누적/연환산
        # 수익률이 폭주한다(현금이 많을수록, 추적 기간이 90일에 가까울수록 심함).
        cash_in_stock_accounts = by_type.get("CASH_STOCK", 0.0)
        annualized_return, cumulative_return = calc_returns(
            total_assets_krw - cash_in_stock_accounts,
            total_invested + non_stock_first_total,
            first_snap_date,
            non_stock_net_flows_after,
        )
    else:
        annualized_return, cumulative_return = None, None
    stock_return_pct = ((stock_value / total_invested) - 1) * 100 if total_invested > 0 else 0.0

    # 부동산은 목표 역산 추천/DCA 복리 곡선 어느 쪽도 성장을 모델링하지 않으므로 목표
    # 달성률 계산에서는 제외한다(부동산 추가만으로 % 왜곡 방지) — total_assets_krw
    # 필드 자체(자산배분 차트 등)는 그대로 부동산을 포함해 반환한다.
    goal = float(settings_row.goal_amount) if settings_row and settings_row.goal_amount else None
    investable_assets_krw = exclude_real_estate(total_assets_krw, by_type)
    goal_pct = (investable_assets_krw / goal * 100) if goal else None
    annual_deposit_goal = (
        float(settings_row.annual_deposit_goal) if settings_row and settings_row.annual_deposit_goal else None
    )
    deposit_achievement_pct = (net_deposits_ytd / annual_deposit_goal * 100) if annual_deposit_goal else None
    goal_annual_return_pct = (
        float(settings_row.goal_annual_return_pct) if settings_row and settings_row.goal_annual_return_pct else None
    )
    actual_return_for_goal = (
        xirr_pct if xirr_pct is not None else annualized_return if annualized_return is not None else cumulative_return
    )
    return_goal_gap_pct = (
        round(actual_return_for_goal - goal_annual_return_pct, 2)
        if goal_annual_return_pct is not None and actual_return_for_goal is not None
        else None
    )
    retirement_target_year = settings_row.retirement_target_year if settings_row else None
    annual_dividend_goal = (
        float(settings_row.annual_dividend_goal) if settings_row and settings_row.annual_dividend_goal else None
    )
    estimated_annual = div_summary.get("estimated_annual")
    dividend_goal_achievement_pct = (
        round(estimated_annual / annual_dividend_goal * 100, 1) if annual_dividend_goal and estimated_annual else None
    )

    result: dict[str, Any] = {
        "total_assets_krw": total_assets_krw,
        "investable_assets_krw": investable_assets_krw,
        "asset_allocation": [
            {"type": k, "amount_krw": v, "pct": v / total_assets_krw * 100 if total_assets_krw else 0}
            for k, v in by_type.items()
        ],
        "goal_amount": goal,
        "goal_achievement_pct": goal_pct,
        "stock_return_pct": stock_return_pct,
        "annual_return_pct": annualized_return,
        "cumulative_return_pct": cumulative_return,
        "xirr_pct": xirr_pct,
        "xirr_is_estimated": xirr_is_estimated,
        "goal_annual_return_pct": goal_annual_return_pct,
        "return_goal_gap_pct": return_goal_gap_pct,
        "retirement_target_year": retirement_target_year,
        "annual_deposit_goal": annual_deposit_goal,
        "annual_deposit_current": net_deposits_ytd,
        "deposit_achievement_pct": deposit_achievement_pct,
        "annual_dividends_received": div_summary["annual_received"],
        "estimated_annual_dividends": div_summary["estimated_annual"],
        "dividend_monthly_breakdown": div_summary["monthly_breakdown"],
        "annual_dividend_goal": annual_dividend_goal,
        "dividend_goal_achievement_pct": dividend_goal_achievement_pct,
    }
    if pending_dividends:
        timer.log(pending_dividends=True)
        return result
    await set_cached_json(cache, dashboard_summary_key(user_id), result, TTL_DASHBOARD_SUMMARY)
    timer.log()
    return result


async def get_home_dashboard(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType = None) -> dict[str, Any]:
    """`/dashboard` 응답 = 공용 요약 + 홈 전용 부가 필드(주식 평가손익·목표 달성 예상월).

    부가 필드는 요약에 넣지 않는다 — 요약을 같이 쓰는 챌린지·인사이트·nestlio·잡은 이 값을 안 쓰는데 콜드 계산과
    DB 오류 전파만 떠안았다(plans/152 B3). 부가 필드는 따로 캐시하고, 계산이 실패하면 짧게만 캐시한다.
    """
    summary, dividend_pending = await _home_summary(user_id, db, cache)
    key = dashboard_home_extras_key(user_id)
    extras: dict[str, Any] | None = await get_cached_json(cache, key)
    if extras is None:
        goal_settings = await get_settings_row(db, user_id) if summary.get("goal_amount") else None
        extras, ok = await _home_extras(
            user_id,
            db,
            cache,
            goal_settings,
            float(summary["investable_assets_krw"]),
            float(summary["total_assets_krw"]),
        )
        ttl = TTL_DASHBOARD_HOME_EXTRAS if ok else TTL_DASHBOARD_HOME_EXTRAS_FAILED
        await set_cached_json(cache, key, extras, ttl)
    return {**summary, **extras, "dividend_pending": dividend_pending}


# 사용자별 배당 데우기 작업 — 같은 사용자의 홈 재요청이 작업을 또 띄우지 않게 하고, 참조를 쥐어 GC로 끊기지 않게 한다
_dividend_warmups: dict[uuid.UUID, asyncio.Task[None]] = {}


async def _home_summary(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType) -> tuple[dict[str, Any], bool]:
    """홈 요약 — (요약, 배당 계산 대기 여부).

    콜드 캐시에서 요약은 종목마다 배당 외부 체인(Naver→Yahoo→KIS→…)을 기다려 첫 홈이 수 초~수십 초 걸렸다.
    배당 요약이 아직 없으면 배당 칸만 비운 부분 요약을 바로 돌려주고, 전체 요약은 별도 세션에서 데운다 —
    프론트는 `dividend_pending`인 동안 다시 받는다(plans/213 A2, 151 B2). 공용 `get_dashboard_summary`는 그대로다.
    동기화·입출금은 배당 요약만 지우고 종목별 배당 캐시(외부 조회 결과)는 남긴다 — 그게 있으면 DB 집계만 남아
    기다린다. 안 그러면 동기화할 때마다 배당 칸이 "계산 중"으로 돌아간다(plans/215 A1).
    """
    if cache is None or await get_cached_json(cache, dashboard_summary_key(user_id)) is not None:
        return await get_dashboard_summary(user_id, db, cache), False
    for key in (dividend_summary_key(user_id), dividend_ticker_summary_key(user_id, today_kst().year)):
        if await get_cached_json(cache, key) is not None:
            return await get_dashboard_summary(user_id, db, cache), False
    _start_summary_warmup(user_id, cache)
    return await _compute_dashboard_summary(user_id, db, cache, pending_dividends=True), True


def _start_summary_warmup(user_id: uuid.UUID, cache: CacheStoreType) -> None:
    if user_id in _dividend_warmups:
        return
    task = asyncio.create_task(_warm_dashboard_summary(user_id, cache))
    _dividend_warmups[user_id] = task
    task.add_done_callback(lambda _t: _dividend_warmups.pop(user_id, None))


async def _warm_dashboard_summary(user_id: uuid.UUID, cache: CacheStoreType) -> None:
    """요청 세션은 응답과 함께 닫히므로 자기 세션을 연다.

    요약 single-flight를 타서 동시에 온 챌린지 요청과 계산을 나눈다."""
    try:
        async with AsyncSessionLocal() as db:
            await get_dashboard_summary(user_id, db, cache)
    except Exception as e:
        report_handled_failure("dashboard_summary_warmup_failed", e, user_id=str(user_id))


async def _home_extras(
    user_id: uuid.UUID,
    db: AsyncSession,
    cache: CacheStoreType,
    goal_settings: UserSettings | None,
    investable_assets_krw: float,
    total_assets_krw: float,
) -> tuple[dict[str, Any], bool]:
    """홈이 따로 받던 두 응답(lite overview의 주식 평가손익, 적립 분석의 달성 예상월) — 홈·부팅 요청을 둘 줄인다
    (plans/151 B1). 주식 평가손익은 자산 탭과 같은 overview 기준(스냅샷의 매입원가·평가손익)이라
    `stock_return_pct`(포지션 현재가 재평가)와 따로 둔다. "어제보다" 변동(plans/197)도 홈에서만 쓰므로 여기 둔다.
    실패해도 요약은 그대로 내보낸다 — (값, 성공 여부)."""
    extras: dict[str, Any] = {
        "stock_pnl": None,
        "goal_expected_month": None,
        "fx_gain": None,
        "daily_change_krw": None,
        "daily_change_pct": None,
        "daily_change_base_date": None,
    }
    timer = StepTimer("dashboard_home_extras_timing")
    try:
        extras.update(await _get_daily_change(user_id, db, total_assets_krw))
        timer.mark("daily_change")
        overview = await build_portfolio_overview(user_id, db, cache=cache, lite=True, exclude_out_of_total=True)
        timer.mark("overview")
        if overview["total_stock_krw"] > 0:
            extras["stock_pnl"] = {
                "total_stock_krw": overview["total_stock_krw"],
                "unrealized_pnl_krw": overview["unrealized_pnl_krw"],
                "return_pct": overview["stock_return_pct"],
            }
        if goal_settings is not None:
            extras["goal_expected_month"] = await compute_goal_expected_month(
                user_id, db, goal_settings, investable_assets_krw
            )
            timer.mark("goal_month")
        fx = await get_fx_gain(user_id, db, cache)
        timer.mark("fx_gain")
        if fx["total_gain_krw"] is not None:
            extras["fx_gain"] = {"total_gain_krw": fx["total_gain_krw"], "gain_pct": fx["gain_pct"]}
        elif fx["avg_rate"] is not None:
            # 실환율을 잠깐 못 받은 것 — 빈 값을 오래 캐시하지 않는다
            timer.log(ok=False)
            return extras, False
    except SQLAlchemyError:
        # 다른 집계 쿼리와 같게 올린다 — 여기서 rollback하면 같은 세션을 이어 쓰는 호출부(챌린지 루프 등)의
        # ORM 객체가 만료돼 그쪽이 깨진다
        raise
    except Exception as e:
        report_handled_failure("dashboard_home_extras_failed", e, user_id=str(user_id))
        timer.log(ok=False)
        return extras, False
    timer.log(ok=True)
    return extras, True
