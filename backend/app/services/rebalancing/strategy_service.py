"""리밸런싱 전략 서비스 — 팩터 노출도 + 효율적 프론티어를 종합해 전략 방향을 제시한다."""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.constants import is_non_tradable, is_real_estate
from app.core.database import release_read_connection
from app.exceptions import NotFoundError
from app.schemas.rebalancing import RebalancingAnalysis, RebalancingItem
from app.services.factor_service import get_factor_analysis, get_factor_analysis_for_portfolio
from app.services.market_data.yahoo_price import to_yf_symbol
from app.services.portfolio.portfolio_service import build_portfolio_overview
from app.services.portfolio_optimizer import RISK_FREE_RATE_PCT, get_risk_return_positions
from app.services.rebalancing.service import analyze_rebalancing
from app.utils.cache_keys import (
    TTL_EFFICIENCY_DEGRADED,
    TTL_REBALANCING_STRATEGY,
    CacheStoreType,
    account_ids_suffix,
    get_cached_json,
    rebalancing_strategy_key,
    set_cached_json,
)

logger = structlog.get_logger()

_FACTOR_LABELS: dict[str, str] = {
    "value": "가치",
    "growth": "성장",
    "size": "소형주",
    "momentum": "모멘텀",
}

_ACTION_NEW = "신규 편입"
_ACTION_SELL = "전량 매도"
_ACTION_INCREASE = "비중 확대"
_ACTION_DECREASE = "비중 축소"
_WEIGHT_THRESHOLD_FLOOR = 2.0  # 비중 차이 임계값의 최솟값(%p) — 목표비중이 작은 종목도 이 이하 변화는 노이즈로 간주
_WEIGHT_THRESHOLD_RATIO = 0.1  # 목표비중 대비 임계값 비율 — 목표비중이 큰 종목은 작은 %p 변화도 유의미하므로 비례 상향

_FACTOR_SCORE_LABELS: dict[str, str] = {
    "value_score": "가치",
    "growth_score": "성장",
    "size_score": "소형주",
    "momentum_score": "모멘텀",
}


def _sharpe(ret: float, risk: float) -> float | None:
    if risk <= 0:
        return None
    return (ret - RISK_FREE_RATE_PCT) / risk


def _factor_reason(factor_changes: dict) -> str:
    """팩터 변화에서 핵심 변화 요약 문장 생성(포트폴리오 전체 집계 기준)."""
    positives = [f"{_FACTOR_LABELS.get(k, k)} 팩터 강화" for k, v in factor_changes.items() if v["delta"] > 5]
    negatives = [f"{_FACTOR_LABELS.get(k, k)} 팩터 완화" for k, v in factor_changes.items() if v["delta"] < -5]
    parts = positives + negatives
    return ", ".join(parts) if parts else "팩터 구성 변화"


def _drift_threshold(target_weight: float) -> float:
    """목표비중에 비례하는 상대 임계값 — 목표비중이 큰 종목(예: 30%)은 2%p 변화도 포트폴리오
    전체에 미치는 영향이 크므로 절대 임계값(2.0)보다 낮게 반응해야 하지만, 반대로 목표비중이
    아주 작은 종목은 절대 임계값 밑으로는 노이즈로 무시한다 — 그래서 `max(바닥값, 비율)`로 둘 다
    보장한다."""
    return max(_WEIGHT_THRESHOLD_FLOOR, target_weight * _WEIGHT_THRESHOLD_RATIO)


def _per_ticker_factor_reason(
    ticker: str,
    current_holdings_by_ticker: dict[str, dict],
    target_holdings_by_ticker: dict[str, dict],
    fallback: str,
) -> str:
    """종목별 팩터 점수(`factor_service.get_factor_analysis*`의 holdings) 변화에서 가장 크게
    바뀐 1~2개 팩터를 근거 문장으로 만든다 — 포트폴리오 전체 집계(`_factor_reason`)를 모든
    종목에 동일하게 재사용하던 것을 종목 단위로 세분화한다. 종목별 데이터가 없으면(신규 편입
    등 현재/목표 어느 한쪽에 보유가 없는 경우) `fallback`(포트폴리오 전체 요약 또는 고정 문구)을
    그대로 쓴다."""
    cur = current_holdings_by_ticker.get(ticker)
    tgt = target_holdings_by_ticker.get(ticker)
    if cur is None or tgt is None:
        return fallback

    deltas = [(key, tgt[key] - cur[key]) for key in _FACTOR_SCORE_LABELS if abs(tgt[key] - cur[key]) > 5]
    if not deltas:
        return fallback

    deltas.sort(key=lambda kv: abs(kv[1]), reverse=True)
    parts = [f"{_FACTOR_SCORE_LABELS[key]} 팩터 {'강화' if delta > 0 else '완화'}" for key, delta in deltas[:2]]
    return ", ".join(parts)


def _build_trade_recommendations(
    items: list[RebalancingItem],
    factor_changes: dict,
    current_holdings: list[dict],
    target_holdings: list[dict],
) -> list[dict]:
    """리밸런싱 분석 항목의 현재·목표 비중 차이에서 거래 추천 생성.

    비중은 진단·알림과 같은 분석(`analyze_rebalancing`)의 값이다 — 여기서 주식 평가액만으로 따로 계산하면 현금을 포함한
    목표와 기준이 달라 목표대로 보유해도 "축소"가 뜬다(plans/215 B4).
    """
    factor_summary = _factor_reason(factor_changes)
    # holdings는 ticker 단위로 인덱싱된다(factor_service._build_holdings — market 구분 없음).
    current_holdings_by_ticker = {h["ticker"]: h for h in current_holdings}
    target_holdings_by_ticker = {h["ticker"]: h for h in target_holdings}

    recommendations: list[dict] = []
    for item in items:
        cur_w, tgt_w = item.current_weight_pct, item.target_weight_pct
        delta = tgt_w - cur_w
        tradable = not is_non_tradable(item.ticker, item.market)
        is_new = tradable and cur_w == 0.0 and tgt_w > 0.0  # 새로 살 종목은 목표가 작아도 알린다
        if abs(delta) < _drift_threshold(tgt_w) and not is_new:
            continue

        if not tradable:
            # 현금·부동산은 사고파는 종목이 아니다 — "신규 편입"·"전량 매도" 대신 비중 변화로만 보인다
            action = _ACTION_INCREASE if delta > 0 else _ACTION_DECREASE
            reason = "목표 비중과의 차이"
        elif is_new:
            action = _ACTION_NEW
            reason = f"목표 포트폴리오 신규 구성 · {factor_summary}"
        elif tgt_w == 0.0:
            action = _ACTION_SELL
            reason = "목표 포트폴리오 미포함"
        elif delta > 0:
            action = _ACTION_INCREASE
            reason = _per_ticker_factor_reason(
                item.ticker, current_holdings_by_ticker, target_holdings_by_ticker, factor_summary
            )
        else:
            action = _ACTION_DECREASE
            reason = _per_ticker_factor_reason(
                item.ticker, current_holdings_by_ticker, target_holdings_by_ticker, "리스크 감소 또는 비중 조정"
            )

        recommendations.append(
            {
                "action": action,
                "ticker": item.ticker,
                "market": item.market,
                "name": item.name,
                "current_weight": round(cur_w, 2),
                "target_weight": round(tgt_w, 2),
                "reason": reason,
            }
        )

    # 절대 변화량 기준 정렬 (큰 변화 먼저)
    recommendations.sort(key=lambda r: abs(r["target_weight"] - r["current_weight"]), reverse=True)
    return recommendations[:10]


def _symbol_weights(analysis: RebalancingAnalysis) -> tuple[dict[str, float], dict[str, float]]:
    """분석 결과 → (현재, 목표) {yf 심볼: 주식·현금 합계 대비 비중(0~1)}. 1에 모자라는 몫이 현금이다.

    현재는 지수 그룹의 실제 보유 멤버 평가액(레버리지 멤버는 자기 시세로 위험이 반영된다), 목표는 그룹 대표 종목이다.
    부동산은 시세가 없고 현금처럼 볼 수도 없어 양쪽 기준에서 뺀다.
    """
    real_estate = [i for i in analysis.items if is_real_estate(i.ticker, i.market)]
    current_base = analysis.base_value_krw - sum(i.current_value_krw for i in real_estate)
    target_base = 100.0 - sum(i.target_weight_pct for i in real_estate)

    current: dict[str, float] = {}
    target: dict[str, float] = {}
    for item in analysis.items:
        if is_non_tradable(item.ticker, item.market):
            continue
        for held in item.members or [item]:
            if held.current_value_krw > 0 and current_base > 0:
                sym = to_yf_symbol(held.ticker, held.market)
                current[sym] = current.get(sym, 0.0) + held.current_value_krw / current_base
        if item.target_weight_pct > 0 and target_base > 0:
            sym = to_yf_symbol(item.ticker, item.market)
            target[sym] = target.get(sym, 0.0) + item.target_weight_pct / target_base
    return current, target


def _overall_direction(risk_change: float, return_change: float, sharpe_improvement: bool) -> str:
    if risk_change < -2 and sharpe_improvement:
        return "리스크 감소형"
    if return_change > 2 and not sharpe_improvement:
        return "수익 추구형"
    if sharpe_improvement:
        return "효율성 개선형"
    return "균형 조정형"


def _build_summary(
    portfolio_name: str,
    factor_changes: dict,
    risk_change: float,
    return_change: float,
    sharpe_improvement: bool,
    overall_direction: str,
) -> str:
    parts: list[str] = [f"'{portfolio_name}'으로 전환 시"]
    if abs(risk_change) >= 0.5:
        direction = "감소" if risk_change < 0 else "증가"
        parts.append(f"변동성이 {abs(risk_change):.1f}%p {direction}하고")
    improving_factors = [_FACTOR_LABELS.get(k, k) for k, v in factor_changes.items() if v["delta"] > 5]
    if improving_factors:
        parts.append(f"{'·'.join(improving_factors)} 팩터 노출도가 강화됩니다")
    if sharpe_improvement:
        parts.append("위험 대비 수익률(Sharpe)이 개선됩니다")
    parts.append(f"전환 방향: {overall_direction}")
    return " · ".join(parts) + "."


async def get_rebalancing_strategy(
    user_id: uuid.UUID,
    portfolio_id: str,
    db: AsyncSession,
    cache: CacheStoreType = None,
) -> dict:
    """팩터·프론티어 분석을 종합한 리밸런싱 전략 반환."""
    from app.models.portfolio import Portfolio

    portfolio = await db.scalar(
        select(Portfolio)
        .options(
            selectinload(Portfolio.items),
            selectinload(Portfolio.linked_accounts),
        )
        # 소유자 조건 필수 — 없으면 남의 portfolio_id로 이름·종목·목표 비중이 그대로 노출된다
        .where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)
    )
    if not portfolio:
        raise NotFoundError(detail="포트폴리오를 찾을 수 없습니다")

    portfolio_acct_ids: list[uuid.UUID] | None = (
        [uuid.UUID(aid) for aid in portfolio.account_ids] if portfolio.account_ids else None
    )
    acct_suffix = account_ids_suffix(portfolio_acct_ids)
    cache_key = rebalancing_strategy_key(user_id, portfolio_id, acct_suffix)

    cached = await get_cached_json(cache, cache_key)
    if cached is not None:
        return cached

    # 1. 현재 비중 — 진단·알림과 같은 분석을 쓴다(지수 그룹 합산·예수금 포함)
    overview = await build_portfolio_overview(user_id, db, account_ids=portfolio_acct_ids, cache=cache)
    analysis = analyze_rebalancing(portfolio, overview, include_implicit_cash=True)

    # 2. 팩터 조회 — 같은 AsyncSession으로 DB를 읽으므로 순차 실행한다.
    # (캐시 미스 시 asyncio.gather로 같은 세션을 동시에 쓰면 SQLAlchemy가 거부한다)
    current_factors_data = await get_factor_analysis(user_id, db, cache, account_ids=portfolio_acct_ids)
    target_factors_data = await get_factor_analysis_for_portfolio(portfolio_id, db, cache, user_id=user_id)
    current_weights, target_weights = _symbol_weights(analysis)
    await release_read_connection(db)
    cur_pos, tgt_pos = (
        await get_risk_return_positions(current_weights, target_weights, cache) if current_weights else (None, None)
    )

    current_pf = current_factors_data.get("portfolio_factors", {})
    target_pf = target_factors_data.get("portfolio_factors", {})

    factor_changes: dict[str, dict] = {}
    for key in ("value", "growth", "size", "momentum"):
        cur_val = float(current_pf.get(key, 0))
        tgt_val = float(target_pf.get(key, 0))
        factor_changes[key] = {
            "current": round(cur_val, 1),
            "target": round(tgt_val, 1),
            "delta": round(tgt_val - cur_val, 1),
        }

    if cur_pos and tgt_pos:
        risk_change = round(tgt_pos["risk"] - cur_pos["risk"], 2)
        return_change = round(tgt_pos["return"] - cur_pos["return"], 2)
        cur_sharpe = _sharpe(cur_pos["return"], cur_pos["risk"])
        tgt_sharpe = _sharpe(tgt_pos["return"], tgt_pos["risk"])
        sharpe_improvement = tgt_sharpe is not None and cur_sharpe is not None and tgt_sharpe > cur_sharpe
        frontier_changes = {
            "current_risk": cur_pos["risk"],
            "current_return": cur_pos["return"],
            "target_risk": tgt_pos["risk"],
            "target_return": tgt_pos["return"],
            "risk_change": risk_change,
            "return_change": return_change,
            "sharpe_improvement": sharpe_improvement,
            "current_sharpe": round(cur_sharpe, 3) if cur_sharpe is not None else None,
            "target_sharpe": round(tgt_sharpe, 3) if tgt_sharpe is not None else None,
        }
    else:
        risk_change = 0.0
        return_change = 0.0
        sharpe_improvement = False
        frontier_changes = {
            "current_risk": cur_pos["risk"] if cur_pos else None,
            "current_return": cur_pos["return"] if cur_pos else None,
            "target_risk": tgt_pos["risk"] if tgt_pos else None,
            "target_return": tgt_pos["return"] if tgt_pos else None,
            "risk_change": None,
            "return_change": None,
            "sharpe_improvement": None,
            "current_sharpe": None,
            "target_sharpe": None,
        }

    # 3. 거래 추천 — 종목별 근거는 두 호출이 이미 반환한 holdings(종목별 팩터 점수)를 재사용한다.
    trade_recommendations = _build_trade_recommendations(
        analysis.items,
        factor_changes,
        current_factors_data.get("holdings", []),
        target_factors_data.get("holdings", []),
    )

    # 4. 종합 방향 및 요약
    direction = _overall_direction(risk_change, return_change, sharpe_improvement)
    summary = _build_summary(portfolio.name, factor_changes, risk_change, return_change, sharpe_improvement, direction)

    result_data: dict = {
        "portfolio_id": str(portfolio_id),
        "portfolio_name": portfolio.name,
        "factor_changes": factor_changes,
        "frontier_changes": frontier_changes,
        "trade_recommendations": trade_recommendations,
        "overall_direction": direction,
        "summary": summary,
    }

    # 시세를 못 받은 결과는 일시 장애일 수 있다 — 1시간 굳히지 않는다
    degraded = current_weights and (cur_pos is None or tgt_pos is None)
    await set_cached_json(
        cache, cache_key, result_data, TTL_EFFICIENCY_DEGRADED if degraded else TTL_REBALANCING_STRATEGY
    )
    return result_data
