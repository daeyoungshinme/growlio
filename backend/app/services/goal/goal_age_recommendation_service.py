"""연령대별 목표 역산 추천 — `goal_recommendation_service.py` 서브모듈 (기술부채 정리, 2026-08-13).

`UserSettings.age_group`(사용자가 직접 선택한 20대/30대/40대/50대/60대 이상 연령대)에 따라,
목표금액 역산 없이 연령대에 맞는 리스크 성향 + 주식비중 상/하한만으로 추천 비중을 계산한다 —
목표 역산을 하지 않는다는 점에서 `get_horizon_recommendations`(투자기간별)와 성격이 같다
(`_NON_BINDING_RETURN_FLOOR`로 required_return_pct 제약을 사실상 무효화한다).

원래 `goal_recommendation_service.py`(1622줄)에 있던 것을 2026-08-13 기술부채 정리에서 분리했다
— `goal_portfolio_optimizer.py`/`goal_candidate_service.py`와 동일한 서브모듈 패턴. 배당수익률
조회·시장신호·MVO 결과 조합·배당목표 후보제안 등 세 진입점 공유 헬퍼는
`_goal_recommendation_common.py`(`_grc`)에 있고 이 모듈이 `_grc.fn()` 모듈 참조로 호출한다.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import MAX_GOAL_CANDIDATE_TICKERS
from app.enums import AgeGroup
from app.models.user import UserSettings
from app.schemas.rebalancing import GoalRecommendation
from app.services._settings_queries import get_settings_row
from app.services.goal import _goal_dividend_suggestions as _gds
from app.services.goal import _goal_recommendation_common as _grc
from app.services.goal.goal_candidate_service import (
    _get_or_seed_candidates,
    detect_duplicate_tracking_index_note,
    existing_items_from_positions,
)
from app.services.goal.goal_portfolio_optimizer import _MIN_CANDIDATES
from app.services.goal.goal_recommendation_service import refresh_recommendation_in_background
from app.services.market_data.krw_series import fetch_weekly_krw_returns
from app.services.market_data.price_service import get_historical_returns
from app.services.portfolio.portfolio_service import build_portfolio_overview
from app.services.portfolio.position_aggregator import query_latest_position_map
from app.utils.cache_keys import (
    CacheStoreType,
    get_goal_recommendation_generation,
    goal_recommendation_age_key,
    goal_recommendation_age_stale_key,
)
from app.utils.kst import today_kst

_AGE_GROUP_PROFILE: dict[str, tuple[str, str, float | None, float | None, float]] = {
    # age_group → (구간 라벨, risk_tolerance, equity_floor, equity_ceiling, 기본 배당수익률 하한%)
    AgeGroup.TWENTIES.value: ("20대", "AGGRESSIVE", 0.8, None, 0.0),
    AgeGroup.THIRTIES.value: ("30대", "AGGRESSIVE", 0.7, None, 0.0),
    AgeGroup.FORTIES.value: ("40대", "BALANCED", 0.55, None, 1.5),
    AgeGroup.FIFTIES.value: ("50대", "BALANCED", None, 0.6, 2.5),
    AgeGroup.SIXTIES_PLUS.value: ("60대 이상", "CONSERVATIVE", None, 0.35, 3.5),
}
"""연령대(`UserSettings.age_group`, 사용자가 직접 선택) → (risk_tolerance, 주식비중 상/하한,
기본 배당수익률 하한%) 매핑 — "나이가 많을수록 안전자산 비중을 늘리고 배당(현금흐름) 안정성에
초점을 둔다"는 생애주기 투자 통념을 이 엔진의 축(risk_tolerance/equity_floor·ceiling/배당수익률
하한)에 얹은 것. 구간마다 `equity_floor`/`equity_ceiling` 중 하나만 설정한다 —
`_optimize_goal_portfolio`는 호출측이 둘을 동시에 넘기지 않는다고 전제한다
(goal_portfolio_optimizer.py의 해당 docstring 참고, bounds 계산이 `elif`로 분기돼 있어 동시 사용
시 제약 간 불일치가 생길 수 있음).

기본 배당수익률 하한은 `UserSettings.annual_dividend_goal`(명시적 배당목표)이 설정돼 있지
않을 때만 적용되는 폴백 값이다(`_compute_age_based_recommendation` 참고) — 명시적 목표가
있으면 그 값이 항상 우선한다. 20~30대는 0(배당 제약 없음, 성장 중심 기존 동작 유지), 40대부터
점진적으로 상향한다. 다른 age_group 값과 마찬가지로 튜닝 가능한 휴리스틱 기본값이며 특정
종목 투자를 권유하는 것은 아니다.

BALANCED/AGGRESSIVE(20~40대)는 프론티어 보간을 위한 등식 제약(목표 수익률 고정)이 추가로 걸리는데,
등록된 주식(EQUITY) 후보 수가 너무 적으면(예: 1~2개) equity_floor 하한과 이 등식 제약이 동시에
정확히 한 점만 허용해 옵티마이저가 해를 못 찾을 수 있다(SLSQP 실패 → "제약 조건을 만족하는
포트폴리오를 찾지 못했습니다" note로 fail-soft 반환). 큐레이션 유니버스는 항상 다수의 EQUITY
후보를 포함하므로 실사용에서는 드문 경우지만, 후보 ETF를 극소수만 등록한 사용자는 겪을 수 있다 —
이미 IRP+LONG_TERM(AGGRESSIVE) 조합에서도 존재하는 동일한 구조적 한계이며 이 엔진의 알려진
트레이드오프다."""


def age_group_from_birth_year(birth_year: int) -> AgeGroup:
    """출생연도로부터 `_AGE_GROUP_PROFILE` 조회에 쓰이는 10년 단위 연령대를 파생한다.

    온보딩에서 사용자가 실제 나이(출생연도)를 입력하면 이 함수로 기존 `age_group` 버킷에
    매핑해 저장한다 — `get_age_based_recommendation` 등 기존 연령대 기반 로직을 그대로 재사용하기
    위함(신규 계산 경로를 만들지 않음). 20세 미만은 TWENTIES로, 60세 이상은 SIXTIES_PLUS로 clamp한다.
    """
    age = today_kst().year - birth_year
    if age < 30:
        return AgeGroup.TWENTIES
    if age < 40:
        return AgeGroup.THIRTIES
    if age < 50:
        return AgeGroup.FORTIES
    if age < 60:
        return AgeGroup.FIFTIES
    return AgeGroup.SIXTIES_PLUS


async def get_age_based_recommendation(
    cache: CacheStoreType,
    db: AsyncSession,
    user_id: uuid.UUID,
    settings_row: UserSettings,
    *,
    gen: str | None = None,
) -> GoalRecommendation:
    """`_compute_age_based_recommendation()` 결과를 유저당 TTL_GOAL_RECOMMENDATION(1시간) 캐싱한다.

    무효화 조건은 `get_goal_recommendation`/`get_horizon_recommendations`와 동일 —
    `invalidate_goal_recommendation_caches()`가 `age_group` 변경(설정 저장) 시에도 함께 호출된다.
    콜드 캐시에서 동일 유저의 동시 요청은 `single_flight_fetch`로 한 건만 실제 계산한다.
    """
    if gen is None:
        gen = await get_goal_recommendation_generation(cache, user_id)
    return await _grc.cached_recommendation(
        cache,
        goal_recommendation_age_key(user_id, gen),
        goal_recommendation_age_stale_key(user_id, gen),
        GoalRecommendation,
        lambda: _compute_age_based_recommendation(cache, db, user_id, settings_row),
        lambda result: bool(result.recommended_items),
        lambda result: result.data_incomplete,
    )


async def get_cached_age_based_recommendation(
    cache: CacheStoreType, user_id: uuid.UUID, gen: str
) -> GoalRecommendation | None:
    """1시간 키만 조회한다 — 엔드포인트가 설정 조회·stale 판단 전에 먼저 확인한다."""
    return await _grc.read_cached_model(cache, goal_recommendation_age_key(user_id, gen), GoalRecommendation)


async def get_stale_age_based_recommendation(
    cache: CacheStoreType, user_id: uuid.UUID, gen: str
) -> GoalRecommendation | None:
    """1시간 키가 만료된 뒤에도 남는 마지막 정상 결과(1일) — 전체 추천 SWR과 같은 규칙(plans/66·90 C6)."""
    return await _grc.read_cached_model(cache, goal_recommendation_age_stale_key(user_id, gen), GoalRecommendation)


async def refresh_age_based_recommendation_in_background(user_id: uuid.UUID, cache: CacheStoreType) -> None:
    """stale 응답 뒤 연령대별 추천을 다시 계산한다(`refresh_recommendation_in_background`)."""

    async def _recompute(db: AsyncSession, gen: str) -> None:
        settings_row = await get_settings_row(db, user_id)
        if settings_row is not None:
            await get_age_based_recommendation(cache, db, user_id, settings_row, gen=gen)

    await refresh_recommendation_in_background(
        cache,
        user_id,
        goal_recommendation_age_key,
        _recompute,
        "goal_recommendation_age_background_refresh_failed",
    )


async def _compute_age_based_recommendation(
    cache: CacheStoreType,
    db: AsyncSession,
    user_id: uuid.UUID,
    settings_row: UserSettings,
) -> GoalRecommendation:
    """사용자가 직접 선택한 연령대(`UserSettings.age_group`) 기반 추천 — 목표금액 역산 없이
    연령대(`_AGE_GROUP_PROFILE`)에서 유도한 risk_tolerance + 주식비중 상/하한으로 비중을
    계산한다. 후보 필터링·현금성 자산 fallback 로직은 `_build_horizon_result`의 SHORT_TERM
    분기와 동일한 이유로 동일하게 동작한다(실보유 안전자산 후보가 하나도 없는데 `equity_floor`
    구간이면 합성 현금성 자산으로 채움).

    배당수익률 제약(`required_dividend_yield_pct`)도 함께 반영한다 — `UserSettings.annual_dividend_goal`이
    설정돼 있으면 그 값을(전체 자산 기준 경로와 동일한 방식으로) 우선 사용하고, 없으면
    `_AGE_GROUP_PROFILE`의 연령대 기본 배당수익률 하한을 폴백으로 적용한다(20~30대는 0이라
    사실상 미적용). 옵티마이저가 fail-soft로 처리하므로 큐레이션 후보로 달성 불가능하면
    조용히 무시되고 note로만 안내된다.
    """
    if not settings_row.age_group or settings_row.age_group not in _AGE_GROUP_PROFILE:
        return _grc._not_configured("연령대를 설정하면 연령대별 추천을 받을 수 있습니다")

    age_bracket, risk_tolerance, equity_floor, equity_ceiling, default_dividend_floor_pct = _AGE_GROUP_PROFILE[
        settings_row.age_group
    ]
    required_dividend_yield_pct, age_default_dividend_note = await _resolve_age_dividend_target(
        cache, db, user_id, settings_row, age_bracket, default_dividend_floor_pct
    )
    max_weight = _grc._max_weight_from_settings(settings_row)
    cagr_lookback_years = _grc.cagr_lookback_years_from_settings(settings_row)

    all_pos_map = await query_latest_position_map(user_id, db, include_name=True)
    existing_items = existing_items_from_positions(all_pos_map)
    candidate_dicts = await _get_or_seed_candidates(db, settings_row, existing_items)
    dividend_capacity_remaining = MAX_GOAL_CANDIDATE_TICKERS - len(candidate_dicts)
    duplicate_index_note = detect_duplicate_tracking_index_note(candidate_dicts, existing_items)

    async def _with_bracket(res: GoalRecommendation, expected_dividend_yield_pct: float | None) -> GoalRecommendation:
        """배당 제안 판정은 최적화 결과(`expected_dividend_yield_pct`)가 필요하므로 각 반환 지점에서
        호출한다 — 조기 반환 지점은 `None`(미최적화)을 넘긴다."""
        res.age_bracket = age_bracket
        suggestion = await _gds._suggest_for_dividend_goal(
            cache,
            candidate_dicts,
            required_dividend_yield_pct,
            expected_dividend_yield_pct,
            max_weight,
            capacity_remaining=dividend_capacity_remaining,
        )
        return _gds._apply_dividend_suggestions(res, suggestion)

    if not candidate_dicts:
        return await _with_bracket(
            _grc._no_recommendation(
                "등록된 후보 종목이 없습니다 — 후보 ETF를 추가해주세요",
                required_dividend_yield_pct=required_dividend_yield_pct,
            ),
            None,
        )

    market_signal_level = await _grc._fetch_market_signal_level(cache)

    tickers_only = [(c["ticker"], c["market"]) for c in candidate_dicts]
    cagr_map, dividend_map = await asyncio.gather(
        get_historical_returns(tickers_only, cache=cache, years=cagr_lookback_years),
        _grc._fetch_dividend_yields(cache, tickers_only),
    )
    filtered = _grc._candidates_with_cagr(candidate_dicts, cagr_map, dividend_map, equity_vs_other=True)
    short_history = _grc._short_history_names(candidate_dicts, cagr_map)
    # 주식 상한 구간(50대·60대+)도 안전자산이 없으면 상한을 지킬 수 없다 — 하한 구간과 똑같이 현금성을 넣는다
    has_equity_bound = equity_floor is not None or equity_ceiling is not None
    include_cash_equivalent = has_equity_bound and not _grc._has_real_safe_asset(filtered)
    if include_cash_equivalent:
        filtered.append(_grc._cash_equivalent_candidate())

    # 시세 장애로 실제 후보가 하나 이하만 남으면 합성 현금과 짝지어 정상 추천처럼 내지 않는다(기간별 추천과 같은 규칙)
    real_count = sum(1 for c in filtered if c.symbol != _grc._CASH_EQUIVALENT_TICKER)
    if len(filtered) < _MIN_CANDIDATES or (real_count <= 1 and real_count < len(candidate_dicts)):
        no_data_result = _grc._no_recommendation(
            _grc._no_data_note(len(candidate_dicts), filtered, short_history),
            required_dividend_yield_pct=required_dividend_yield_pct,
        )
        no_data_result.note = _grc._join_notes(duplicate_index_note, no_data_result.note)
        return await _with_bracket(no_data_result, None)

    returns_map = await _grc._fetch_candidate_returns(
        fetch_weekly_krw_returns, filtered, include_cash_equivalent, cache
    )
    if has_equity_bound and not include_cash_equivalent:
        _grc._ensure_safe_asset(filtered, returns_map)
    missing_count = _grc._missing_candidate_count(len(candidate_dicts) - len(short_history), filtered, returns_map)
    items, expected_return_pct, expected_volatility_pct, opt_note = await _grc._run_goal_optimizer(
        filtered,
        returns_map,
        _grc._NON_BINDING_RETURN_FLOOR,
        max_weight=max_weight,
        risk_tolerance=risk_tolerance,
        # `_AGE_GROUP_PROFILE`은 구간마다 equity_floor/equity_ceiling 중 하나만 설정한다(docstring 참고).
        class_bounds=_grc._equity_class_bounds(equity_floor, equity_ceiling),
        market_signal_level=market_signal_level,
        required_dividend_yield_pct=required_dividend_yield_pct,
    )
    expected_dividend_yield_pct = _gds._weighted_dividend_yield(items, dividend_map)

    return await _with_bracket(
        GoalRecommendation(
            generated_at=datetime.now(UTC).isoformat(),
            data_incomplete=missing_count > 0,
            is_configured=True,
            required_dividend_yield_pct=required_dividend_yield_pct,
            recommended_items=_gds._attach_dividend_yield(items, dividend_map),
            expected_return_pct=expected_return_pct,
            expected_dividend_yield_pct=expected_dividend_yield_pct,
            expected_volatility_pct=expected_volatility_pct,
            # age_default_dividend_note(명시적 목표가 아닌 연령대 기본값을 적용한 경우에만 존재)는
            # opt_note(옵티마이저의 배당 목표 달성 불가 fail-soft 안내)보다 앞에 붙인다.
            note=_grc._join_notes(
                duplicate_index_note,
                _grc._short_history_note(short_history),
                _grc._missing_candidates_note(missing_count),
                age_default_dividend_note,
                opt_note,
            ),
            cagr_lookback_years=cagr_lookback_years,
            risk_tolerance=risk_tolerance,
            max_weight_pct=round(max_weight * 100, 2),
            market_signal_level=market_signal_level,
            includes_cash_equivalent=_grc._includes_cash_equivalent(items),
        ),
        expected_dividend_yield_pct,
    )


async def _resolve_age_dividend_target(
    cache: CacheStoreType,
    db: AsyncSession,
    user_id: uuid.UUID,
    settings_row: UserSettings,
    age_bracket: str,
    default_dividend_floor_pct: float,
) -> tuple[float | None, str | None]:
    """(필요 배당수익률 %, 연령대 기본값을 적용했다는 안내 문구 또는 None).

    명시적 배당목표(annual_dividend_goal)가 있으면 그 값을 우선 반영하고, 없을 때만 연령대
    기본 배당수익률 하한(_AGE_GROUP_PROFILE)을 폴백으로 적용한다 — 투자기간별 경로
    (_compute_horizon_recommendations)와 동일한 annual_dividend_goal → 필요배당수익률 변환 패턴.
    """
    required_dividend_yield_pct: float | None = None
    annual_dividend_goal = getattr(settings_row, "annual_dividend_goal", None)
    if annual_dividend_goal:
        overall_overview = await build_portfolio_overview(user_id, db, account_ids=None, cache=cache)
        required_dividend_yield_pct = _grc._required_dividend_yield_pct(
            annual_dividend_goal, _grc.investable_assets_krw(overall_overview)
        )
    if required_dividend_yield_pct is None and default_dividend_floor_pct > 0:
        return default_dividend_floor_pct, (
            f"{age_bracket} 연령대 기본 배당목표(연 {default_dividend_floor_pct:.1f}%↑)를 반영했습니다"
        )
    return required_dividend_yield_pct, None
