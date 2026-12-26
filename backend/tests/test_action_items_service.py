"""홈 "지금 할 일" 집계 (docs/plans/50 M5)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.tactical import TacticalStrategy
from app.schemas.challenge import ChallengeSummary
from app.services import action_items_service as svc


def _drift(needs=True, name="성장형", max_drift=7.4, relative=None, timing=None):
    return SimpleNamespace(
        timing=timing,
        portfolio_id=uuid.uuid4(),
        portfolio_name=name,
        needs_rebalancing=needs,
        max_drift_pct=max_drift,
        drifted_items_count=2,
        threshold_pct=5.0,
        relative_threshold_pct=relative,
    )


def test_drift_rule_text_includes_relative_band():
    assert svc._drift_rule_text(_drift()) == "기준 5%p"
    assert svc._drift_rule_text(_drift(relative=25.0)) == "기준 5%p(또는 목표 대비 25%)"


def _tactical(
    *, last="RISK_ON", applied=None, partial=None, pending=None, weights=None, name="미국 전술", portfolio_id=None
):
    strategy = TacticalStrategy(user_id=uuid.uuid4(), portfolio_id=portfolio_id or uuid.uuid4())
    strategy.last_regime = last
    strategy.applied_regime = applied
    strategy.partial_regime = partial
    strategy.pending_regime = pending
    # 기본 비중표 공격 국면(QQQ 50·SPY 40·현금 10)과 같으면 적용 완료
    items = [
        SimpleNamespace(ticker=t, weight=w) for t, w in (weights or {"QQQ": 50.0, "SPY": 40.0, "CASH": 10.0}).items()
    ]
    return strategy, SimpleNamespace(id=strategy.portfolio_id, name=name, items=items)


def _shortfall(days_until=2, expected=1_000_000.0, cash=300_000.0):
    return SimpleNamespace(
        alert=SimpleNamespace(id=uuid.uuid4(), dca_amount_krw=None),
        portfolio=SimpleNamespace(id=uuid.uuid4(), name="적립식"),
        account=SimpleNamespace(name="키움"),
        run_date=date(2026, 11, 25),
        days_until=days_until,
        cash_krw=cash,
        expected_krw=expected,
        required_usd=None,
        available_usd=None,
    )


def _tax_action(priority="MEDIUM", deadline="2026-12-31", category="PENSION_DEDUCTION"):
    return {
        "id": "pension",
        "category": category,
        "title": "연금 추가 납입",
        "detail": "공제 한도까지 300만원 남음",
        "amount_krw": 3_000_000.0,
        "benefit_krw": 495_000.0,
        "deadline": deadline,
        "priority": priority,
        "uses_income_bracket": True,
        "cta": {"label": "계좌 보기", "link": "/assets?tab=계좌관리"},
    }


def _tax_summary(**warnings):
    return {
        "health_insurance_estimate": {"dependent_risk_warning": warnings.get("dependent", False)},
        "comprehensive_tax_warning": warnings.get("comprehensive", False),
        "domestic_large_holder_warning": warnings.get("large_holder", False),
        "domestic_large_holder_excess_krw": warnings.get("excess", 0.0),
        "domestic_large_holder_name": warnings.get("large_holder_name"),
    }


def _health(outage_minutes=0, count=1):
    from app.services.scheduler_health_service import Outage, SchedulerHealth

    start = datetime(2026, 11, 22, 1, 0)
    outages = [Outage(start, start + timedelta(minutes=outage_minutes))] * count if outage_minutes else []
    return SchedulerHealth(last_heartbeat_at=start, window_days=7, outages=outages)


async def _run(
    *,
    drift=None,
    dca=None,
    tax=None,
    challenge=None,
    tactical=None,
    linked=frozenset(),
    today=date(2026, 11, 23),
    fx_waiting=None,
    fx_plan_alerts=(),
    rec_drift=None,
    dip_buy=None,
    automation=None,
):
    db = MagicMock()
    db.rollback = AsyncMock()
    with (
        patch.object(svc, "_tactical_strategies", new=tactical or AsyncMock(return_value=[])),
        patch.object(svc, "_dca_tactical_linked_portfolio_ids", new=AsyncMock(return_value=set(linked))),
        patch.object(svc, "get_drift_summaries", new=drift or AsyncMock(return_value=[])),
        patch.object(svc, "find_dca_cash_shortfalls", new=dca or AsyncMock(return_value=[])),
        patch.object(svc, "_fx_waiting_items", new=fx_waiting or AsyncMock(return_value=[])),
        patch.object(svc, "get_scheduler_health", new=automation or AsyncMock(return_value=_health())),
        patch.object(
            svc,
            "_recent_fx_plan_alerts",
            new=AsyncMock(return_value=[a if isinstance(a, tuple) else (a, None) for a in fx_plan_alerts]),
        ),
        patch.object(
            svc,
            "get_tax_action_plan_with_summary",
            new=tax or AsyncMock(return_value=({"actions": []}, _tax_summary())),
        ),
        patch.object(
            svc,
            "get_challenge_summary",
            new=challenge or AsyncMock(return_value=ChallengeSummary(needs_attention=False, count=0)),
        ),
        patch.object(svc, "today_kst", return_value=today),
        patch(
            "app.services.alerts.recommendation_drift_alert_service.peek_drifted_portfolios",
            new=rec_drift or AsyncMock(return_value=[]),
        ),
        patch(
            "app.services.dip_buy_service.summarize_user",
            new=dip_buy or AsyncMock(return_value=_dip_summary(due=0.0)),
        ),
    ):
        items = await svc.get_action_items(uuid.uuid4(), db, None)
    return items, db


@pytest.mark.asyncio
async def test_recommendation_drift_only_for_recommendation_sourced():
    """plans/145 C3 — 추천을 적용해 쓰는 포트폴리오만. 직접 짠·전술 비중엔 '추천이 바뀜'을 띄우지 않는다."""
    rec = SimpleNamespace(id=uuid.uuid4(), name="연금", target_source="RECOMMENDATION")
    manual = SimpleNamespace(id=uuid.uuid4(), name="직접", target_source="MANUAL")
    items, _ = await _run(rec_drift=AsyncMock(return_value=[manual, rec]))
    assert [i.kind for i in items] == ["RECOMMENDATION_DRIFT"]
    assert items[0].title == "연금 추천 비중이 바뀌었어요"
    assert items[0].priority == "LOW"
    assert items[0].link == f"/rebalancing?rtab=목표 조정&portfolioId={rec.id}"


@pytest.mark.asyncio
async def test_recommendation_drift_group_links_to_tab_without_portfolio():
    """plans/146 A7 — 여러 개면 첫 포트폴리오로 보내지 않고 목표 조정 탭으로."""
    a = SimpleNamespace(id=uuid.uuid4(), name="연금", target_source="RECOMMENDATION")
    b = SimpleNamespace(id=uuid.uuid4(), name="ISA", target_source="RECOMMENDATION")
    items, _ = await _run(rec_drift=AsyncMock(return_value=[a, b]))
    assert items[0].id == "recommendation-drift:all"
    assert items[0].link == "/rebalancing?rtab=목표 조정"


@pytest.mark.asyncio
async def test_recommendation_drift_skips_manual_only():
    manual = SimpleNamespace(id=uuid.uuid4(), name="직접", target_source=None)
    items, _ = await _run(rec_drift=AsyncMock(return_value=[manual]))
    assert items == []


@pytest.mark.asyncio
async def test_empty_when_no_signals():
    items, _ = await _run()
    assert items == []


@pytest.mark.asyncio
async def test_rebalance_only_for_portfolios_needing_it():
    drifts = [_drift(True, "성장형"), _drift(False, "배당형")]
    items, _ = await _run(drift=AsyncMock(return_value=drifts))
    assert [i.kind for i in items] == ["REBALANCE"]
    item = items[0]
    assert item.title == "성장형 리밸런싱 필요"
    assert "7.4%p" in item.detail
    assert item.link == f"/rebalancing?rtab=포트폴리오&portfolioId={drifts[0].portfolio_id}"


@pytest.mark.asyncio
async def test_rebalance_shows_timing_verdict():
    """plans/145 C2 — 진단 행과 같은 시점 판정을 홈 행에도 붙인다."""
    items, _ = await _run(drift=AsyncMock(return_value=[_drift(True, "성장형", timing="SPLIT")]))
    assert items[0].detail.startswith("분할 실행 · 최대 7.4%p")
    assert items[0].priority == "HIGH"


@pytest.mark.asyncio
async def test_rebalance_on_hold_is_lower_priority():
    """전부 보류(시장 게이트)면 지금 할 일이 아니라 MEDIUM으로 내린다."""
    items, _ = await _run(drift=AsyncMock(return_value=[_drift(True, timing="HOLD")]))
    assert items[0].detail.startswith("보류 · ")
    assert items[0].priority == "MEDIUM"


@pytest.mark.asyncio
async def test_rebalance_group_counts_now():
    drifts = [_drift(True, "A", timing="NOW"), _drift(True, "B", 9.0, timing="HOLD")]
    items, _ = await _run(drift=AsyncMock(return_value=drifts))
    assert items[0].detail.startswith("지금 실행 1개 · B 최대 9.0%p")
    assert items[0].priority == "HIGH"


@pytest.mark.parametrize(("days_until", "priority"), [(2, "HIGH"), (3, "HIGH"), (10, "MEDIUM")])
@pytest.mark.asyncio
async def test_dca_shortfall_priority_by_days_until(days_until, priority):
    sf = _shortfall(days_until=days_until)
    items, _ = await _run(dca=AsyncMock(return_value=[sf]))
    assert items[0].kind == "DCA_SHORTFALL"
    assert items[0].priority == priority
    assert "700,000원 부족" in items[0].detail
    assert items[0].deadline == "2026-11-25"
    # 예수금 부족 푸시와 같은 목적지(적립 계획 탭) — plans/63 P3-4
    assert items[0].link == "/invest-plan?tab=적립 계획"


@pytest.mark.asyncio
async def test_dca_shortfall_without_monthly_amount():
    items, _ = await _run(dca=AsyncMock(return_value=[_shortfall(expected=None, cash=5_000.0)]))
    assert "매수할 예수금이 거의 없어요" in items[0].detail


@pytest.mark.asyncio
async def test_tax_warning_and_top_action():
    tax = AsyncMock(
        return_value=({"actions": [_tax_action(), _tax_action(priority="LOW")]}, _tax_summary(comprehensive=True))
    )
    items, _ = await _run(tax=tax)
    assert [i.kind for i in items] == ["TAX_WARNING", "TAX_ACTION"]  # 1순위 액션만
    assert items[0].title == "금융소득 종합과세 대상 가능"
    assert items[1].cta_label == "계좌 보기"
    assert items[1].link == "/assets?tab=계좌관리"


@pytest.mark.asyncio
async def test_tax_warning_priority_order_matches_frontend():
    tax = AsyncMock(return_value=({"actions": []}, _tax_summary(dependent=True, comprehensive=True)))
    items, _ = await _run(tax=tax)
    assert items[0].title == "건강보험 피부양자 자격 상실 위험"

    tax = AsyncMock(return_value=({"actions": []}, _tax_summary(large_holder=True, large_holder_name="삼성전자")))
    items, _ = await _run(tax=tax)
    assert items[0].title == "국내주식 대주주요건 주의 (삼성전자)"


@pytest.mark.asyncio
async def test_challenge_item_with_month_end_deadline():
    challenge = AsyncMock(return_value=ChallengeSummary(needs_attention=True, count=2))
    items, _ = await _run(challenge=challenge, today=date(2026, 2, 21))
    assert items[0].kind == "CHALLENGE"
    assert "2개" in items[0].detail
    assert items[0].deadline == "2026-02-28"
    assert items[0].link == "/invest-plan?tab=챌린지"


@pytest.mark.asyncio
async def test_rebalance_grouped_into_one_row_when_two_or_more():
    drifts = [_drift(True, "성장형", 6.0), _drift(True, "배당형", 9.3), _drift(False, "안정형")]
    items, _ = await _run(drift=AsyncMock(return_value=drifts))
    assert len(items) == 1
    item = items[0]
    assert item.id == svc.REBALANCE_GROUP_ID
    assert item.kind == "REBALANCE"
    assert item.priority == "HIGH"
    assert item.title == "리밸런싱 필요 · 포트폴리오 2개"
    assert item.detail == "배당형 최대 9.3%p 이탈 외 1개"
    assert item.cta_label == "자세히 보기"
    assert item.link == "/rebalancing"
    assert item.count == 2  # 내비 배지가 묶음 행 하나를 1개로 세지 않게


@pytest.mark.asyncio
async def test_sorted_by_priority_then_deadline_and_capped():
    drifts = [_drift(True, f"P{i}") for i in range(4)]
    tax = AsyncMock(return_value=({"actions": [_tax_action(priority="HIGH", deadline="2026-12-01")]}, _tax_summary()))
    challenge = AsyncMock(return_value=ChallengeSummary(needs_attention=True, count=1))
    items, _ = await _run(
        drift=AsyncMock(return_value=drifts),
        dca=AsyncMock(return_value=[_shortfall(days_until=10)]),
        tax=tax,
        challenge=challenge,
    )
    # 리밸런싱 4개는 1행으로 묶여 적립·챌린지가 상한에 잘리지 않는다 (docs/plans/73)
    # HIGH 중 마감 있는 세금 액션이 먼저, 그다음 마감 없는 리밸런싱(소스 순서 유지)
    assert [i.kind for i in items] == ["TAX_ACTION", "REBALANCE", "DCA_SHORTFALL", "CHALLENGE"]
    assert items[1].id == svc.REBALANCE_GROUP_ID


@pytest.mark.asyncio
async def test_one_source_failure_keeps_others_and_rolls_back():
    challenge = AsyncMock(return_value=ChallengeSummary(needs_attention=True, count=1))
    items, db = await _run(
        drift=AsyncMock(side_effect=RuntimeError("db down")),
        challenge=challenge,
    )
    assert [i.kind for i in items] == ["CHALLENGE", "PARTIAL_FAILURE"]
    db.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# 전술 배분 (docs/plans/75)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_tactical_regime_not_applied_is_high():
    row = _tactical(last="RISK_ON", applied="NEUTRAL", weights={"QQQ": 30.0, "SPY": 40.0, "CASH": 30.0})
    items, _ = await _run(tactical=AsyncMock(return_value=[row]))
    assert [i.kind for i in items] == ["TACTICAL"]
    item = items[0]
    assert item.priority == "HIGH"
    assert item.title == "미국 전술 전술: 공격 국면 비중 적용 전"
    assert item.detail == "제안 나스닥100 50% · S&P500 40% · 현금 10%"
    assert item.cta_label == "적용하기"
    assert item.link == f"/rebalancing?rtab=목표 조정&gmode=전술&portfolioId={row[1].id}"


@pytest.mark.asyncio
async def test_tactical_partial_applied_is_medium():
    row = _tactical(last="RISK_ON", applied="NEUTRAL", partial="RISK_ON")
    items, _ = await _run(tactical=AsyncMock(return_value=[row]))
    assert items[0].priority == "MEDIUM"
    assert items[0].cta_label == "나머지 적용"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"applied": "RISK_ON"},  # 적용 완료 — 현재 비중 = 제안 비중
        {"applied": "RISK_ON", "pending": "NEUTRAL"},  # 전환 확인 중은 할 일 아님
        {"last": None},  # 국면 미확정
    ],
)
@pytest.mark.asyncio
async def test_tactical_no_item(kwargs):
    items, _ = await _run(tactical=AsyncMock(return_value=[_tactical(**kwargs)]))
    assert items == []


@pytest.mark.asyncio
async def test_tactical_weights_changed_after_apply_is_high():
    # 국면은 적용했지만 웅덩이 투입·틸트 등으로 제안 비중이 바뀌었거나 목표를 손으로 고친 경우
    row = _tactical(applied="RISK_ON", weights={"QQQ": 45.0, "SPY": 45.0, "CASH": 10.0})
    items, _ = await _run(tactical=AsyncMock(return_value=[row]))
    assert items[0].priority == "HIGH"


@pytest.mark.asyncio
async def test_tactical_skipped_when_dca_linked():
    row = _tactical(applied="NEUTRAL")
    items, _ = await _run(tactical=AsyncMock(return_value=[row]), linked={row[1].id})
    assert items == []


@pytest.mark.asyncio
async def test_tactical_portfolio_removed_from_rebalance():
    pid = uuid.uuid4()
    tactical_drift, other = _drift(True, "미국 전술", 12.0), _drift(True, "성장형", 6.0)
    tactical_drift.portfolio_id = pid
    row = _tactical(applied="NEUTRAL", portfolio_id=pid)
    items, _ = await _run(tactical=AsyncMock(return_value=[row]), drift=AsyncMock(return_value=[tactical_drift, other]))
    # 전술 포트폴리오는 리밸런싱에서 빠져 남은 1개는 묶음이 아닌 단일 행 — 같은 HIGH면 전술이 먼저
    assert [i.id for i in items] == [f"tactical:{pid}", f"rebalance:{other.portfolio_id}"]


@pytest.mark.asyncio
async def test_tactical_failure_keeps_rebalance_rows():
    drift = _drift(True, "미국 전술")
    items, db = await _run(
        tactical=AsyncMock(side_effect=RuntimeError("db down")), drift=AsyncMock(return_value=[drift])
    )
    assert [i.kind for i in items] == ["REBALANCE", "PARTIAL_FAILURE"]
    db.rollback.assert_awaited_once()


# ── FX_PLAN — 최근 발동한 환전 계획 구간 (plans/121 C) ─────────


@pytest.mark.asyncio
async def test_fx_plan_triggered_tranches_merge_into_one_row():
    alerts = [
        SimpleNamespace(target_rate=1320.0, planned_usd=300.0),
        SimpleNamespace(target_rate=1300.0, planned_usd=250.5),
    ]
    items, _ = await _run(fx_plan_alerts=alerts)
    assert len(items) == 1
    item = items[0]
    assert item.kind == "FX_PLAN"
    assert item.priority == "HIGH"
    assert item.title == "목표 환율 도달 — $550 환전"
    assert "1,320원 · 1,300원 이하" in item.detail
    assert item.link == "/invest-plan?tab=환전"


@pytest.mark.asyncio
async def test_fx_plan_without_amount_still_prompts():
    items, _ = await _run(fx_plan_alerts=[SimpleNamespace(target_rate=1320.0, planned_usd=None)])
    assert items[0].title == "목표 환율 도달 — 환전"


@pytest.mark.asyncio
async def test_recent_fx_plan_alerts_window_starts_kst_two_days_ago():
    from app.utils.kst import KST

    db = MagicMock()
    result = MagicMock()
    result.all.return_value = []
    db.execute = AsyncMock(return_value=result)
    with patch.object(svc, "today_kst", return_value=date(2026, 11, 10)):
        await svc._recent_fx_plan_alerts(uuid.uuid4(), db)
    stmt = db.execute.await_args.args[0]
    params = stmt.compile().params
    assert datetime(2026, 11, 8, tzinfo=KST) in params.values()
    assert "FX_PLAN" in params.values()


@pytest.mark.asyncio
async def test_tax_source_cached_between_calls():
    """plans/125 B1 — 세금 소스는 2분 캐시로 연속 호출 시 한 번만 계산하고, 무효화하면 다시 계산한다."""
    from app.core.cache_store import CacheStore
    from app.utils.cache_invalidation import invalidate_tax_action_items_cache

    cache = CacheStore()
    user_id = uuid.uuid4()
    tax = AsyncMock(return_value=({"actions": []}, _tax_summary()))
    with (
        patch.object(svc, "get_tax_action_plan_with_summary", new=tax),
        patch.object(svc, "today_kst", return_value=date(2026, 11, 23)),
    ):
        await svc._tax_items(user_id, MagicMock(), cache)
        await svc._tax_items(user_id, MagicMock(), cache)
        assert tax.await_count == 1

        await invalidate_tax_action_items_cache(cache, user_id)
        await svc._tax_items(user_id, MagicMock(), cache)
        assert tax.await_count == 2


def _dip_summary(*, due=3_000_000.0, run=date(2026, 11, 25), dd=-21.4, mode="MONTHLY_DAY", held=(), active=True):
    from app.services.dip_buy_service import RuleSummary, UserDipBuySummary

    rule = RuleSummary(
        rule=SimpleNamespace(id=uuid.uuid4(), index_ticker="QQQ", notified_tiers=[]),
        drawdown_pct=dd,
        statuses=[],
        base_krw=10_000_000.0,
        spent_krw=0.0,
        due_amount_krw=due,
        due_tiers=[0] if due else [],
    )
    return UserDipBuySummary(
        settings=SimpleNamespace(is_active=active, notify_mode=mode, reserve_krw=10_000_000.0),
        rules=[rule],
        next_notify_date=run if mode == "MONTHLY_DAY" else None,
        dca_held_portfolios=list(held),
    )


@pytest.mark.asyncio
async def test_dip_buy_row_within_three_days():
    """plans/148 — 매달 정한 날 방식은 알림일 3일 안 추매 금액이 있으면 1행(카드 해시 링크)."""
    items, _ = await _run(dip_buy=AsyncMock(return_value=_dip_summary()))
    assert [i.kind for i in items] == ["DIP_BUY"]
    assert items[0].title == "11월 25일 추매 3,000,000원"
    assert items[0].priority == "MEDIUM"
    assert items[0].link == "/invest-plan?tab=적립 계획#dip-buy"
    assert "QQQ -21.4%" in items[0].detail
    assert items[0].deadline == "2026-11-25"


@pytest.mark.asyncio
async def test_dip_buy_row_today_is_high():
    items, _ = await _run(dip_buy=AsyncMock(return_value=_dip_summary(run=date(2026, 11, 23))))
    assert items[0].title.startswith("오늘 추매")
    assert items[0].priority == "HIGH"


@pytest.mark.asyncio
async def test_dip_buy_row_on_reach_mode_and_tactical_hold():
    """구간 도달 방식은 알림일 없이 바로 1행, 전술 방어 국면 보류 포트폴리오가 있으면 함께 표시."""
    items, _ = await _run(dip_buy=AsyncMock(return_value=_dip_summary(mode="ON_REACH", held=["나스닥 적립"])))
    assert items[0].title == "추매 구간 도달 3,000,000원"
    assert items[0].priority == "HIGH"
    assert items[0].deadline is None
    assert "전술 방어 국면" in items[0].detail


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "summary",
    [
        _dip_summary(due=0.0),
        _dip_summary(run=date(2026, 11, 27)),
        _dip_summary(active=False),
    ],
)
async def test_dip_buy_no_row(summary):
    items, _ = await _run(dip_buy=AsyncMock(return_value=summary))
    assert items == []


def _auto_row(name="성장", execution_time="10:00", trigger="BOTH", market="KOSPI"):
    alert = SimpleNamespace(auto_execution_time=execution_time, trigger_condition=trigger)
    portfolio = SimpleNamespace(id=uuid.uuid4(), name=name, items=[SimpleNamespace(market=market, members=[])])
    return alert, portfolio


def _outage_health(start_utc, end_utc):
    from app.services.scheduler_health_service import Outage, SchedulerHealth

    return SchedulerHealth(last_heartbeat_at=end_utc, window_days=7, outages=[Outage(start_utc, end_utc)])


async def _automation(health, rows, now=datetime(2026, 11, 25, 0, 0, tzinfo=UTC)):
    db = MagicMock()
    result = MagicMock()
    result.all.return_value = rows
    db.execute = AsyncMock(return_value=result)
    with (
        patch.object(svc, "get_scheduler_health", new=AsyncMock(return_value=health)),
        patch.object(svc, "_utcnow", return_value=now),
    ):
        return await svc._automation_items(uuid.uuid4(), db, None), db


@pytest.mark.asyncio
async def test_automation_paused_when_outage_swallowed_auto_run():
    """plans/159 C5 — 중단 구간이 AUTO 실행 시각(11/24 10:00 KST)을 덮어 실행이 빠졌을 때만 항목."""
    health = _outage_health(datetime(2026, 11, 24, 0, 30, tzinfo=UTC), datetime(2026, 11, 24, 1, 30, tzinfo=UTC))
    items, _ = await _automation(health, [_auto_row()])
    assert [i.kind for i in items] == ["AUTOMATION_PAUSED"]
    assert items[0].link == "/settings/notifications"
    assert "성장" in items[0].detail
    assert "1번" in items[0].detail


@pytest.mark.asyncio
async def test_automation_paused_counts_same_name_portfolios_separately():
    """plans/160 B2 — 이름이 같은 두 포트폴리오의 놓친 실행이 하나로 합쳐지지 않는다."""
    health = _outage_health(datetime(2026, 11, 24, 0, 30, tzinfo=UTC), datetime(2026, 11, 24, 1, 30, tzinfo=UTC))
    items, _ = await _automation(health, [_auto_row(), _auto_row()])
    assert "2번" in items[0].detail
    assert "성장 외 1개" in items[0].detail


@pytest.mark.asyncio
async def test_automation_paused_hidden_when_outage_misses_execution_time():
    # 무료 플랜 슬립은 거의 항상 있다 — 실행 시각을 비껴간 중단(12~13시 KST)은 알리지 않는다
    health = _outage_health(datetime(2026, 11, 24, 3, 0, tzinfo=UTC), datetime(2026, 11, 24, 4, 0, tzinfo=UTC))
    items, _ = await _automation(health, [_auto_row()])
    assert items == []


@pytest.mark.asyncio
async def test_automation_paused_skips_alert_query_without_outage():
    from app.services.scheduler_health_service import SchedulerHealth

    items, db = await _automation(SchedulerHealth(last_heartbeat_at=None, window_days=7, outages=[]), [_auto_row()])
    assert items == []
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    ("month", "expected"),
    [(11, None), (12, 2026), (1, 2025), (2, 2025), (3, None)],
)
def test_annual_report_year_only_dec_to_feb(month, expected):
    """plans/268 C — 12월은 올해, 1·2월은 지난해 결산, 그 밖의 달은 행이 없다."""
    assert svc.annual_report_year(month, 2026) == expected


@pytest.mark.asyncio
async def test_annual_report_item_in_january_points_to_last_year():
    items, _ = await _run(today=date(2027, 1, 5))
    report = [i for i in items if i.kind == "ANNUAL_REPORT"]
    assert len(report) == 1
    assert report[0].priority == "LOW"
    assert report[0].title == "2026년 투자 결산"
    assert report[0].link == "/annual-report?year=2026"


@pytest.mark.asyncio
async def test_annual_report_item_absent_in_november():
    items, _ = await _run(today=date(2026, 11, 30))
    assert all(i.kind != "ANNUAL_REPORT" for i in items)
