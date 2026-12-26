"""홈 "지금 할 일" — 흩어진 행동 신호를 우선순위 리스트 1장으로 모은다 (docs/plans/50 M5).

소스(이 결과는 캐시하지 않는다 — 사용자가 행동한 직후 바로 사라져야 한다. 리밸런싱·챌린지는 자체 캐시를 쓰지만
세금 요약은 캐시가 없어 홈 로드마다 다시 계산한다):
- TACTICAL: 전술 배분 확정 국면의 제안 비중을 아직(또는 절반만) 적용하지 않은 포트폴리오
  (`tactical_allocation_service.pending_action` — 전술 탭 "적용하세요" 안내와 같은 판정, 적립 연동 모드는 제외).
  이 포트폴리오는 REBALANCE에서 뺀다 — 예전 목표 비중으로 리밸런싱하게 만들지 않도록(docs/plans/75).
- REBALANCE: 비중 이탈이 임계값을 넘은 포트폴리오 (`get_drift_summaries` — `/rebalancing/drift-summary`와 같은 판정).
  2개 이상이면 1행으로 묶는다 — 포트폴리오별 행이 상한 5건을 차지해 다른 할 일을 밀어내지 않게(docs/plans/73).
- DCA_SHORTFALL: 정기 적립식 자동매수 다음 실행일 기준 예수금 부족 (`find_dca_cash_shortfalls` — 18:30 잡과 같은 판정)
- DIP_BUY: 낙폭 추매 안내(plans/147·148) — 여윳돈 추매 금액이 있으면 1행(매달 정한 날 방식은 알림일 3일 안일 때만)
- FX_PLAN: 최근 발동한 달러 환전 계획 구간 알림(plans/121) — 환전할 금액. 발동 후 `FX_PLAN_ACTION_DAYS`일 동안 보인다
- TAX_WARNING: 건보 피부양자·금융소득 종합과세·국내 대주주 경고 (세금 추정 요약)
- TAX_ACTION: 절세 액션 플랜 1순위 (손실수확도 이 플랜의 한 카테고리라 별도 항목을 만들지 않는다)
- CHALLENGE: 이번 달 아직 입금하지 않은 적립 챌린지 (`get_challenge_summary` — 20일 이후만, BottomNav 배지와 같은 판정)
- AUTOMATION_PAUSED: 최근 7일 서버가 멈춘 사이에 AUTO 실행 기회가 통째로 지나간 날이 있음(plans/158 A·159 C5 —
  AUTO 계획 생성은 지정 시각 ±4분에만 돌아 멈춘 동안의 실행은 늦게라도 돌지 않고 그냥 빠진다. 중단 자체는 무료
  플랜에서 거의 항상 있어 그것만으로는 띄우지 않는다 — `missed_auto_run_days`)
- ANNUAL_REPORT: 12~2월에만 연간 투자 결산 보기(plans/268 C — 12월은 올해, 1·2월은 지난해). 가장 낮은 우선순위

추천 비중 변화는 MVO 계산 비용이 커서 제외한다(주간 이메일 알림이 담당).
한 소스가 실패해도 나머지 항목은 반환한다. 같은 AsyncSession을 쓰므로 소스는 순차 호출한다.
"""

from __future__ import annotations

import calendar
import uuid
from collections.abc import Awaitable, Callable, Collection
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, Literal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.constants import FX_PLAN_ACTION_DAYS, FX_PLAN_ALERT_SOURCE
from app.core.job_runner import report_handled_failure
from app.core.timing import StepTimer
from app.models.alert import ExchangeRateAlert, RebalancingAlert
from app.models.fx_extra_need import FxExtraNeed
from app.models.portfolio import Portfolio
from app.models.tactical import TacticalStrategy
from app.schemas.action_items import ActionItem
from app.schemas.rebalancing import PortfolioDriftSummary
from app.services.challenge_service import get_challenge_summary
from app.services.dca_cash_shortfall_service import NOTICE_WINDOW_DAYS, find_dca_cash_shortfalls, shortfall_detail
from app.services.rebalancing.drift_summary_service import get_drift_summaries
from app.services.scheduler_health_service import (
    get_scheduler_health,
    missed_auto_run_days,
    portfolio_market_groups,
)
from app.services.tactical import tactical_allocation_service as tactical
from app.services.tax.tax_action_service import TaxActionPlan, get_tax_action_plan_with_summary
from app.utils.cache_keys import (
    TTL_TAX_ACTION_ITEMS,
    CacheStoreType,
    get_cached_json,
    set_cached_json,
    tax_action_items_key,
)
from app.utils.kst import kst_day_start, today_kst

logger = structlog.get_logger()

MAX_ACTION_ITEMS = 5
_PRIORITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
_LINK_TAX_ESTIMATE = "/invest-plan?tab=절세&taxTab=세금 추정"
_LINK_CHALLENGE = "/invest-plan?tab=챌린지"
# 예수금 부족 푸시(DCA_CASH_SHORTFALL)와 같은 목적지 — 적립 계획의 자동매수 배너가 부족액과 설정 링크를 함께 보여 준다
_LINK_DCA_PLAN = "/invest-plan?tab=적립 계획"
# 계획 › 환전 탭 — 프론트 INVEST_PLAN_TABS와 같은 이름(plans/149)
_LINK_FX_PLAN = "/invest-plan?tab=환전"
# 낙폭 추매 카드를 펼치고 스크롤한다 — 프론트 `DIP_BUY_ANCHOR`(InvestPlanPage)·`email_service.dip_buy_link`와 같은 해시
_LINK_DIP_BUY = "/invest-plan?tab=적립 계획#dip-buy"
DIP_BUY_ACTION_DAYS = 3
"""적립일까지 남은 일수가 이 값 이하(당일 포함)일 때만 추매 행을 띄운다 — 사전 알림 창(1~3일)과 같다."""
"""환전 계획 구간 알림이 발동한 뒤 "지금 할 일"에 남는 일수(오늘 포함) — 환전했는지는 알 수 없어 기간으로 끈다."""


# 프론트 `REBALANCE_GROUP_ID`(api/dashboard.ts)와 같은 값 — 이 id면 홈 카드가 drift-summary로 펼침 목록을 그린다
REBALANCE_GROUP_ID = "rebalance:all"
_LINK_REBALANCING = "/rebalancing"
_LINK_REBALANCING_HISTORY = "/rebalancing?rtab=이력"  # 프론트 rebalancingUrl({ tab: "이력" })과 같은 값


def _portfolio_link(portfolio_id: uuid.UUID | str) -> str:
    return f"/rebalancing?rtab=포트폴리오&portfolioId={portfolio_id}"


# 프론트 `utils/rebalancingTiming.TIMING_LABEL`과 같은 문구 — 진단 행의 시점 칩과 홈이 같은 말을 쓴다(plans/145 C2)
TIMING_LABEL = {"NOW": "지금 실행", "SPLIT": "분할 실행", "HOLD": "보류", "WATCH": "지켜보기", "OK": "안정"}


def _rebalance_priority(summaries: list[PortfolioDriftSummary]) -> Literal["HIGH", "MEDIUM"]:
    """전부 보류(시장 게이트·RED)면 지금 할 일이 아니므로 한 단계 낮춘다 — 자동 실행도 같은 판정으로 멈춘다."""
    return "MEDIUM" if all(s.timing == "HOLD" for s in summaries) else "HIGH"


def _drift_rule_text(s: PortfolioDriftSummary) -> str:
    """이탈 판정 기준 문구 — 상대 기준(plans/136)으로 걸린 종목도 있으니 함께 적는다."""
    rule = f"기준 {s.threshold_pct:g}%p"
    if s.relative_threshold_pct is not None:
        rule += f"(또는 목표 대비 {s.relative_threshold_pct:g}%)"
    return rule


def _tactical_link(portfolio_id: uuid.UUID | str) -> str:
    # 국면 변경 이메일·푸시(`_rebalancing_link("목표 조정", gmode="전술")`)와 같은 목적지
    return f"/rebalancing?rtab=목표 조정&gmode=전술&portfolioId={portfolio_id}"


async def _dca_tactical_linked_portfolio_ids(user_id: uuid.UUID, db: AsyncSession) -> set[uuid.UUID]:
    """자동매수가 전술 연동(TACTICAL 게이트)인 포트폴리오 — 비중을 바꾸지 않고 방어 국면에 매수만 보류하는 모드라
    적용할 제안 비중이 없다(프론트 `useDcaTacticalLink`와 같은 조건)."""
    rows = await db.execute(
        select(RebalancingAlert.portfolio_id).where(
            RebalancingAlert.user_id == user_id,
            RebalancingAlert.is_active.is_(True),
            RebalancingAlert.mode == "AUTO",
            RebalancingAlert.strategy == "BUY_ONLY",
            RebalancingAlert.market_condition_mode == "TACTICAL",
        )
    )
    return set(rows.scalars().all())


async def _tactical_strategies(user_id: uuid.UUID, db: AsyncSession) -> list[tuple[TacticalStrategy, Portfolio]]:
    result = await db.execute(
        select(TacticalStrategy, Portfolio)
        .join(Portfolio, Portfolio.id == TacticalStrategy.portfolio_id)
        .options(selectinload(Portfolio.items))
        .where(TacticalStrategy.user_id == user_id)
        .order_by(Portfolio.sort_order)
    )
    return [(strategy, portfolio) for strategy, portfolio in result.all()]


async def _tactical_items(
    user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType, *, found_portfolio_ids: set[uuid.UUID]
) -> list[ActionItem]:
    rows = await _tactical_strategies(user_id, db)
    if not rows:
        return []
    linked = await _dca_tactical_linked_portfolio_ids(user_id, db)
    items: list[ActionItem] = []
    portfolio_ids: list[uuid.UUID] = []
    for strategy, portfolio in rows:
        if portfolio.id in linked:
            continue
        action = tactical.pending_action(strategy, portfolio)
        regime = strategy.last_regime
        if action is None or regime is None:
            continue
        weights = tactical.format_weights(tactical.proposed_weights_for(strategy, regime, {}))
        if action == "PARTIAL":
            item = ActionItem(
                id=f"tactical:{portfolio.id}",
                kind="TACTICAL",
                priority="MEDIUM",
                title=f"{portfolio.name} 전술 비중 절반 적용함",
                detail=f"나머지를 적용하세요 · 제안 {weights}",
                cta_label="나머지 적용",
                link=_tactical_link(portfolio.id),
            )
        else:
            item = ActionItem(
                id=f"tactical:{portfolio.id}",
                kind="TACTICAL",
                priority="HIGH",
                title=f"{portfolio.name} 전술: {tactical.REGIME_LABELS[regime]} 국면 비중 적용 전",
                detail=f"제안 {weights}",
                cta_label="적용하기",
                link=_tactical_link(portfolio.id),
            )
        items.append(item)
        portfolio_ids.append(portfolio.id)
    # 끝까지 성공했을 때만 기록 — 중간에 실패해 전술 행이 버려지면 리밸런싱 행은 그대로 보여야 한다
    found_portfolio_ids.update(portfolio_ids)
    return items


async def _rebalance_items(
    user_id: uuid.UUID,
    db: AsyncSession,
    cache: CacheStoreType,
    *,
    skip_portfolio_ids: Collection[uuid.UUID] = (),
) -> list[ActionItem]:
    drifted = [
        s
        for s in await get_drift_summaries(user_id, db, cache)
        if s.needs_rebalancing and s.portfolio_id not in skip_portfolio_ids
    ]
    if not drifted:
        return []
    if len(drifted) == 1:
        s = drifted[0]
        timing = f"{TIMING_LABEL[s.timing]} · " if s.timing else ""
        return [
            ActionItem(
                id=f"rebalance:{s.portfolio_id}",
                kind="REBALANCE",
                priority=_rebalance_priority(drifted),
                title=f"{s.portfolio_name} 리밸런싱 필요",
                detail=(
                    f"{timing}최대 {s.max_drift_pct:.1f}%p 이탈 · "
                    f"{s.drifted_items_count}종목이 {_drift_rule_text(s)} 초과"
                ),
                cta_label="점검하기",
                link=_portfolio_link(s.portfolio_id),
            )
        ]
    worst = max(drifted, key=lambda s: s.max_drift_pct)
    now_count = sum(1 for s in drifted if s.timing == "NOW")
    now_text = f"{TIMING_LABEL['NOW']} {now_count}개 · " if now_count else ""
    return [
        ActionItem(
            id=REBALANCE_GROUP_ID,
            kind="REBALANCE",
            priority=_rebalance_priority(drifted),
            title=f"리밸런싱 필요 · 포트폴리오 {len(drifted)}개",
            detail=f"{now_text}{worst.portfolio_name} 최대 {worst.max_drift_pct:.1f}%p 이탈 외 {len(drifted) - 1}개",
            cta_label="자세히 보기",
            # 펼침 목록을 못 그릴 때의 대체 경로 — 진단 탭(기본 탭)이 포트폴리오별 이탈 현황을 보여 준다
            link=_LINK_REBALANCING,
            count=len(drifted),
        )
    ]


async def _dca_items(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType) -> list[ActionItem]:
    items: list[ActionItem] = []
    for sf in await find_dca_cash_shortfalls(db, cache, user_id=user_id):
        detail = shortfall_detail(sf)
        items.append(
            ActionItem(
                id=f"dca:{sf.alert.id}",
                kind="DCA_SHORTFALL",
                # 잡 알림 창(1~3일 전)에 들어오면 급함 — 그 전에는 미리 알려두기만 한다
                priority="HIGH" if sf.days_until <= NOTICE_WINDOW_DAYS[1] else "MEDIUM",
                title=(
                    f"{sf.run_date.month}월 {sf.run_date.day}일 자동매수 전 "
                    + ("달러 환전하기" if sf.required_usd is not None else "예수금 채우기")
                ),
                detail=f"{sf.portfolio.name} · {sf.account.name} {detail}",
                cta_label="확인하기",
                link=_LINK_DCA_PLAN,
                deadline=sf.run_date.isoformat(),
            )
        )
    return items + await _fx_waiting_items(user_id, db)


async def _dip_buy_items(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType) -> list[ActionItem]:
    from app.services.dip_buy_service import summarize_user

    today = today_kst()
    s = await summarize_user(db, cache, user_id, with_etfs=False, today=today)
    if not s.active or s.due_amount_krw <= 0 or s.settings is None:
        return []
    run = s.next_notify_date if s.settings.notify_mode == "MONTHLY_DAY" else None
    days = (run - today).days if run else 0
    if run is not None and days > DIP_BUY_ACTION_DAYS:
        return []
    dd = ", ".join(
        f"{r.rule.index_ticker} {r.drawdown_pct:.1f}%" if r.drawdown_pct is not None else r.rule.index_ticker
        for r in s.due_rules
    )
    if run is None:
        title = f"추매 구간 도달 {s.due_amount_krw:,.0f}원"
    else:
        when = "오늘" if days == 0 else f"{run.month}월 {run.day}일"
        title = f"{when} 추매 {s.due_amount_krw:,.0f}원"
    held = " · 적립 자동매수는 전술 방어 국면이라 보류 중" if s.dca_held_portfolios else ""
    return [
        ActionItem(
            id="dip-buy",
            kind="DIP_BUY",
            priority="HIGH" if days <= 1 else "MEDIUM",
            title=title,
            detail=f"52주 고점 대비 {dd} · 여윳돈에서{held}",
            cta_label="종목 보기",
            link=_LINK_DIP_BUY,
            deadline=run.isoformat() if run else None,
        )
    ]


async def _recent_fx_plan_alerts(user_id: uuid.UUID, db: AsyncSession) -> list[tuple[ExchangeRateAlert, str | None]]:
    """최근 `FX_PLAN_ACTION_DAYS`일(KST, 오늘 포함) 안에 발동한 환전 계획 구간 알림(목표 높은 순).

    추가 환전 항목(plans/123)의 알림이면 항목 이름을 함께 돌려준다(적립 계획 알림은 None).
    """
    since = kst_day_start(today_kst() - timedelta(days=FX_PLAN_ACTION_DAYS - 1))
    result = await db.execute(
        select(ExchangeRateAlert, FxExtraNeed.name)
        .outerjoin(FxExtraNeed, FxExtraNeed.id == ExchangeRateAlert.fx_need_id)
        .where(
            ExchangeRateAlert.user_id == user_id,
            ExchangeRateAlert.source == FX_PLAN_ALERT_SOURCE,
            ExchangeRateAlert.triggered_at >= since,
        )
        .order_by(ExchangeRateAlert.target_rate.desc())
    )
    return [(alert, name) for alert, name in result.all()]


async def _fx_plan_items(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType) -> list[ActionItem]:
    """최근 발동한 환전 계획 구간 알림을 한 행으로 — 같은 날 두 구간이 닿아도 행 하나에 금액을 합친다(plans/121)."""
    rows = await _recent_fx_plan_alerts(user_id, db)
    if not rows:
        return []
    alerts = [a for a, _ in rows]
    # 추가 환전 항목 이름(plans/123) — 같은 항목의 두 구간이면 이름은 한 번만
    names = list(dict.fromkeys(name for _, name in rows if name))
    has_dca_plan = any(name is None for _, name in rows)
    scope = ""
    if names:
        others = len(names) - 1 + (1 if has_dca_plan else 0)
        scope = f" ({names[0]} 외 {others}건)" if others else f" ({names[0]})"
    guide = "증권사 앱에서 환전 후 계좌를 동기화하세요" if has_dca_plan else "환전한 뒤 이미 환전한 금액을 고쳐 주세요"
    total_usd = sum(float(a.planned_usd or 0) for a in alerts)
    rates = " · ".join(f"{float(a.target_rate):,.0f}원" for a in alerts)
    amount = f"${total_usd:,.0f} 환전" if total_usd > 0 else "환전"
    return [
        ActionItem(
            id="fx-plan:triggered",
            kind="FX_PLAN",
            priority="HIGH",
            title=f"목표 환율 도달 — {amount}{scope}",
            detail=f"환전 계획 구간 {rates} 이하 도달 · {guide}",
            cta_label="계획 보기",
            link=_LINK_FX_PLAN,
        )
    ]


async def _fx_waiting_items(user_id: uuid.UUID, db: AsyncSession) -> list[ActionItem]:
    """환전 대기(WAITING_FX) 적립 해외 매수 — 환전 후 '다시 매수'가 필요하다(plans/120)."""
    from types import SimpleNamespace

    from app.constants import uses_krw_overseas_order
    from app.models.asset import AssetAccount
    from app.models.rebalancing_plan import RebalancingPlan, RebalancingPlanLeg
    from app.utils.kst import KST

    rows = (
        await db.execute(
            select(RebalancingPlanLeg, Portfolio.name, AssetAccount.asset_type, AssetAccount.krw_overseas_order)
            .join(RebalancingPlan, RebalancingPlan.id == RebalancingPlanLeg.plan_id)
            .outerjoin(Portfolio, Portfolio.id == RebalancingPlan.portfolio_id)
            .outerjoin(AssetAccount, AssetAccount.id == RebalancingPlan.account_id)
            .where(RebalancingPlan.user_id == user_id, RebalancingPlanLeg.status == "WAITING_FX")
        )
    ).all()
    items: list[ActionItem] = []
    for leg, portfolio_name, asset_type, krw_flag in rows:
        required = float(leg.required_usd or 0)
        available = float(leg.available_usd or 0)
        until = leg.fx_retry_until.astimezone(KST) if leg.fx_retry_until else None
        # 키움 원화주문 계좌는 원화 매수여력 환산분까지 본 값이라 "보유 달러"가 아니고,
        # 할 일은 원화 입금이다(plans/129 A3)
        krw_order = uses_krw_overseas_order(SimpleNamespace(asset_type=asset_type, krw_overseas_order=krw_flag))
        items.append(
            ActionItem(
                id=f"dca-fx:{leg.id}",
                kind="DCA_FX_WAITING",
                priority="HIGH",
                title="원화 입금 후 해외 적립 다시 매수" if krw_order else "달러 환전 후 해외 적립 다시 매수",
                detail=(
                    f"{portfolio_name or '포트폴리오'} · 필요 ${required:,.2f} / "
                    + (f"매수여력(원화 환산 포함) ${available:,.2f}" if krw_order else f"보유 ${available:,.2f}")
                    + (f" · {until.month}/{until.day}까지 자동 재확인" if until else "")
                ),
                cta_label="다시 매수",
                link=_LINK_REBALANCING_HISTORY,
                deadline=until.date().isoformat() if until else None,
            )
        )
    return items


def _tax_warning_text(summary: dict[str, Any]) -> str | None:
    """프론트 예전 홈 "주의" 배지(`useTaxLimitsSummary.warningText`)와 같은 우선순위."""
    if (summary.get("health_insurance_estimate") or {}).get("dependent_risk_warning"):
        return "건강보험 피부양자 자격 상실 위험"
    if summary.get("comprehensive_tax_warning"):
        return "금융소득 종합과세 대상 가능"
    if summary.get("domestic_large_holder_warning"):
        name = summary.get("domestic_large_holder_name")
        return f"국내주식 대주주요건 주의 ({name})" if name else "국내주식 대주주요건 주의"
    return None


async def _tax_plan_and_summary(
    user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType
) -> tuple[TaxActionPlan, dict[str, Any]]:
    """세금 소스는 action-items에서 DB 왕복이 가장 많다 — 앱 시작 때 프리페치·카드·재진입이 겹쳐도 한 번만 계산하게
    15분 캐시한다(plans/125 B1·151 A3). 무효화는 `invalidate_tax_action_items_cache`."""
    year = today_kst().year
    key = tax_action_items_key(user_id, year)
    cached = await get_cached_json(cache, key)
    if cached is not None:
        return cached["plan"], cached["summary"]
    plan, summary = await get_tax_action_plan_with_summary(user_id, year, db)
    await set_cached_json(cache, key, {"plan": plan, "summary": summary}, TTL_TAX_ACTION_ITEMS)
    return plan, summary


async def _tax_items(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType) -> list[ActionItem]:
    plan, summary = await _tax_plan_and_summary(user_id, db, cache)
    items: list[ActionItem] = []
    warning = _tax_warning_text(summary)
    if warning:
        items.append(
            ActionItem(
                id="tax-warning",
                kind="TAX_WARNING",
                priority="HIGH",
                title=warning,
                detail="올해 세금 추정 기준 — 연말 전에 확인해 두세요",
                cta_label="세금 추정 보기",
                link=_LINK_TAX_ESTIMATE,
            )
        )
    if plan["actions"]:
        top = plan["actions"][0]
        items.append(
            ActionItem(
                id=f"tax-action:{top['id']}",
                kind="TAX_ACTION",
                priority=top["priority"],
                title=top["title"],
                detail=top["detail"],
                cta_label=top["cta"]["label"],
                link=top["cta"]["link"],
                deadline=top["deadline"],
            )
        )
    return items


async def _challenge_items(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType) -> list[ActionItem]:
    summary = await get_challenge_summary(user_id, db, cache)
    if not summary.needs_attention:
        return []
    today = today_kst()
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    return [
        ActionItem(
            id="challenge:this-month",
            kind="CHALLENGE",
            priority="MEDIUM",
            title="이번 달 적립 챌린지 입금 전",
            detail=f"아직 입금하지 않은 챌린지 {summary.count}개 — 월말 전에 입금하면 연속 기록이 이어져요",
            cta_label="챌린지 보기",
            link=_LINK_CHALLENGE,
            deadline=month_end.isoformat(),
        )
    ]


ANNUAL_REPORT_MONTHS = frozenset({12, 1, 2})
"""연간 결산 행을 띄우는 달(KST) — 한 해가 끝나 갈 때부터 연말정산 무렵까지."""


def annual_report_year(month: int, year: int) -> int | None:
    """결산 행이 가리킬 연도 — 12월은 올해, 1·2월은 지난해, 그 밖의 달은 없음."""
    if month not in ANNUAL_REPORT_MONTHS:
        return None
    return year if month == 12 else year - 1


async def _annual_report_items(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType) -> list[ActionItem]:
    today = today_kst()
    year = annual_report_year(today.month, today.year)
    if year is None:
        return []
    return [
        ActionItem(
            id=f"annual-report:{year}",
            kind="ANNUAL_REPORT",
            priority="LOW",
            title=f"{year}년 투자 결산",
            detail="한 해 순입금·시장 손익·배당과 월별 흐름을 한 화면에서 돌아봐요",
            cta_label="결산 보기",
            # 프론트 라우트 `/annual-report?year=`(App.tsx)와 같은 모양
            link=f"/annual-report?year={year}",
        )
    ]


_Source = Callable[[uuid.UUID, AsyncSession, CacheStoreType], Awaitable[list[ActionItem]]]


# 전술·리밸런싱은 get_action_items가 앞에 붙인다(전술 항목이 난 포트폴리오를 리밸런싱에서 빼야 해서)
def _goal_adjust_link(portfolio_id: uuid.UUID | str | None) -> str:
    # 프론트 rebalancingUrl({ tab: "목표 조정", portfolioId })와 같은 값(추천 모드는 기본값이라 gmode 생략)
    if portfolio_id is None:
        return "/rebalancing?rtab=목표 조정"
    return f"/rebalancing?rtab=목표 조정&portfolioId={portfolio_id}"


async def _recommendation_drift_items(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType) -> list[ActionItem]:
    """추천 비중이 바뀐 포트폴리오(plans/145 C3) — 추천을 적용해 쓰는(`target_source=RECOMMENDATION`) 것만.

    직접 짠 비중이나 전술 비중에 "추천이 바뀌었다"고 하면 따를 이유가 없는 잔소리가 된다. 캐시에 있는 추천만 본다.
    """
    from app.services.alerts.recommendation_drift_alert_service import peek_drifted_portfolios

    drifted = [p for p in await peek_drifted_portfolios(user_id, db, cache) if p.target_source == "RECOMMENDATION"]
    if not drifted:
        return []
    first = drifted[0]
    title = (
        f"{first.name} 추천 비중이 바뀌었어요" if len(drifted) == 1 else f"추천 비중이 바뀐 포트폴리오 {len(drifted)}개"
    )
    return [
        ActionItem(
            id=f"recommendation-drift:{first.id}" if len(drifted) == 1 else "recommendation-drift:all",
            kind="RECOMMENDATION_DRIFT",
            priority="LOW",
            title=title,
            detail="적용한 추천과 지금 추천이 3%p 넘게 달라졌어요 — 다시 적용할지 비교해 보세요",
            cta_label="비교하기",
            # 여러 개면 첫 포트폴리오로 보내지 않는다 — 목표 조정 탭에서 고르게 한다(plans/146 A7)
            link=_goal_adjust_link(first.id if len(drifted) == 1 else None),
        )
    ]


_LINK_NOTIFICATION_SETTINGS = "/settings/notifications"


def _utcnow() -> datetime:
    return datetime.now(UTC)


async def _automation_items(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType) -> list[ActionItem]:
    # 전역 키 두 개 조회라 싸다 — 중단이 없으면 AUTO 알림 조회를 건너뛴다
    health = await get_scheduler_health(db)
    if not health.outages:
        return []
    rows = (
        await db.execute(
            select(RebalancingAlert, Portfolio)
            .join(Portfolio, Portfolio.id == RebalancingAlert.portfolio_id)
            .where(
                RebalancingAlert.user_id == user_id,
                RebalancingAlert.is_active == True,
                RebalancingAlert.mode == "AUTO",
            )
            .options(selectinload(Portfolio.items))
        )
    ).all()
    if not rows:
        return []
    # 무료 플랜은 15분 무요청이면 잠들어 "중단 있음"은 거의 항상 참이다 — 실제로 빠진 AUTO 실행만 알린다(plans/159 C5)
    now = _utcnow()
    window_start = now - timedelta(days=health.window_days)
    # 이름이 같은 포트폴리오끼리 횟수가 합쳐지지 않게 id로 센다(plans/160 B2)
    missed: set[tuple[uuid.UUID, str]] = set()
    names_by_id: dict[uuid.UUID, str] = {}
    for alert, portfolio in rows:
        for day in missed_auto_run_days(alert, portfolio_market_groups(portfolio), health.outages, now, window_start):
            missed.add((portfolio.id, day.isoformat()))
            names_by_id[portfolio.id] = portfolio.name
    if not missed:
        return []
    names = sorted(names_by_id.values())
    target = names[0] if len(names) == 1 else f"{names[0]} 외 {len(names) - 1}개"
    return [
        ActionItem(
            id="automation-paused",
            kind="AUTOMATION_PAUSED",
            priority="MEDIUM",
            title="서버가 멈춰 자동 실행이 빠졌어요",
            detail=(
                f"최근 {health.window_days}일 동안 {target} 자동 실행 {len(missed)}번이 서버가 멈춘 사이에 "
                "지나가 실행되지 않았어요(늦게 실행하지 않아요)"
            ),
            cta_label="확인하기",
            link=_LINK_NOTIFICATION_SETTINGS,
        )
    ]


_SOURCES: list[tuple[str, _Source]] = [
    ("dca", _dca_items),
    ("dip_buy", _dip_buy_items),
    ("fx_plan", _fx_plan_items),
    ("tax", _tax_items),
    ("challenge", _challenge_items),
    ("recommendation", _recommendation_drift_items),
    ("automation", _automation_items),
    ("annual_report", _annual_report_items),
]


_SOURCE_LABELS = {
    "tactical": "전술 배분",
    "rebalance": "리밸런싱",
    "recommendation": "추천 변화",
    "dca": "적립",
    "dip_buy": "낙폭 추매",
    "fx_plan": "환전 계획",
    "tax": "세금",
    "challenge": "챌린지",
    "automation": "자동 실행 상태",
    "annual_report": "연간 결산",
}


def _partial_failure_item(failed: list[str]) -> ActionItem:
    """일부 소스를 못 읽었다는 안내 — 빈 목록이 "할 일 없음"으로 보이지 않게 한다.

    응답 형태를 바꾸면 구버전 앱이 깨지므로 일반 항목으로 끼워 넣는다.
    """
    labels = "·".join(_SOURCE_LABELS.get(name, name) for name in failed)
    return ActionItem(
        id="partial-failure",
        kind="PARTIAL_FAILURE",
        priority="LOW",
        title="일부 할 일을 불러오지 못했어요",
        detail=f"{labels} 정보를 확인하지 못해 빠진 항목이 있을 수 있어요. 잠시 후 다시 확인해 주세요",
        cta_label="다시 보기",
        link="/dashboard",
    )


async def get_action_items(user_id: uuid.UUID, db: AsyncSession, cache: CacheStoreType = None) -> list[ActionItem]:
    collected: list[ActionItem] = []
    failed: list[str] = []
    tactical_portfolio_ids: set[uuid.UUID] = set()
    sources: list[tuple[str, _Source]] = [
        ("tactical", partial(_tactical_items, found_portfolio_ids=tactical_portfolio_ids)),
        ("rebalance", partial(_rebalance_items, skip_portfolio_ids=tactical_portfolio_ids)),
        *_SOURCES,
    ]
    timer = StepTimer("action_items_timing")
    for name, source in sources:
        try:
            collected.extend(await source(user_id, db, cache))
        except Exception as e:
            report_handled_failure("action_items_source_failed", e, source=name)
            failed.append(name)
            # DB 오류로 트랜잭션이 aborted 상태면 뒤 소스 쿼리까지 전부 실패하므로 되돌려 둔다
            # (읽기 전용 요청이라 잃을 쓰기가 없고, 뒤 소스는 ORM 객체를 새로 읽는다)
            try:
                await db.rollback()
            except Exception:
                logger.warning("action_items_rollback_failed", source=name)
        timer.mark(name)
    timer.log(items=len(collected), failed=len(failed))
    # 안정 정렬 — 같은 우선순위·마감이면 소스 순서(전술 → 리밸런싱 → 적립 → 세금 → 챌린지)를 유지한다
    collected.sort(key=lambda it: (_PRIORITY_ORDER[it.priority], it.deadline or "9999-12-31"))
    if failed:
        # 낮은 우선순위라도 상한에 밀려 사라지면 안 된다 — 한 자리를 비워 둔다
        return [*collected[: MAX_ACTION_ITEMS - 1], _partial_failure_item(failed)]
    return collected[:MAX_ACTION_ITEMS]
