"""낙폭 추매 안내(plans/147·148) — 규칙 몫·구간 계산·사이클 초기화·완료 기록·ETF 대안·API·알림 잡."""

from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.exceptions import BadRequestError, ConflictError, NotFoundError
from app.jobs import dca_dip_buy_notice as job
from app.services import dip_buy_calculator as calc
from app.services import dip_buy_service as svc

TIERS = [dict(t) for t in calc.DEFAULT_TIERS]
USER = uuid.uuid4()


def _settings(**kw):
    base = dict(
        user_id=USER,
        reserve_krw=10_000_000.0,
        notify_mode="ON_REACH",
        notify_day=None,
        is_active=True,
        reserve_source="MANUAL",
        reserve_account_ids=[],
        reserve_keep_krw=0.0,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _rule(index="QQQ", allocation=100.0, **kw):
    base = dict(
        id=uuid.uuid4(),
        user_id=USER,
        index_ticker=index,
        allocation_pct=allocation,
        tiers=TIERS,
        cycle_base_krw=None,
        completed=[],
        notified_tiers=[],
        is_active=True,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _summ(settings, rules, drawdowns):
    return {s.rule.index_ticker: s for s in svc.summarize_rules(settings, rules, drawdowns)}


# ── 순수 계산 ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("dd", "expected_due", "amount"),
    [
        (-9.9, [], 0),
        (-10.0, [0], 2_000_000),
        (-21.0, [0, 1], 5_000_000),  # 한 번에 두 구간을 건너뛰면 합산
        (-35.0, [0, 1, 2], 10_000_000),
        (None, [], 0),  # 낙폭 확인 불가면 안내하지 않는다
    ],
)
def test_single_rule_due(dd, expected_due, amount):
    s = _summ(_settings(), [_rule()], {"QQQ": dd})["QQQ"]
    assert s.due_tiers == expected_due
    assert s.due_amount_krw == amount


def test_allocation_splits_reserve_between_rules():
    # 여윳돈 1,000만원을 QQQ 60%·SPY 40% — 구간 비율은 각 몫 안에서
    out = _summ(_settings(), [_rule("QQQ", 60), _rule("SPY", 40)], {"QQQ": -12.0, "SPY": -21.0})
    assert out["QQQ"].base_krw == 6_000_000
    assert out["QQQ"].due_amount_krw == 1_200_000
    assert out["SPY"].due_amount_krw == 2_000_000  # 400만원 × (20+30)%


def test_other_rule_purchase_does_not_shrink_share():
    # QQQ가 120만원 추매해 여윳돈이 880만원 — SPY 몫은 풀(880+120) × 40% = 400만원 그대로
    qqq = _rule("QQQ", 60, cycle_base_krw=6e6, completed=[{"tier": 0, "amount_krw": 1.2e6}])
    out = _summ(_settings(reserve_krw=8_800_000.0), [qqq, _rule("SPY", 40)], {"QQQ": -12.0, "SPY": -10.5})
    assert out["SPY"].base_krw == 4_000_000
    assert out["SPY"].due_amount_krw == 800_000
    assert out["QQQ"].due_amount_krw == 0  # 이미 완료한 구간


def test_completed_tier_uses_cycle_base_and_remaining_share():
    rule = _rule(cycle_base_krw=10_000_000.0, completed=[{"tier": 0, "amount_krw": 2e6}])
    s = _summ(_settings(reserve_krw=8_000_000.0), [rule], {"QQQ": -22.0})["QQQ"]
    assert [t["state"] for t in s.statuses] == ["DONE", "DUE", "WAITING"]
    assert s.due_amount_krw == 3_000_000
    assert s.remaining_krw == 8_000_000


def test_simultaneous_rules_capped_by_reserve_in_order():
    # 여윳돈을 손으로 줄여 남은 몫보다 적으면 규칙 순서대로 여윳돈만큼만
    q = _rule("QQQ", 50, cycle_base_krw=5e6)
    sp = _rule("SPY", 50, cycle_base_krw=5e6)
    out = _summ(_settings(reserve_krw=2_000_000.0), [q, sp], {"QQQ": -35.0, "SPY": -35.0})
    assert out["QQQ"].due_amount_krw == 2_000_000
    assert out["SPY"].due_amount_krw == 0


def test_paused_settings_or_rule_has_no_due():
    assert _summ(_settings(is_active=False), [_rule()], {"QQQ": -35.0})["QQQ"].due_amount_krw == 0
    assert _summ(_settings(), [_rule(is_active=False)], {"QQQ": -35.0})["QQQ"].due_amount_krw == 0
    assert svc.summarize_rules(None, [_rule()], {"QQQ": -35.0})[0].due_amount_krw == 0


@pytest.mark.parametrize(
    ("dd", "completed", "base", "expected"),
    [
        (-2.9, [{"tier": 0}], None, True),
        (-3.1, [{"tier": 0}], None, False),
        (-1.0, [], None, False),  # 지울 기록이 없으면 저장하지 않는다
        (-1.0, [], 5e6, True),
        (None, [{"tier": 0}], None, False),
    ],
)
def test_should_reset(dd, completed, base, expected):
    assert calc.should_reset(dd, completed, base) is expected


def test_should_reset_notified_only_cycle():
    """알림만 받고 사지 않은 사이클도 회복하면 지운다 — 남기면 다음 하락에 그 구간을 다시 알리지 않는다."""
    assert calc.should_reset(-1.0, [], None, [0]) is True
    assert calc.should_reset(-5.0, [], None, [0]) is False


def test_should_reset_keeps_gap_below_shallow_first_tier():
    """첫 구간이 얕으면 그 절반 위로 회복해야 지운다 — 도달 기준과 같으면 종가가 오갈 때마다 기록이 지워진다."""
    shallow = [{"drawdown_pct": 2.0, "ratio_pct": 50.0}, {"drawdown_pct": 10.0, "ratio_pct": 50.0}]
    assert calc.should_reset(-2.5, [], None, [0], shallow) is False
    assert calc.should_reset(-1.9, [{"tier": 0}], None, None, shallow) is False  # 첫 구간 위로 살짝 반등
    assert calc.should_reset(-1.1, [], None, [0], shallow) is False
    assert calc.should_reset(-0.9, [], None, [0], shallow) is True
    three = [{"drawdown_pct": 3.0, "ratio_pct": 100.0}]
    assert calc.should_reset(-2.9, [{"tier": 0}], None, None, three) is False
    assert calc.should_reset(-1.4, [{"tier": 0}], None, None, three) is True
    # 첫 구간이 6% 이상이면 기존 기준(−3% 이내) 그대로
    assert calc.should_reset(-2.9, [], None, [0], TIERS) is True
    assert calc.should_reset(-3.1, [], None, [0], TIERS) is False


@pytest.mark.parametrize(
    ("tiers", "expected"),
    [
        (None, 3.0),
        ([], 3.0),
        ([{"drawdown_pct": 10.0, "ratio_pct": 20.0}], 3.0),
        ([{"drawdown_pct": 2.0, "ratio_pct": 20.0}], 1.0),
        ([{"drawdown_pct": 1.0, "ratio_pct": 20.0}], 0.5),
    ],
)
def test_reset_threshold_pct(tiers, expected):
    assert calc.reset_threshold_pct(tiers) == expected


@pytest.mark.parametrize(
    ("dd", "expected"),
    [(-9.9, True), (-10.0, False), (-25.0, False), (None, False)],
)
def test_recovered_above_tiers(dd, expected):
    assert calc.recovered_above_tiers(TIERS, dd) is expected
    assert calc.recovered_above_tiers([], -1.0) is False


@pytest.mark.parametrize(
    "tiers",
    [
        [],
        [{"drawdown_pct": 10, "ratio_pct": 20}] * 4,
        [{"drawdown_pct": 20, "ratio_pct": 20}, {"drawdown_pct": 10, "ratio_pct": 20}],
        [{"drawdown_pct": 10, "ratio_pct": 60}, {"drawdown_pct": 20, "ratio_pct": 50}],
        [{"drawdown_pct": 70, "ratio_pct": 20}],
    ],
)
def test_validate_tiers_rejects(tiers):
    assert calc.validate_tiers(tiers) is not None


def test_validate_tiers_accepts_default():
    assert calc.validate_tiers(TIERS) is None


@pytest.mark.parametrize(
    ("allocations", "ok"),
    [([100], True), ([60, 40], True), ([60, 41], False), ([0.5], False), ([], True)],
)
def test_validate_allocations(allocations, ok):
    assert (calc.validate_allocations(allocations) is None) is ok


@pytest.mark.parametrize(
    ("others", "new", "expected"),
    [
        ([60], 40, [60]),  # 남은 몫이 충분하면 그대로
        ([100], 50, [50]),
        ([60, 40], 50, [30, 20]),
        ([100], 99, [1]),
        ([100], 100, None),  # 다른 규칙을 1% 이상 남길 수 없다
        ([50, 50], 99, None),
    ],
)
def test_shrink_allocations(others, new, expected):
    assert calc.shrink_allocations(others, new) == expected


@pytest.mark.parametrize(
    ("day", "today", "expected"),
    [
        (25, date(2026, 11, 23), date(2026, 11, 25)),
        (25, date(2026, 11, 25), date(2026, 11, 25)),
        (20, date(2026, 11, 23), date(2026, 12, 21)),  # 12/20 일요일 → 다음 거래일
        (28, date(2026, 2, 27), date(2026, 3, 3)),  # 2/28 토 → 3/2 월(삼일절 대체공휴일) → 3/3
        (1, date(2026, 1, 1), date(2026, 1, 2)),  # 1/1 휴장 → 1/2
    ],
)
def test_next_notify_date(day, today, expected):
    from app.utils.market_hours import is_krx_trading_day

    assert calc.next_notify_date(day, today, is_krx_trading_day) == expected


def test_next_notify_date_rolled_from_last_month():
    # 지난달 30일이 주말이라 이번 달 1일로 밀렸으면 그날이 알림일
    def trading(d: date) -> bool:
        return d not in {date(2026, 5, 30), date(2026, 5, 31)}

    assert calc.next_notify_date(28, date(2026, 6, 1), lambda d: d >= date(2026, 6, 1) or trading(d)) == date(
        2026, 6, 28
    )
    assert calc.next_notify_date(30, date(2026, 6, 1), trading) == date(2026, 6, 1)


# ── ETF 대안 ───────────────────────────────────────────────

CANDIDATES = [
    {"ticker": "QQQ", "name": "Invesco QQQ Trust", "market": "NASDAQ"},
    {"ticker": "133690", "name": "TIGER 미국나스닥100", "market": "KOSPI"},
    {"ticker": "QLD", "name": "ProShares Ultra QQQ", "market": "NYSE"},
    {"ticker": "441680", "name": "TIGER 미국나스닥100커버드콜(합성)", "market": "KOSPI"},
    {"ticker": "360750", "name": "TIGER 미국S&P500", "market": "KOSPI"},
    {"ticker": "069500", "name": "KODEX 200", "market": "KOSPI"},
]


def test_candidate_etfs_match_index_and_skip_leveraged_covered_call():
    assert [c["ticker"] for c in svc.candidate_etfs_for_index(CANDIDATES, "QQQ")] == ["QQQ", "133690"]
    assert [c["ticker"] for c in svc.candidate_etfs_for_index(CANDIDATES, "SPY")] == ["360750"]
    assert svc.candidate_etfs_for_index(None, "QQQ") == []


async def test_attach_etfs_floor_shares_and_usd(mock_db):
    s = svc.summarize_rules(_settings(), [_rule()], {"QQQ": -12.0})[0]  # 200만원
    with (
        patch(
            "app.services.market_data.price_service.fetch_prices_batch_krw",
            AsyncMock(return_value={"QQQ": 750_000.0, "133690": 130_000.0}),
        ),
        patch("app.utils.currency.get_live_or_cached_usd_krw", AsyncMock(return_value=(1500.0, True))),
    ):
        await svc.attach_etfs(mock_db, None, USER, [s], CANDIDATES)
    assert [(e.ticker, e.shares, e.amount_krw, e.amount_usd, e.price_krw, e.price_usd) for e in s.etfs] == [
        ("QQQ", 2, 1_500_000, 1000.0, 750_000.0, 500.0),
        ("133690", 15, 1_950_000, None, 130_000.0, None),
    ]


async def test_attach_etfs_fallback_rate_hides_usd_price(mock_db):
    s = svc.summarize_rules(_settings(), [_rule()], {"QQQ": -12.0})[0]
    with (
        patch(
            "app.services.market_data.price_service.fetch_prices_batch_krw",
            AsyncMock(return_value={"QQQ": 750_000.0}),
        ),
        patch("app.utils.currency.get_live_or_cached_usd_krw", AsyncMock(return_value=(1300.0, False))),
    ):
        await svc.attach_etfs(mock_db, None, USER, [s], CANDIDATES)
    assert [(e.ticker, e.price_krw, e.amount_usd, e.price_usd) for e in s.etfs] == [("QQQ", 750_000.0, None, None)]


async def test_attach_etfs_reads_rate_before_prices(mock_db):
    """환율을 먼저 받아야 캐시가 빈 아침에도 가격 환산과 달러 표시가 같은 환율을 쓴다."""
    s = svc.summarize_rules(_settings(), [_rule()], {"QQQ": -12.0})[0]
    order: list[str] = []

    async def rate(_cache):
        order.append("rate")
        return 1500.0, True

    async def prices(*_a, **_k):
        order.append("prices")
        return {"QQQ": 750_000.0}

    with (
        patch("app.services.market_data.price_service.fetch_prices_batch_krw", prices),
        patch("app.utils.currency.get_live_or_cached_usd_krw", rate),
    ):
        await svc.attach_etfs(mock_db, None, USER, [s], CANDIDATES)
    assert order == ["rate", "prices"]


async def test_attach_etfs_price_failure_keeps_amount_only(mock_db):
    s = svc.summarize_rules(_settings(), [_rule()], {"QQQ": -12.0})[0]
    with patch(
        "app.services.market_data.price_service.fetch_prices_batch_krw", AsyncMock(side_effect=RuntimeError("x"))
    ):
        await svc.attach_etfs(mock_db, None, USER, [s], CANDIDATES)
    assert s.etfs == []
    assert s.due_amount_krw == 2_000_000


async def test_attach_etfs_skips_without_due_or_candidates(mock_db):
    s = svc.summarize_rules(_settings(), [_rule()], {"QQQ": -5.0})[0]
    with patch("app.services.market_data.price_service.fetch_prices_batch_krw", AsyncMock()) as prices:
        await svc.attach_etfs(mock_db, None, USER, [s], CANDIDATES)
    prices.assert_not_awaited()


@pytest.mark.parametrize(
    ("price", "dd", "tier", "expected"),
    [
        (100.0, -20.0, 30.0, 87.5),  # 고점 125 → −30%면 87.5
        (100.0, 0.0, 10.0, 90.0),  # 지금이 고점
        (100.0, -25.0, 10.0, 120.0),  # 이미 지난 구간은 지금보다 높은 값
        (100.0, None, 10.0, None),  # 낙폭 모르면 추정 안 함
        (0.0, -5.0, 10.0, None),
    ],
)
def test_tier_price(price, dd, tier, expected):
    got = calc.tier_price(price, dd, tier)
    assert got == (pytest.approx(expected) if expected is not None else None)


async def test_attach_etfs_include_waiting_adds_tier_prices(mock_db):
    s = svc.summarize_rules(_settings(), [_rule()], {"QQQ": -5.0})[0]  # 대기 — 안내 금액 0
    with (
        patch(
            "app.services.market_data.price_service.fetch_prices_batch_krw",
            AsyncMock(return_value={"QQQ": 750_000.0, "133690": 130_000.0}),
        ),
        patch("app.utils.currency.get_live_or_cached_usd_krw", AsyncMock(return_value=(1500.0, True))),
    ):
        await svc.attach_etfs(mock_db, None, USER, [s], CANDIDATES, include_waiting=True)
    qqq, tiger = s.etfs
    assert (qqq.shares, qqq.amount_krw) == (0, 0)
    assert qqq.tier_price_krw == [710_526, 631_579, 552_632]
    assert qqq.tier_price_usd == [473.68, 421.05, 368.42]
    assert tiger.tier_price_krw == [123_158, 109_474, 95_789]
    assert tiger.tier_price_usd is None  # 국내 상장은 원화만


async def test_attach_etfs_unknown_drawdown_has_no_tier_prices(mock_db):
    s = svc.summarize_rules(_settings(), [_rule()], {"QQQ": None})[0]
    with (
        patch(
            "app.services.market_data.price_service.fetch_prices_batch_krw",
            AsyncMock(return_value={"QQQ": 750_000.0}),
        ),
        patch("app.utils.currency.get_live_or_cached_usd_krw", AsyncMock(return_value=(1500.0, True))),
    ):
        await svc.attach_etfs(mock_db, None, USER, [s], CANDIDATES, include_waiting=True)
    assert [(e.tier_price_krw, e.tier_price_usd) for e in s.etfs] == [([], None)]


# ── 서비스 ──────────────────────────────────────────────────


def test_reset_if_recovered_clears_cycle_and_notified():
    rule = _rule(completed=[{"tier": 0, "amount_krw": 1}], cycle_base_krw=1e7, notified_tiers=[0])
    assert svc.reset_if_recovered(rule, -1.0) is True
    assert (rule.completed, rule.cycle_base_krw, rule.notified_tiers) == ([], None, [])


def _db_with(mock_db, settings, rules):
    mock_db.scalar = AsyncMock(return_value=settings)
    result = MagicMock()
    result.scalars.return_value.all.return_value = rules
    mock_db.execute = AsyncMock(return_value=result)
    return mock_db


async def test_mark_completed_records_due_tiers_and_subtracts_reserve(mock_db):
    settings, rule = _settings(), _rule("QQQ", 60)
    _db_with(mock_db, settings, [rule, _rule("SPY", 40)])
    with patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -21.0, "SPY": -1.0})):
        await svc.mark_completed(mock_db, None, USER, rule.id, None)
    assert [c["tier"] for c in rule.completed] == [0, 1]
    assert [c["amount_krw"] for c in rule.completed] == [1_200_000, 1_800_000]
    assert rule.cycle_base_krw == 6_000_000
    assert settings.reserve_krw == 7_000_000
    mock_db.commit.assert_awaited()


async def test_mark_completed_with_actual_amount(mock_db):
    settings, rule = _settings(), _rule()
    _db_with(mock_db, settings, [rule])
    with patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -12.0})):
        await svc.mark_completed(mock_db, None, USER, rule.id, 1_800_000)
    assert rule.completed[0]["amount_krw"] == 1_800_000
    assert settings.reserve_krw == 8_200_000


async def test_mark_completed_without_due_tier_is_400(mock_db):
    rule = _rule()
    _db_with(mock_db, _settings(), [rule])
    with (
        patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -5.0})),
        pytest.raises(BadRequestError),
    ):
        await svc.mark_completed(mock_db, None, USER, rule.id, None)


async def test_mark_completed_other_users_rule_is_404(mock_db):
    _db_with(mock_db, _settings(), [_rule()])
    with (
        patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -12.0})),
        pytest.raises(NotFoundError),
    ):
        await svc.mark_completed(mock_db, None, USER, uuid.uuid4(), None)


async def test_mark_completed_locks_settings_and_rules(mock_db):
    """두 번 누른 요청이 같은 구간을 두 번 적지 않게 설정·규칙 행을 잠근다(시세 조회는 잠그기 전)."""
    settings, rule = _settings(), _rule()
    _db_with(mock_db, settings, [rule])
    with patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -12.0})):
        await svc.mark_completed(mock_db, None, USER, rule.id, None)
    # 첫 설정 조회는 잠그기 전(계좌 여윳돈이면 계좌 현금을 락 밖에서 읽으려고), 두 번째가 잠금
    preview_stmt, settings_stmt = (c.args[0] for c in mock_db.scalar.await_args_list[:2])
    rules_stmt = mock_db.execute.await_args_list[0].args[0]
    assert preview_stmt._for_update_arg is None
    assert settings_stmt._for_update_arg is not None
    assert rules_stmt._for_update_arg is not None


async def test_mark_completed_second_call_after_done_is_400(mock_db):
    settings, rule = _settings(), _rule()
    _db_with(mock_db, settings, [rule])
    with patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -12.0})):
        await svc.mark_completed(mock_db, None, USER, rule.id, None)
        with pytest.raises(BadRequestError):
            await svc.mark_completed(mock_db, None, USER, rule.id, None)
    assert len(rule.completed) == 1
    assert settings.reserve_krw == 8_000_000


async def test_upsert_settings_mid_cycle_reserve_change_rebases(mock_db):
    settings = _settings(reserve_krw=8e6)
    rule = _rule("QQQ", 50, cycle_base_krw=5e6, completed=[{"tier": 0, "amount_krw": 2e6}])
    _db_with(mock_db, settings, [rule, _rule("SPY", 50)])
    await svc.upsert_settings(mock_db, USER, reserve_krw=13e6, notify_mode="ON_REACH", notify_day=None, is_active=True)
    assert rule.cycle_base_krw == 7.5e6  # (새 여윳돈 13 + 이미 추매 2) × 50%
    assert settings.reserve_krw == 13e6


async def test_upsert_settings_creates_and_clears_day_for_on_reach(mock_db):
    mock_db.scalar = AsyncMock(return_value=None)
    created = await svc.upsert_settings(
        mock_db, USER, reserve_krw=5e6, notify_mode="ON_REACH", notify_day=25, is_active=True
    )
    mock_db.add.assert_called_once()
    assert created.notify_day is None


async def test_upsert_settings_monthly_requires_day(mock_db):
    with pytest.raises(BadRequestError):
        await svc.upsert_settings(
            mock_db, USER, reserve_krw=5e6, notify_mode="MONTHLY_DAY", notify_day=None, is_active=True
        )


async def test_create_rule_requires_settings(mock_db):
    mock_db.scalar = AsyncMock(return_value=None)
    with pytest.raises(BadRequestError):
        await svc.create_rule(mock_db, USER, index_ticker="QQQ", allocation_pct=50, tiers=TIERS, is_active=True)


async def test_create_rule_rejects_duplicate_index_and_over_allocation(mock_db):
    _db_with(mock_db, _settings(), [_rule("QQQ", 70)])
    with pytest.raises(ConflictError):
        await svc.create_rule(mock_db, USER, index_ticker="QQQ", allocation_pct=10, tiers=TIERS, is_active=True)
    with pytest.raises(BadRequestError):
        await svc.create_rule(mock_db, USER, index_ticker="SPY", allocation_pct=40, tiers=TIERS, is_active=True)
    await svc.create_rule(mock_db, USER, index_ticker="SPY", allocation_pct=30, tiers=TIERS, is_active=True)
    mock_db.add.assert_called_once()


async def test_create_rule_shrink_others_fits_full_allocation(mock_db):
    """SPY 100% 하나뿐이어도 QQQ를 추가할 수 있다 — SPY를 비율대로 줄이고 사이클 기준액도 새 배분으로."""
    spy = _rule("SPY", 100, cycle_base_krw=1e7, completed=[{"tier": 0, "amount_krw": 2e6}])
    _db_with(mock_db, _settings(reserve_krw=8e6), [spy])
    await svc.create_rule(
        mock_db, USER, index_ticker="QQQ", allocation_pct=50, tiers=TIERS, is_active=True, shrink_others=True
    )
    assert spy.allocation_pct == 50
    assert spy.cycle_base_krw == 5e6  # (8 + 2) × 50%
    added = mock_db.add.call_args.args[0]
    assert (added.index_ticker, added.allocation_pct) == ("QQQ", 50)


async def test_create_rule_without_shrink_keeps_400(mock_db):
    spy = _rule("SPY", 100)
    _db_with(mock_db, _settings(), [spy])
    with pytest.raises(BadRequestError):
        await svc.create_rule(mock_db, USER, index_ticker="QQQ", allocation_pct=50, tiers=TIERS, is_active=True)
    assert spy.allocation_pct == 100


async def test_create_rule_shrink_impossible_is_400(mock_db):
    spy = _rule("SPY", 100)
    _db_with(mock_db, _settings(), [spy])
    with pytest.raises(BadRequestError):
        await svc.create_rule(
            mock_db, USER, index_ticker="QQQ", allocation_pct=100, tiers=TIERS, is_active=True, shrink_others=True
        )
    assert spy.allocation_pct == 100


async def test_update_rule_shrink_others(mock_db):
    qqq, spy = _rule("QQQ", 50), _rule("SPY", 50)
    _db_with(mock_db, _settings(), [qqq, spy])
    await svc.update_rule(
        mock_db, USER, qqq.id, index_ticker="QQQ", allocation_pct=70, tiers=TIERS, is_active=True, shrink_others=True
    )
    assert (qqq.allocation_pct, spy.allocation_pct) == (70, 30)


async def test_update_rule_index_change_clears_cycle(mock_db):
    rule = _rule(cycle_base_krw=1e7, completed=[{"tier": 0, "amount_krw": 2e6}], notified_tiers=[0])
    _db_with(mock_db, _settings(), [rule])
    await svc.update_rule(mock_db, USER, rule.id, index_ticker="SPY", allocation_pct=100, tiers=TIERS, is_active=True)
    assert (rule.completed, rule.cycle_base_krw, rule.notified_tiers) == ([], None, [])
    assert rule.index_ticker == "SPY"


async def test_update_rule_tier_threshold_change_drops_that_tiers_records(mock_db):
    """구간 낙폭을 바꾸면 그 구간의 옛 기준 기록은 버린다 — 비율만 바뀐 구간은 유지."""
    rule = _rule(
        cycle_base_krw=1e7,
        completed=[{"tier": 0, "amount_krw": 2e6}, {"tier": 1, "amount_krw": 3e6}],
        notified_tiers=[0, 1],
    )
    _db_with(mock_db, _settings(), [rule])
    new_tiers = [
        {"drawdown_pct": 5.0, "ratio_pct": 20.0},  # 낙폭 변경
        {"drawdown_pct": 20.0, "ratio_pct": 40.0},  # 비율만 변경
    ]
    await svc.update_rule(
        mock_db, USER, rule.id, index_ticker="QQQ", allocation_pct=100, tiers=new_tiers, is_active=True
    )
    assert [c["tier"] for c in rule.completed] == [1]
    assert rule.notified_tiers == [1]


async def test_update_rule_inserted_tier_moves_records(mock_db):
    """얕은 구간을 앞에 넣어도 이미 산 구간 기록은 같은 낙폭의 새 순번으로 옮긴다 — 지우면 산 구간을 또 권한다."""
    rule = _rule(cycle_base_krw=1e7, completed=[{"tier": 0, "amount_krw": 2e6}], notified_tiers=[0, 1])
    _db_with(mock_db, _settings(), [rule])
    new_tiers = [
        {"drawdown_pct": 5.0, "ratio_pct": 10.0},
        {"drawdown_pct": 10.0, "ratio_pct": 20.0},
        {"drawdown_pct": 20.0, "ratio_pct": 30.0},
    ]
    await svc.update_rule(
        mock_db, USER, rule.id, index_ticker="QQQ", allocation_pct=100, tiers=new_tiers, is_active=True
    )
    assert rule.completed == [{"tier": 1, "amount_krw": 2e6}]
    assert rule.notified_tiers == [1, 2]
    assert rule.cycle_base_krw == 1e7


async def test_update_rule_removed_middle_tier_keeps_deeper_records(mock_db):
    rule = _rule(
        cycle_base_krw=1e7,
        completed=[{"tier": 1, "amount_krw": 3e6}, {"tier": 2, "amount_krw": 5e6}],
        notified_tiers=[0, 1, 2],
    )
    _db_with(mock_db, _settings(), [rule])
    new_tiers = [{"drawdown_pct": 10.0, "ratio_pct": 20.0}, {"drawdown_pct": 30.0, "ratio_pct": 50.0}]
    await svc.update_rule(
        mock_db, USER, rule.id, index_ticker="QQQ", allocation_pct=100, tiers=new_tiers, is_active=True
    )
    assert rule.completed == [{"tier": 1, "amount_krw": 5e6}]
    assert rule.notified_tiers == [0, 1]


async def test_update_rule_allocation_change_rebases_cycle(mock_db):
    rule = _rule("QQQ", 50, cycle_base_krw=5e6, completed=[{"tier": 0, "amount_krw": 1e6}])
    _db_with(mock_db, _settings(reserve_krw=9e6), [rule])
    await svc.update_rule(mock_db, USER, rule.id, index_ticker="QQQ", allocation_pct=80, tiers=TIERS, is_active=True)
    assert rule.cycle_base_krw == 8e6  # (9 + 1) × 80%


async def test_update_rule_missing_is_404(mock_db):
    _db_with(mock_db, _settings(), [])
    with pytest.raises(NotFoundError):
        await svc.update_rule(
            mock_db, USER, uuid.uuid4(), index_ticker="QQQ", allocation_pct=50, tiers=TIERS, is_active=True
        )


async def test_delete_rule_missing_is_404(mock_db):
    mock_db.scalar = AsyncMock(return_value=None)
    with pytest.raises(NotFoundError):
        await svc.delete_rule(mock_db, USER, uuid.uuid4())


async def test_summarize_user_resets_recovered_and_flags_tactical_hold(mock_db):
    rule = _rule("QQQ", 50, completed=[{"tier": 0, "amount_krw": 1}], cycle_base_krw=1e7)
    spy = _rule("SPY", 50)
    with (
        patch.object(svc, "get_settings", AsyncMock(return_value=_settings(notify_mode="MONTHLY_DAY", notify_day=25))),
        patch.object(svc, "list_rules", AsyncMock(return_value=[rule, spy])),
        patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -1.0, "SPY": -12.0})),
        patch.object(svc, "dca_held_portfolios", AsyncMock(return_value=["나스닥 적립"])),
    ):
        out = await svc.summarize_user(mock_db, None, USER, with_etfs=False, today=date(2026, 11, 23))
    assert rule.completed == []
    mock_db.commit.assert_awaited()
    assert out.next_notify_date == date(2026, 11, 25)
    assert out.due_amount_krw == 1_000_000  # QQQ 회복으로 초기화 → SPY 몫 1,000만 × 50% × 20%
    assert out.dca_held_portfolios == ["나스닥 적립"]


@pytest.mark.parametrize("dd", [-2.5, -1.9])
async def test_summarize_user_keeps_shallow_tier_cycle_near_threshold(mock_db, dd):
    """첫 구간 2%: 도달 중(−2.5%)이거나 살짝 반등(−1.9%)해도 기록을 지우지 않는다 — 지우면 다음 날 다시
    떨어질 때 같은 구간을 또 알리고 이미 산 여윳돈으로 다시 사라고 권한다."""
    shallow = [{"drawdown_pct": 2.0, "ratio_pct": 50.0}, {"drawdown_pct": 10.0, "ratio_pct": 50.0}]
    done = [{"tier": 0, "amount_krw": 1e6}]
    rule = _rule("QQQ", 100, tiers=shallow, notified_tiers=[0], completed=done)
    with (
        patch.object(svc, "get_settings", AsyncMock(return_value=_settings())),
        patch.object(svc, "list_rules", AsyncMock(return_value=[rule])),
        patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": dd})),
        patch.object(svc, "dca_held_portfolios", AsyncMock(return_value=[])),
    ):
        await svc.summarize_user(mock_db, None, USER, with_etfs=False, today=date(2026, 11, 23))
    assert rule.notified_tiers == [0]
    assert rule.completed == done
    mock_db.commit.assert_not_awaited()


async def test_summarize_user_reports_index_drawdowns_without_rules(mock_db):
    """규칙이 없는 지수 카드도 낙폭을 보여주도록 조회 경로(with_etfs)에선 규칙 없이도 낙폭을 싣는다."""
    with (
        patch.object(svc, "get_settings", AsyncMock(return_value=_settings())),
        patch.object(svc, "list_rules", AsyncMock(return_value=[])),
        patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -7.0, "SPY": -4.0})) as dd,
    ):
        out = await svc.summarize_user(mock_db, None, USER, with_etfs=True)
        assert out.index_drawdowns == {"QQQ": -7.0, "SPY": -4.0}
        # 알림 잡·홈 할 일 경로(with_etfs=False)는 규칙이 없으면 시세를 보지 않는다
        await svc.summarize_user(mock_db, None, USER, with_etfs=False)
    assert dd.await_count == 1


async def test_dca_held_portfolios_uses_tactical_gate(mock_db):
    held = SimpleNamespace(portfolio_id=uuid.uuid4())
    ok = SimpleNamespace(portfolio_id=uuid.uuid4())
    result = MagicMock()
    result.all.return_value = [(held, "방어"), (ok, "공격")]
    mock_db.execute = AsyncMock(return_value=result)
    regimes = {held.portfolio_id: "RISK_OFF", ok.portfolio_id: "RISK_ON"}
    with patch(
        "app.services.rebalancing.order_builder.tactical_regime_for_gate",
        AsyncMock(side_effect=lambda alert, db: regimes[alert.portfolio_id]),
    ):
        assert await svc.dca_held_portfolios(mock_db, USER) == ["방어"]


async def test_index_drawdowns_handles_failure():
    with patch(
        "app.services.market_signal.technical_signal_service.get_technical_signals",
        AsyncMock(side_effect=RuntimeError("down")),
    ):
        assert await svc.index_drawdowns(None) == {"QQQ": None, "SPY": None}


async def test_index_drawdowns_reads_snapshot():
    with patch(
        "app.services.market_signal.technical_signal_service.get_technical_signals",
        AsyncMock(return_value={"QQQ": {"drawdown_pct": -12.5}, "SPY": {"drawdown_pct": None}}),
    ):
        assert await svc.index_drawdowns(None) == {"QQQ": -12.5, "SPY": None}


# ── API ─────────────────────────────────────────────────────


@pytest.fixture
def client():
    from tests.api_helpers import make_mock_db, make_user, setup_app

    app = setup_app(make_user(), make_mock_db())
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "body",
    [
        {"index_ticker": "QQQ", "allocation_pct": 50, "tiers": [TIERS[1], TIERS[0]]},
        {"index_ticker": "QQQ", "allocation_pct": 50, "tiers": [{"drawdown_pct": 10, "ratio_pct": 80}, TIERS[1]]},
        {"index_ticker": "QQQ", "allocation_pct": 0, "tiers": TIERS},
        {"index_ticker": "DIA", "allocation_pct": 50, "tiers": TIERS},
    ],
)
def test_rule_validation_422(client, body):
    assert client.post("/api/v1/invest/dip-buy/rules", json=body).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"reserve_krw": -1},
        {"reserve_krw": 1e6, "notify_mode": "MONTHLY_DAY"},
        {"reserve_krw": 1e6, "notify_mode": "MONTHLY_DAY", "notify_day": 29},
        {"reserve_krw": 1e6, "notify_mode": "WEEKLY"},
    ],
)
def test_settings_validation_422(client, body):
    assert client.put("/api/v1/invest/dip-buy/settings", json=body).status_code == 422


def test_rule_routes_call_service(client):
    rule_id = uuid.uuid4()
    with (
        patch.object(svc, "create_rule", AsyncMock()) as create,
        patch.object(svc, "update_rule", AsyncMock()) as update,
        patch.object(svc, "delete_rule", AsyncMock()) as delete,
        patch.object(svc, "mark_completed", AsyncMock()) as complete,
        patch.object(svc, "upsert_settings", AsyncMock()) as upsert,
    ):
        body = {"index_ticker": "SPY", "allocation_pct": 40, "tiers": TIERS}
        assert client.post("/api/v1/invest/dip-buy/rules", json=body).status_code == 204
        assert client.put(f"/api/v1/invest/dip-buy/rules/{rule_id}", json=body).status_code == 204
        assert client.post(f"/api/v1/invest/dip-buy/rules/{rule_id}/complete", json={}).status_code == 204
        assert client.delete(f"/api/v1/invest/dip-buy/rules/{rule_id}").status_code == 204
        settings_body = {"reserve_krw": 1e6, "notify_mode": "MONTHLY_DAY", "notify_day": 25}
        assert client.put("/api/v1/invest/dip-buy/settings", json=settings_body).status_code == 204
    assert create.await_args.kwargs["allocation_pct"] == 40
    assert create.await_args.kwargs["shrink_others"] is False
    assert update.await_args.args[2] == rule_id
    assert complete.await_args.args[3] == rule_id
    assert delete.await_args.args[2] == rule_id
    assert upsert.await_args.kwargs["notify_day"] == 25


def test_get_status_serializes_summary(client):
    rule = _rule("QQQ", 60)
    summary = svc.UserDipBuySummary(
        settings=_settings(),
        rules=svc.summarize_rules(_settings(), [rule], {"QQQ": -12.0}),
        next_notify_date=None,
        dca_held_portfolios=["나스닥 적립"],
        has_candidates=True,
        index_drawdowns={"QQQ": -12.0, "SPY": -8.5},
    )
    summary.rules[0].etfs = [
        svc.EtfOption("QQQ", "Invesco QQQ", "NASDAQ", 750_000, 1, 750_000, 500.0, 500.0, [767_000.0], [511.33])
    ]
    with patch.object(svc, "summarize_user", AsyncMock(return_value=summary)):
        resp = client.get("/api/v1/invest/dip-buy")
    assert resp.status_code == 200
    data = resp.json()
    assert data["settings"]["notify_mode"] == "ON_REACH"
    assert data["due_amount_krw"] == 1_200_000
    assert data["dca_held_portfolios"] == ["나스닥 적립"]
    assert data["index_drawdowns"] == {"QQQ": -12.0, "SPY": -8.5}
    row = data["rules"][0]
    assert row["allocation_pct"] == 60
    assert row["base_krw"] == 6_000_000
    assert [t["state"] for t in row["tiers"]] == ["DUE", "WAITING", "WAITING"]
    assert row["reset_drawdown_pct"] == 3.0  # 첫 구간 10% → 기본 기준
    assert row["etfs"][0]["amount_usd"] == 500.0
    assert row["etfs"][0]["price_krw"] == 750_000
    assert row["etfs"][0]["price_usd"] == 500.0
    assert row["etfs"][0]["tier_price_krw"] == [767_000.0]
    assert row["etfs"][0]["tier_price_usd"] == [511.33]


def test_get_status_without_settings(client):
    empty = svc.UserDipBuySummary(settings=None, rules=[], next_notify_date=None)
    with patch.object(svc, "summarize_user", AsyncMock(return_value=empty)):
        data = client.get("/api/v1/invest/dip-buy").json()
    assert data["settings"] is None
    assert data["rules"] == []


# ── 알림 잡 ─────────────────────────────────────────────────


def _user_summary(*, mode="MONTHLY_DAY", run=date(2026, 11, 25), dd=-12.0, notified=()):
    settings = _settings(notify_mode=mode, notify_day=run.day if mode == "MONTHLY_DAY" else None)
    rule = _rule(notified_tiers=list(notified))
    return svc.UserDipBuySummary(
        settings=settings,
        rules=svc.summarize_rules(settings, [rule], {"QQQ": dd}),
        next_notify_date=run if mode == "MONTHLY_DAY" else None,
    )


@pytest.mark.parametrize(
    ("run", "dd", "expected"),
    [
        (date(2026, 11, 24), -12.0, True),
        (date(2026, 11, 26), -12.0, True),
        (date(2026, 11, 27), -12.0, False),
        (date(2026, 11, 24), -5.0, False),
    ],
)
def test_pre_notice_window(run, dd, expected):
    assert job.pre_notice_target(_user_summary(run=run, dd=dd), date(2026, 11, 23)) is expected


async def _run_notify(
    slot, summary, durable=None, *, today=date(2026, 11, 23), sent=True, release=None, claimed_elsewhere=()
):
    send = AsyncMock(return_value=sent)
    store = durable or {}
    taken = set(store) | set(claimed_elsewhere)
    db = MagicMock()
    db.rollback = AsyncMock()
    with (
        patch.object(job, "today_kst", return_value=today),
        patch.object(job, "summarize_user", AsyncMock(return_value=summary)),
        patch.object(job, "load_goal_candidates", AsyncMock(return_value=[])),
        patch.object(job, "attach_etfs", AsyncMock()) as attach,
        patch.object(job, "get_durable", AsyncMock(side_effect=lambda db, key: store.get(key))),
        patch.object(job, "claim_durable", AsyncMock(side_effect=lambda db, key, ttl: key not in taken)),
        patch.object(job, "delete_durable", release or AsyncMock()),
        patch.object(job, "_send", send),
    ):
        await job._notify_user(db, None, USER, slot)
    return send, attach


async def test_monthly_pre_notice_sends_with_etfs():
    send, attach = await _run_notify("PRE", _user_summary(run=date(2026, 11, 25)))
    attach.assert_awaited_once()
    assert send.await_args.args[3] == "PRE"


async def test_monthly_day_notice_sends_confirmed_amount():
    send, _ = await _run_notify("DAY", _user_summary(run=date(2026, 11, 23)))
    assert send.await_args.args[3] == "DAY"


async def test_monthly_day_notice_cancels_when_recovered_after_pre_notice():
    s = _user_summary(run=date(2026, 11, 23), dd=-2.0)
    send, attach = await _run_notify("DAY", s, {job.dedup_key(USER, date(2026, 11, 23), "PRE"): "1"})
    assert send.await_args.args[3] == "CANCELLED"
    attach.assert_not_awaited()


async def test_monthly_day_notice_no_cancel_when_already_bought():
    """사전 안내 뒤 "추매했어요"로 금액이 0이 된 경우 — 지수는 회복하지 않았으니 취소 안내를 보내지 않는다."""
    settings = _settings(notify_mode="MONTHLY_DAY", notify_day=23)
    rule = _rule(completed=[{"tier": 0, "amount_krw": 2_000_000}], cycle_base_krw=1e7)
    s = svc.UserDipBuySummary(
        settings=settings,
        rules=svc.summarize_rules(settings, [rule], {"QQQ": -15.0}),
        next_notify_date=date(2026, 11, 23),
    )
    assert s.due_amount_krw == 0
    send, _ = await _run_notify("DAY", s, {job.dedup_key(USER, date(2026, 11, 23), "PRE"): "1"})
    send.assert_not_awaited()


def test_etf_push_text_zero_shares_shows_one_share_price():
    assert job.etf_push_text(svc.EtfOption("QQQ", "Invesco QQQ", "NASDAQ", 870_000, 0, 0)) == (
        "Invesco QQQ 1주 약 870,000원(금액 부족)"
    )
    assert job.etf_push_text(svc.EtfOption("QQQ", "Invesco QQQ", "NASDAQ", 870_000, 2, 1_740_000)) == (
        "Invesco QQQ 2주"
    )


async def test_monthly_day_notice_silent_when_no_amount_and_no_pre_notice():
    send, _ = await _run_notify("DAY", _user_summary(run=date(2026, 11, 23), dd=-2.0))
    send.assert_not_awaited()


async def test_monthly_notice_dedup():
    s = _user_summary(run=date(2026, 11, 25))
    send, _ = await _run_notify("PRE", s, {job.dedup_key(USER, date(2026, 11, 25), "PRE"): "1"})
    send.assert_not_awaited()


async def test_on_reach_sends_new_tiers_once_and_marks_notified():
    s = _user_summary(mode="ON_REACH", dd=-21.0, notified=[0])
    send, attach = await _run_notify("DAY", s)
    assert send.await_args.args[3] == "REACHED"
    attach.assert_awaited_once()
    await send.await_args.args[6]()  # after_sent
    assert s.rules[0].rule.notified_tiers == [0, 1]


async def test_monthly_day_notice_catches_up_after_missed_morning():
    """plans/163 A3 — 알림일(11/23) 아침에 서버가 잠들어 있었으면 이틀 뒤 깨어나도 당일 안내를 보낸다."""
    s = _user_summary(run=date(2026, 11, 23))
    s.next_notify_date = date(2026, 12, 23)  # 알림일이 지나 요약은 다음 달을 가리킨다
    send, _ = await _run_notify("DAY", s, today=date(2026, 11, 25))
    assert send.await_args.args[3] == "DAY"
    assert send.await_args.args[5] == date(2026, 11, 23)


async def test_monthly_day_notice_not_caught_up_after_window():
    s = _user_summary(run=date(2026, 11, 23))
    s.next_notify_date = date(2026, 12, 23)
    send, _ = await _run_notify("DAY", s, today=date(2026, 11, 27))  # 4일 지남
    send.assert_not_awaited()


async def test_claim_held_by_other_runner_skips():
    """Render와 Actions 백업이 함께 돌아도 한 번만 — 먼저 선점한 쪽만 보낸다."""
    key = job.dedup_key(USER, date(2026, 11, 23), "DAY")
    # 조회 시점엔 비어 있었지만(get_durable None) 그 사이 다른 실행이 선점했다
    send, _ = await _run_notify("DAY", _user_summary(run=date(2026, 11, 23)), claimed_elsewhere={key})
    send.assert_not_awaited()


async def test_send_failure_releases_claim():
    release = AsyncMock()
    send, _ = await _run_notify("DAY", _user_summary(run=date(2026, 11, 23)), sent=False, release=release)
    send.assert_awaited_once()
    release.assert_awaited_once()
    assert release.await_args.args[1] == job.dedup_key(USER, date(2026, 11, 23), "DAY")


async def test_on_reach_claims_per_day_and_tiers():
    s = _user_summary(mode="ON_REACH", dd=-21.0, notified=[0])
    key = job.reached_key(USER, date(2026, 11, 23), [r for r in s.due_rules if r.new_due_tiers])
    send, _ = await _run_notify("DAY", s, claimed_elsewhere={key})
    send.assert_not_awaited()


def test_day_slot_run_date_window():
    assert job.day_slot_run_date(23, date(2026, 11, 23)) == date(2026, 11, 23)
    assert job.day_slot_run_date(23, date(2026, 11, 26)) == date(2026, 11, 23)
    assert job.day_slot_run_date(23, date(2026, 11, 27)) is None
    assert job.day_slot_run_date(25, date(2026, 11, 23)) is None


@pytest.mark.parametrize(("hour", "runs"), [(7, False), (8, True), (21, True), (22, False)])
async def test_day_notice_only_in_daytime(hour, runs):
    from datetime import datetime

    from app.utils.kst import KST

    with (
        patch("app.utils.kst.now_kst", return_value=datetime(2026, 11, 23, hour, 10, tzinfo=KST)),
        patch.object(job, "_run", AsyncMock()) as run,
    ):
        await job.run_dip_buy_day_notice()
    assert run.await_count == (1 if runs else 0)


async def test_on_reach_skips_already_notified_and_pre_slot():
    send, _ = await _run_notify("DAY", _user_summary(mode="ON_REACH", dd=-12.0, notified=[0]))
    send.assert_not_awaited()
    send, _ = await _run_notify("PRE", _user_summary(mode="ON_REACH", dd=-21.0))
    send.assert_not_awaited()


async def test_send_dispatches_dual_channel(mock_db):
    s = _user_summary(mode="ON_REACH", dd=-12.0)
    s.dca_held_portfolios = ["나스닥 적립"]
    s.rules[0].etfs = [svc.EtfOption("133690", "TIGER 미국나스닥100", "KOSPI", 130_000, 15, 1_950_000)]
    row = MagicMock()
    row.first.return_value = ("a@b.c", None, "tok")
    mock_db.execute = AsyncMock(return_value=row)
    with patch.object(job, "dispatch_dual_channel_alert", AsyncMock(return_value=True)) as dispatch:
        await job._send(mock_db, USER, s, "REACHED", s.rules, None, AsyncMock())
    kwargs = dispatch.await_args.kwargs
    assert kwargs["alert_type"] == "DCA_DIP_BUY"
    assert "추매 구간 도달 2,000,000원" in kwargs["push_title"]
    assert "TIGER 미국나스닥100 15주" in kwargs["push_body"]
    assert "전술 방어 국면" in kwargs["push_body"]


def test_email_template_phases():
    from app.services.notifications.email_templates import dip_buy_template

    rules = [("나스닥100(QQQ)", -21.4, 5e6, [("QQQ", 6, 4.5e6, 3000.0), ("TIGER 미국나스닥100", 38, 4.94e6, None)])]
    subject, html = dip_buy_template("PRE", "11월 25일(화)", rules, 5e6, ["나스닥 적립"], "L")
    assert "추매 5,000,000원" in subject
    assert "또는 TIGER 미국나스닥100" in html
    assert "$3,000.00" in html
    assert "전술 방어 국면" in html
    subject, _ = dip_buy_template("REACHED", None, rules, 5e6, [], "L")
    assert "나스닥100(QQQ) -21.4%" in subject
    subject, html = dip_buy_template("CANCELLED", "11월 25일(화)", rules, 5e6, [], "L")
    assert "취소" in subject
    assert "추매하지 않아요" in html


@pytest.mark.parametrize(("today", "catchup"), [(date(2026, 11, 23), False), (date(2026, 11, 25), True)])
async def test_send_day_catchup_wording(mock_db, today, catchup):
    """plans/164 B — 알림일이 지난 뒤의 보충 안내는 "오늘 추매"라고 쓰지 않는다."""
    s = _user_summary(run=date(2026, 11, 23))
    row = MagicMock()
    row.first.return_value = ("a@b.c", None, "tok")
    mock_db.execute = AsyncMock(return_value=row)
    with (
        patch.object(job, "today_kst", return_value=today),
        patch.object(job, "dispatch_dual_channel_alert", AsyncMock(return_value=True)) as dispatch,
        patch.object(job, "send_dip_buy_email", AsyncMock(return_value=True)) as email,
    ):
        await job._send(mock_db, USER, s, "DAY", s.due_rules, date(2026, 11, 23), None)
        await dispatch.await_args.kwargs["send_email"]()
    title = dispatch.await_args.kwargs["push_title"]
    assert title.startswith("11월 23일(월) 추매일 지남") is catchup
    assert title.startswith("오늘 추매") is (not catchup)
    assert email.await_args.kwargs["is_catchup"] is catchup


def test_email_template_day_catchup():
    from app.services.notifications.email_templates import dip_buy_template

    rules = [("나스닥100(QQQ)", -21.4, 5e6, [("QQQ", 6, 4.5e6, 3000.0)])]
    _, html = dip_buy_template("DAY", "11월 23일(월)", rules, 5e6, [], "L")
    assert "오늘 추매할 금액" in html
    _, html = dip_buy_template("DAY", "11월 23일(월)", rules, 5e6, [], "L", is_catchup=True)
    assert "오늘" not in html
    assert "알림일이 지났어요" in html


def test_email_template_zero_shares_row():
    from app.services.notifications.email_templates import dip_buy_template

    rules = [("나스닥100(QQQ)", -11.0, 500_000.0, [("Invesco QQQ", 0.0, 0.0, None)])]
    _, html = dip_buy_template("DAY", "11월 25일(화)", rules, 5e6, [], "L")
    assert "0주" not in html
    assert "1주 값에 못 미쳐요" in html
