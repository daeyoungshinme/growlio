"""rebalancing_auto_execution Job 단위 테스트 — AUTO 모드 대기 플랜 생성 검증.

실제 주문 실행(매수 대기/매도 승인)은 rebalancing_plan_service.py가 전담하므로 여기서는
"플랜을 생성했는지/이메일·이력을 남겼는지"만 검증한다. 실행 자체는 test_rebalancing_plan_service.py 참고.
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

# ── 공통 헬퍼 ────────────────────────────────────────────────


def _make_mock_db():
    mock_db = MagicMock()
    mock_db.__aenter__ = AsyncMock(return_value=mock_db)
    mock_db.__aexit__ = AsyncMock(return_value=False)
    execute_result = MagicMock()
    execute_result.all.return_value = []
    mock_db.execute = AsyncMock(return_value=execute_result)
    mock_db.scalar = AsyncMock(return_value=None)
    # get_confirmed_composite_level()의 durable_state 조회(db.get) 기본값 — 저장된 confirmed level
    # 없음(최초 실행)으로 취급, raw level을 그대로 confirmed로 부트스트랩한다.
    mock_db.get = AsyncMock(return_value=None)
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()
    mock_db.rollback = AsyncMock()
    return mock_db


def _make_lock_cm(acquired: bool):
    lock_cm = MagicMock()
    lock_cm.__aenter__ = AsyncMock(return_value=acquired)
    lock_cm.__aexit__ = AsyncMock(return_value=False)
    return lock_cm


def _make_alert(**kwargs) -> SimpleNamespace:
    defaults = {
        "id": uuid4(),
        "user_id": uuid4(),
        "account_id": None,
        "auto_execution_time": None,
        "market_condition_mode": "DISABLED",
        "threshold_pct": 5.0,
        "buy_wait_minutes": 10,
        "last_triggered_at": None,
        "mode": "AUTO",
        "is_active": True,
        # 모델 기본값(DAILY/DRIFT_ONLY) — DAILY면 is_auto_schedule_day가 항상 True라 기존 테스트 의미 불변
        "schedule_type": "DAILY",
        "schedule_day_of_week": None,
        "schedule_day_of_month": None,
        "trigger_condition": "DRIFT_ONLY",
        # 나머지 RebalancingAlert 컬럼 기본값 — 서비스가 getattr 기본값 없이 직접 읽는다(plans/79 A4)
        "strategy": "BUY_ONLY",
        "order_type": "MARKET",
        "notify_time": "08:30",
        "tax_impact_gate_mode": "DISABLED",
        "max_tax_impact_krw": None,
        "dca_allocation_mode": "TARGET",
        "trade_to_band": False,
        "min_trade_krw": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


@pytest.fixture(autouse=True)
def _portfolio_market_open():
    """시각 미지정 알림의 시장 개장 판정은 test_rebalancing_order_safety.py에서 따로 검증한다."""
    with patch("app.jobs.rebalancing_auto_execution._any_portfolio_market_open", return_value=True):
        yield


def _make_portfolio(**kwargs) -> SimpleNamespace:
    defaults = {"id": uuid4(), "name": "Test Portfolio", "account_ids": None, "linked_accounts": [], "items": []}
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _make_plan(*, buy_count: int = 1, sell_count: int = 0, account_id=None, market="KR") -> SimpleNamespace:
    legs = []
    if buy_count:
        legs.append(
            SimpleNamespace(
                side="BUY",
                market=market,
                items=[SimpleNamespace(ticker="005930")] * buy_count,
                deadline_at="2026-01-01T00:00:00+00:00",
            )
        )
    if sell_count:
        legs.append(
            SimpleNamespace(
                side="SELL",
                market=market,
                items=[SimpleNamespace(ticker="000660")] * sell_count,
                deadline_at="2026-01-01T06:30:00+00:00",
            )
        )
    return SimpleNamespace(id=uuid4(), account_id=account_id, legs=legs, created_at="2026-01-01T00:00:00+00:00")


def _rows_loader(all_rows):
    """`_load_auto_alert_rows` 대역 — 실패 후 재조회는 남은 id만 돌려준다(실제 쿼리의 IN 필터와 같게)."""

    async def _load(_db, alert_ids=None):
        if alert_ids is None:
            return list(all_rows)
        return [row for row in all_rows if row[0].id in alert_ids]

    return _load


# ── run_rebalancing_auto_execution ───────────────────────────


class TestRunRebalancingAutoExecution:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(("kr", "us", "dca_only"), [(False, False, True), (False, True, False)])
    async def test_both_markets_closed_evaluates_dca_only(self, kr, us, dca_only):
        """plans/169 A — 두 시장이 닫힌 tick은 정액 적립만 본다(미국 휴장일 저녁 적립이 그달 통째로 빠지던 버그)."""
        with (
            patch("app.jobs.rebalancing_auto_execution.is_korean_market_open", return_value=kr),
            patch("app.jobs.rebalancing_auto_execution.is_us_market_open", return_value=us),
            patch("app.jobs.rebalancing_auto_execution.get_cache_store", new=AsyncMock(return_value=MagicMock())),
            patch("app.jobs.rebalancing_auto_execution.inproc_lock", return_value=_make_lock_cm(True)),
            patch("app.jobs.rebalancing_auto_execution._run_auto_execution", new=AsyncMock()) as mock_run,
        ):
            from app.jobs.rebalancing_auto_execution import run_rebalancing_auto_execution

            await run_rebalancing_auto_execution()

        mock_run.assert_awaited_once_with(dca_only=dca_only)

    @pytest.mark.asyncio
    async def test_lock_not_acquired_skips_auto_execution(self):
        mock_cache = MagicMock()

        with (
            patch("app.jobs.rebalancing_auto_execution.is_korean_market_open", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.get_cache_store", new=AsyncMock(return_value=mock_cache)),
            patch("app.jobs.rebalancing_auto_execution.inproc_lock", return_value=_make_lock_cm(False)),
            patch("app.jobs.rebalancing_auto_execution._run_auto_execution", new=AsyncMock()) as mock_run,
        ):
            from app.jobs.rebalancing_auto_execution import run_rebalancing_auto_execution

            await run_rebalancing_auto_execution()

        mock_run.assert_not_called()

    @pytest.mark.asyncio
    async def test_dispatches_when_market_open_and_lock_acquired(self):
        mock_cache = MagicMock()

        with (
            patch("app.jobs.rebalancing_auto_execution.is_korean_market_open", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.get_cache_store", new=AsyncMock(return_value=mock_cache)),
            patch("app.jobs.rebalancing_auto_execution.inproc_lock", return_value=_make_lock_cm(True)),
            patch("app.jobs.rebalancing_auto_execution._run_auto_execution", new=AsyncMock()) as mock_run,
        ):
            from app.jobs.rebalancing_auto_execution import run_rebalancing_auto_execution

            await run_rebalancing_auto_execution()

        mock_run.assert_called_once()


# ── _run_auto_execution ──────────────────────────────────────


@contextmanager
def _patch_common(mock_db, composite_level="GREEN"):
    """공통 patch 세트 — get_cache_store/AsyncSessionLocal/market_signal/이메일·푸시·이력 저장."""
    with ExitStack() as stack:
        stack.enter_context(
            patch("app.jobs.rebalancing_auto_execution.get_cache_store", new=AsyncMock(return_value=MagicMock()))
        )
        stack.enter_context(patch("app.jobs.rebalancing_auto_execution.AsyncSessionLocal", return_value=mock_db))
        stack.enter_context(
            patch(
                "app.services.market_signal.market_signal_service.get_market_signal",
                new=AsyncMock(return_value={"composite_level": composite_level}),
            )
        )
        stack.enter_context(
            patch("app.services.notifications.push_service.send_push_to_user", new=AsyncMock(return_value=True))
        )
        stack.enter_context(patch("app.services.rebalancing.plan_notifications.save_alert_history", new=AsyncMock()))
        stack.enter_context(
            patch("app.services.notifications.email_service.send_rebalancing_plan_pending_email", new=AsyncMock())
        )
        yield


class TestRunAutoExecution:
    @pytest.mark.asyncio
    async def test_no_active_alerts_skips_generation(self):
        mock_db = _make_mock_db()

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()

    @pytest.mark.asyncio
    async def test_market_signal_failure_defaults_to_green_and_continues(self):
        mock_db = _make_mock_db()
        alert = _make_alert()
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            patch("app.jobs.rebalancing_auto_execution.get_cache_store", new=AsyncMock(return_value=MagicMock())),
            patch("app.jobs.rebalancing_auto_execution.AsyncSessionLocal", return_value=mock_db),
            patch(
                "app.services.market_signal.market_signal_service.get_market_signal",
                new=AsyncMock(side_effect=RuntimeError("timeout")),
            ),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert",
                new=AsyncMock(return_value=(_make_plan(), [("KR", "buy-token")], [])),
            ) as mock_gen,
            patch("app.services.rebalancing.plan_notifications.save_alert_history", new=AsyncMock()),
            patch("app.services.notifications.email_service.send_rebalancing_plan_pending_email", new=AsyncMock()),
            patch("app.services.notifications.push_service.send_push_to_user", new=AsyncMock(return_value=True)),
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_called_once()

    @pytest.mark.asyncio
    async def test_execution_time_mismatch_skips_alert(self):
        mock_db = _make_mock_db()
        alert = _make_alert(auto_execution_time="09:30")
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=False),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("trigger_condition", ["SCHEDULE_ONLY", "DRIFT_ONLY"])
    async def test_non_schedule_day_skips_scheduled_alert(self, trigger_condition):
        """AUTO도 스케줄을 지킨다 — 매월 25일 정기 적립식 자동매수가 다른 거래일에 실행되던 버그 회귀 방지."""
        mock_db = _make_mock_db()
        alert = _make_alert(schedule_type="MONTHLY", schedule_day_of_month=25, trigger_condition=trigger_condition)
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch("app.jobs.rebalancing_auto_execution.is_auto_schedule_day", return_value=False),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()

    @pytest.mark.asyncio
    async def test_both_trigger_checks_drift_every_day(self):
        """BOTH는 스케줄일과 무관하게 매일 드리프트를 확인한다(NOTIFY 경로와 동일 규칙)."""
        mock_db = _make_mock_db()
        alert = _make_alert(schedule_type="MONTHLY", schedule_day_of_month=25, trigger_condition="BOTH")
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch("app.jobs.rebalancing_auto_execution.is_auto_schedule_day", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock(return_value=None)
            ) as mock_gen,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_called_once()

    @pytest.mark.asyncio
    async def test_already_fired_today_skips_alert(self):
        mock_db = _make_mock_db()
        alert = _make_alert()
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()

    @pytest.mark.asyncio
    async def test_pending_plan_already_exists_skips_alert(self):
        """대기 중인 leg가 있으면(취소/승인 대기) 5분 잡이 재발동해도 중복 플랜을 만들지 않는다."""
        mock_db = _make_mock_db()
        alert = _make_alert()
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(side_effect=lambda alert_ids, db: set(alert_ids)),
            ),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()

    @pytest.mark.asyncio
    async def test_pending_plan_check_is_batched_and_skips_only_pending_alert(self):
        """N개 알림 중 일부만 pending이면 그 알림만 스킵하고, pending 조회는 alert마다가
        아니라 루프 전체에 대해 단 한 번만 이뤄진다(N+1 회귀 방지)."""
        mock_db = _make_mock_db()
        pending_alert = _make_alert()
        clear_alert = _make_alert()
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [
            (pending_alert, portfolio, "u@test.com", None, None),
            (clear_alert, portfolio, "u@test.com", None, None),
        ]
        mock_db.execute = AsyncMock(return_value=execute_result)

        pending_check = AsyncMock(return_value={pending_alert.id})

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch("app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan", new=pending_check),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert",
                new=AsyncMock(return_value=(_make_plan(), [("KR", "buy-token")], [])),
            ) as mock_gen,
            patch("app.services.rebalancing.plan_notifications.save_alert_history", new=AsyncMock()),
            patch("app.services.notifications.email_service.send_rebalancing_plan_pending_email", new=AsyncMock()),
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        pending_check.assert_awaited_once()
        awaited_alert_ids = pending_check.await_args.args[0]
        assert set(awaited_alert_ids) == {pending_alert.id, clear_alert.id}
        mock_gen.assert_awaited_once()
        assert mock_gen.await_args.args[0] is clear_alert

    @pytest.mark.asyncio
    async def test_tax_gate_blocked_notifies_instead_of_crashing(self):
        """build_pending_plan_for_alert()가 TaxGateBlocked를 반환하면 3-tuple로 언패킹하지 않고
        notify_tax_gate_blocked()를 호출한 뒤 다음 alert로 넘어가야 한다."""
        from app.services.rebalancing.plan_service import TaxGateBlocked

        mock_db = _make_mock_db()
        alert = _make_alert(tax_impact_gate_mode="ENABLED", max_tax_impact_krw=100_000.0)
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        blocked = TaxGateBlocked(estimated_tax_krw=200_000.0, max_tax_impact_krw=100_000.0)

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert",
                new=AsyncMock(return_value=blocked),
            ) as mock_gen,
            patch("app.jobs.rebalancing_auto_execution.notify_tax_gate_blocked", new=AsyncMock()) as mock_notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()  # TaxGateBlocked를 (plan, buy, sell)로 언패킹하면 여기서 예외 발생

        mock_gen.assert_called_once()
        mock_notify.assert_called_once()
        assert mock_notify.call_args.args[0] is alert
        assert mock_notify.call_args.args[1] is portfolio
        assert mock_notify.call_args.args[2] is blocked

    @pytest.mark.asyncio
    async def test_daily_value_cap_blocked_notifies_instead_of_crashing(self):
        """build_pending_plan_for_alert()가 DailyValueCapBlocked를 반환하면 3-tuple로 언패킹하지 않고
        notify_daily_value_cap_blocked()를 호출한 뒤 다음 alert로 넘어가야 한다."""
        from app.services.rebalancing.plan_service import DailyValueCapBlocked

        mock_db = _make_mock_db()
        alert = _make_alert()
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        blocked = DailyValueCapBlocked(
            today_total_krw=5_000_000.0, attempted_value_krw=6_000_000.0, cap_krw=10_000_000.0
        )

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert",
                new=AsyncMock(return_value=blocked),
            ) as mock_gen,
            patch("app.jobs.rebalancing_auto_execution.notify_daily_value_cap_blocked", new=AsyncMock()) as mock_notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()  # DailyValueCapBlocked를 (plan, buy, sell)로 언패킹하면 여기서 예외 발생

        mock_gen.assert_called_once()
        mock_notify.assert_called_once()
        assert mock_notify.call_args.args[0] is alert
        assert mock_notify.call_args.args[1] is portfolio
        assert mock_notify.call_args.args[2] is blocked

    @pytest.mark.asyncio
    async def test_plan_generation_in_progress_skips_silently_and_continues(self):
        """build_pending_plan_for_alert()가 PlanGenerationInProgress를 반환하면(수동 "지금 실행"과
        거의 동시에 겹친 락 경합) 알림 없이 조용히 다음 alert로 넘어가야 한다 — 다음 5분 tick에
        자연히 재시도되므로 사용자에게 알릴 내용이 없다."""
        from app.services.rebalancing.plan_service import PlanGenerationInProgress

        mock_db = _make_mock_db()
        alert = _make_alert()
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert",
                new=AsyncMock(return_value=PlanGenerationInProgress()),
            ) as mock_gen,
            patch("app.jobs.rebalancing_auto_execution.notify_plan_generated", new=AsyncMock()) as mock_notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_called_once()
        mock_notify.assert_not_called()

    @pytest.mark.asyncio
    async def test_market_signal_blocked_notifies_with_gate_context(self):
        """시장신호 게이트로 차단되면 build_pending_plan_for_alert()를 아예 호출하지 않고
        notify_market_signal_gate_blocked()에 등급·게이트 모드·데이터 신선도를 실어 전달해야 한다."""
        from app.services.rebalancing.plan_service import MarketSignalGateBlocked

        mock_db = _make_mock_db()
        alert = _make_alert(market_condition_mode="STRICT")
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db, composite_level="RED"),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
            patch(
                "app.jobs.rebalancing_auto_execution.notify_market_signal_gate_blocked", new=AsyncMock()
            ) as mock_notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()
        mock_notify.assert_called_once()
        assert mock_notify.call_args.args[0] is alert
        assert mock_notify.call_args.args[1] is portfolio
        blocked = mock_notify.call_args.args[2]
        assert isinstance(blocked, MarketSignalGateBlocked)
        assert blocked.composite_level == "RED"
        assert blocked.market_condition_mode == "STRICT"

    @pytest.mark.asyncio
    async def test_cautious_mode_with_red_signal_blocks_execution(self):
        mock_db = _make_mock_db()
        alert = _make_alert(market_condition_mode="CAUTIOUS")
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db, composite_level="RED"),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
            patch(
                "app.jobs.rebalancing_auto_execution.notify_market_signal_gate_blocked", new=AsyncMock()
            ) as mock_notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()
        mock_notify.assert_called_once()

    @pytest.mark.asyncio
    async def test_strict_mode_with_yellow_signal_blocks_execution(self):
        mock_db = _make_mock_db()
        alert = _make_alert(market_condition_mode="STRICT")
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db, composite_level="YELLOW"),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
            patch(
                "app.jobs.rebalancing_auto_execution.notify_market_signal_gate_blocked", new=AsyncMock()
            ) as mock_notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()
        mock_notify.assert_called_once()

    @pytest.mark.asyncio
    async def test_stale_data_freshness_blocks_cautious_execution(self):
        """시장 신호를 신뢰할 수 없는 상태(STALE)면 composite_level이 GREEN이어도 CAUTIOUS는 차단한다.

        회귀 테스트 — FRED_API_KEY 미설정 등으로 대부분 신호가 조회 실패해도 과거에는
        GREEN으로 오판되어 CAUTIOUS 게이트를 통과했다."""
        mock_db = _make_mock_db()
        alert = _make_alert(market_condition_mode="CAUTIOUS")
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            patch("app.jobs.rebalancing_auto_execution.get_cache_store", new=AsyncMock(return_value=MagicMock())),
            patch("app.jobs.rebalancing_auto_execution.AsyncSessionLocal", return_value=mock_db),
            patch(
                "app.services.market_signal.market_signal_service.get_market_signal",
                new=AsyncMock(return_value={"composite_level": "GREEN", "data_freshness": "STALE"}),
            ),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch("app.services.notifications.push_service.send_push_to_user", new=AsyncMock(return_value=True)),
            patch("app.services.rebalancing.plan_notifications.save_alert_history", new=AsyncMock()),
            patch("app.services.notifications.email_service.send_rebalancing_plan_pending_email", new=AsyncMock()),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
            patch(
                "app.jobs.rebalancing_auto_execution.notify_market_signal_gate_blocked", new=AsyncMock()
            ) as mock_notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()
        mock_notify.assert_called_once()

    @pytest.mark.asyncio
    async def test_market_signal_exception_blocks_cautious_execution(self):
        """market_signal 조회 자체가 예외를 던지면 STALE로 폴백해 CAUTIOUS/STRICT를 보수적으로 차단한다."""
        mock_db = _make_mock_db()
        alert = _make_alert(market_condition_mode="CAUTIOUS")
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            patch("app.jobs.rebalancing_auto_execution.get_cache_store", new=AsyncMock(return_value=MagicMock())),
            patch("app.jobs.rebalancing_auto_execution.AsyncSessionLocal", return_value=mock_db),
            patch(
                "app.services.market_signal.market_signal_service.get_market_signal",
                new=AsyncMock(side_effect=RuntimeError("timeout")),
            ),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch("app.services.notifications.push_service.send_push_to_user", new=AsyncMock(return_value=True)),
            patch("app.services.rebalancing.plan_notifications.save_alert_history", new=AsyncMock()),
            patch("app.services.notifications.email_service.send_rebalancing_plan_pending_email", new=AsyncMock()),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_gen,
            patch(
                "app.jobs.rebalancing_auto_execution.notify_market_signal_gate_blocked", new=AsyncMock()
            ) as mock_notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_gen.assert_not_called()
        mock_notify.assert_called_once()

    @pytest.mark.asyncio
    async def test_generates_plan_and_saves_history_when_drifting(self):
        mock_db = _make_mock_db()
        alert = _make_alert()
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)
        mock_db.scalar = AsyncMock(return_value="계좌명")

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert",
                new=AsyncMock(return_value=(_make_plan(), [("KR", "buy-token")], [])),
            ),
            patch("app.services.rebalancing.plan_notifications.save_alert_history", new=AsyncMock()) as mock_save,
            patch(
                "app.services.notifications.email_service.send_rebalancing_plan_pending_email", new=AsyncMock()
            ) as mock_email,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_save.assert_called_once()
        mock_email.assert_called_once()

    @pytest.mark.asyncio
    async def test_continues_loop_after_alert_returns_none(self):
        mock_db = _make_mock_db()
        alert1 = _make_alert()
        alert2 = _make_alert()
        portfolio = _make_portfolio()

        execute_result = MagicMock()
        execute_result.all.return_value = [
            (alert1, portfolio, "u1@test.com", None, None),
            (alert2, portfolio, "u2@test.com", None, None),
        ]
        mock_db.execute = AsyncMock(return_value=execute_result)
        mock_db.scalar = AsyncMock(return_value=None)

        call_count = 0

        async def _gen_side_effect(alert, portfolio, db, composite_level, cache=None, **_kwargs):
            nonlocal call_count
            result = None if call_count == 0 else (_make_plan(), [("KR", "buy-token")], [])
            call_count += 1
            return result

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", side_effect=_gen_side_effect),
            patch("app.services.rebalancing.plan_notifications.save_alert_history", new=AsyncMock()) as mock_save,
            patch("app.services.notifications.email_service.send_rebalancing_plan_pending_email", new=AsyncMock()),
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        # 첫 번째 alert가 None을 반환해도 두 번째 alert까지 모두 처리
        assert call_count == 2
        mock_save.assert_called_once()


# ── build_pending_plan_for_alert (rebalancing_plan_service.py) ─
#
# AUTO job과 "지금 테스트 실행" quick-execute 엔드포인트가 공유하는 드리프트 분석 →
# 플랜 생성 로직. 예외를 스스로 삼키지 않는다 — 호출부(job의 _run_auto_execution 루프,
# quick-execute 엔드포인트)가 각자의 정책에 맞게 처리한다.


class TestBuildPendingPlanForAlert:
    @pytest.fixture(autouse=True)
    def fake_plan_orders(self):
        """가짜 분석 항목엔 ticker 등이 없어 실제 주문 빌드 대신, 항목마다 |diff_krw|어치 주문 1건으로 대체한다."""

        def _fake(_alert, drifting, *_args):
            return [SimpleNamespace(quantity=1, reference_price=abs(getattr(i, "diff_krw", 0.0))) for i in drifting]

        with (
            patch("app.services.rebalancing.plan_generation._build_plan_orders", side_effect=_fake) as mock_build,
            patch(
                "app.services.rebalancing.plan_generation.has_pending_plan_for_alert",
                new=AsyncMock(return_value=False),
            ),
        ):
            yield mock_build

    @pytest.mark.asyncio
    async def test_daily_value_cap_counts_built_orders_not_drift_diffs(self, fake_plan_orders):
        """plans/62 A5 — 한도 합산은 실제 나갈 주문 기준. 현금 항목·BUY_ONLY가 건너뛸 매도의 diff는 빼야 한다."""
        from app.services.rebalancing.plan_service import build_pending_plan_for_alert

        alert = _make_alert(threshold_pct=5.0)
        portfolio = _make_portfolio()
        # 현금 -3M(매수 재원)과 종목 +3M(매수) — diff 합이면 6M로 두 배 집계된다
        analysis = SimpleNamespace(
            items=[
                SimpleNamespace(weight_diff_pct=10.0, diff_krw=-3_000_000.0),
                SimpleNamespace(weight_diff_pct=10.0, diff_krw=3_000_000.0),
            ],
            ticker_account_map={},
        )
        fake_plan_orders.side_effect = lambda *_a: [SimpleNamespace(quantity=30, reference_price=100_000.0)]
        mock_db = _make_mock_db()
        mock_db.scalar = AsyncMock(side_effect=[5_000_000.0, 1_000_000.0])
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, [], [])),
            ) as mock_gen,
        ):
            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        # 1M + 3M(주문) <= 5M → 통과. diff 합(6M)이었다면 차단됐다
        assert result == (plan, [], [])
        # 한도 판정에 쓴 주문을 그대로 플랜에 넘긴다(두 번 빌드해 어긋나지 않게)
        assert mock_gen.call_args.kwargs["orders"] == [SimpleNamespace(quantity=30, reference_price=100_000.0)]

    @pytest.mark.asyncio
    async def test_returns_none_when_no_items_exceed_threshold(self):
        alert = _make_alert(threshold_pct=5.0)
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(items=[SimpleNamespace(weight_diff_pct=2.0)], ticker_account_map={})
        mock_db = _make_mock_db()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert", new=AsyncMock()
            ) as mock_gen,
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        assert result is None
        mock_gen.assert_not_called()

    @pytest.mark.asyncio
    async def test_schedule_only_ignores_threshold(self):
        """SCHEDULE_ONLY(스케줄일에 무조건)는 임계값 미만 차이도 대상 — 정기 적립식 자동매수가 쌓인 예수금을 매수."""
        alert = _make_alert(threshold_pct=5.0, trigger_condition="SCHEDULE_ONLY")
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(items=[SimpleNamespace(weight_diff_pct=2.0)], ticker_account_map={})
        mock_db = _make_mock_db()
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, "buy-token", None)),
            ) as mock_gen,
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        assert result == (plan, "buy-token", None)
        mock_gen.assert_called_once()

    @pytest.mark.asyncio
    async def test_returns_plan_when_drift_exceeds_threshold(self):
        alert = _make_alert(threshold_pct=5.0)
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(items=[SimpleNamespace(weight_diff_pct=10.0)], ticker_account_map={})
        mock_db = _make_mock_db()
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, "buy-token", None)),
            ) as mock_gen,
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        assert result == (plan, "buy-token", None)
        # last_triggered_at은 generate_pending_plan_for_alert가 플랜 commit 전에 기록한다(plans/61 C1)
        mock_gen.assert_called_once()

    @pytest.mark.asyncio
    async def test_propagates_overview_failure(self):
        from app.services.rebalancing.plan_service import build_pending_plan_for_alert

        alert = _make_alert()
        portfolio = _make_portfolio()
        mock_db = _make_mock_db()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(side_effect=RuntimeError("DB error")),
            ),
            pytest.raises(RuntimeError, match="DB error"),
        ):
            await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

    @pytest.mark.asyncio
    async def test_propagates_analysis_failure(self):
        from app.services.rebalancing.plan_service import build_pending_plan_for_alert

        alert = _make_alert()
        portfolio = _make_portfolio()
        mock_db = _make_mock_db()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", side_effect=ValueError("bad data")),
            pytest.raises(ValueError, match="bad data"),
        ):
            await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

    @pytest.mark.asyncio
    async def test_negative_drift_also_generates_plan(self):
        alert = _make_alert(threshold_pct=5.0)
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(items=[SimpleNamespace(weight_diff_pct=-8.0)], ticker_account_map={})
        mock_db = _make_mock_db()
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, None, "sell-token")),
            ) as mock_gen,
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        assert result is not None
        mock_gen.assert_called_once()

    @pytest.mark.asyncio
    async def test_tax_gate_blocks_when_estimated_tax_exceeds_max(self):
        from app.services.rebalancing.plan_service import TaxGateBlocked, build_pending_plan_for_alert

        alert = _make_alert(
            threshold_pct=5.0, strategy="FULL", tax_impact_gate_mode="ENABLED", max_tax_impact_krw=100_000.0
        )
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(items=[SimpleNamespace(weight_diff_pct=10.0)], ticker_account_map={})
        mock_db = _make_mock_db()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch(
                "app.services.rebalancing.diagnosis_service.estimate_sell_costs",
                return_value=SimpleNamespace(overseas_tax=200_000.0),
            ),
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert", new=AsyncMock()
            ) as mock_gen,
        ):
            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        assert isinstance(result, TaxGateBlocked)
        assert result.estimated_tax_krw == 200_000.0
        assert result.max_tax_impact_krw == 100_000.0
        mock_gen.assert_not_called()

    @pytest.mark.asyncio
    async def test_tax_gate_enabled_but_under_threshold_still_generates_plan(self):
        alert = _make_alert(
            threshold_pct=5.0, strategy="FULL", tax_impact_gate_mode="ENABLED", max_tax_impact_krw=1_000_000.0
        )
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(items=[SimpleNamespace(weight_diff_pct=10.0)], ticker_account_map={})
        mock_db = _make_mock_db()
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch(
                "app.services.rebalancing.diagnosis_service.estimate_sell_costs",
                return_value=SimpleNamespace(overseas_tax=200_000.0),
            ),
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, "buy-token", None)),
            ) as mock_gen,
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        assert result == (plan, "buy-token", None)
        mock_gen.assert_called_once()

    @pytest.mark.asyncio
    async def test_tax_gate_disabled_skips_tax_preview_entirely(self):
        """DISABLED(기본값)면 매도 비용 추정 자체를 호출하지 않는다 — 불필요한 계산 스킵."""
        alert = _make_alert(threshold_pct=5.0)  # tax_impact_gate_mode 기본 DISABLED
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(items=[SimpleNamespace(weight_diff_pct=10.0)], ticker_account_map={})
        mock_db = _make_mock_db()
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch("app.services.rebalancing.diagnosis_service.estimate_sell_costs") as mock_tax_preview,
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, "buy-token", None)),
            ),
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        mock_tax_preview.assert_not_called()

    @pytest.mark.asyncio
    async def test_tax_gate_skipped_for_buy_only_strategy(self):
        """매도가 없는 BUY_ONLY는 해외 이익 종목이 과대해도 세금 게이트에 막히지 않는다(plans/145 A1)."""
        alert = _make_alert(threshold_pct=5.0, tax_impact_gate_mode="ENABLED", max_tax_impact_krw=1.0)
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(items=[SimpleNamespace(weight_diff_pct=10.0)], ticker_account_map={})
        mock_db = _make_mock_db()
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch("app.services.rebalancing.diagnosis_service.estimate_sell_costs") as mock_costs,
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, "buy-token", None)),
            ),
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        assert result == (plan, "buy-token", None)
        mock_costs.assert_not_called()

    @pytest.mark.asyncio
    async def test_tax_gate_counts_only_drifting_items(self):
        """FULL은 이탈 항목만 매도로 센다 — 기준 안쪽 초과 종목의 매도분은 게이트 계산에서 빠진다."""
        alert = _make_alert(
            threshold_pct=5.0, strategy="FULL", tax_impact_gate_mode="ENABLED", max_tax_impact_krw=1_000_000.0
        )
        portfolio = _make_portfolio()
        drifting_item = SimpleNamespace(weight_diff_pct=-10.0, target_weight_pct=30.0)
        inside_item = SimpleNamespace(weight_diff_pct=-2.0, target_weight_pct=30.0)
        analysis = SimpleNamespace(items=[drifting_item, inside_item], ticker_account_map={})
        mock_db = _make_mock_db()
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch("app.services.rebalancing.plan_generation.expand_group_items", side_effect=lambda items, _t: items),
            patch(
                "app.services.rebalancing.diagnosis_service.estimate_sell_costs",
                return_value=SimpleNamespace(overseas_tax=0.0),
            ) as mock_costs,
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, "buy-token", None)),
            ),
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        counted = mock_costs.call_args.args[0]
        assert drifting_item in counted
        assert inside_item not in counted

    @pytest.mark.asyncio
    async def test_daily_value_cap_blocks_when_total_exceeds_cap(self):
        """오늘 이미 실행된 금액 + 이번 계획 예상 금액이 유저 단위 하루 상한을 초과하면 차단한다."""
        from app.services.rebalancing.plan_service import DailyValueCapBlocked, build_pending_plan_for_alert

        alert = _make_alert(threshold_pct=5.0)
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(
            items=[SimpleNamespace(weight_diff_pct=10.0, diff_krw=-6_000_000.0)], ticker_account_map={}
        )
        mock_db = _make_mock_db()
        # 순서: (1) UserSettings.auto_rebalancing_daily_value_cap_krw 조회, (2) 오늘 합산 조회
        mock_db.scalar = AsyncMock(side_effect=[10_000_000.0, 5_000_000.0])

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert", new=AsyncMock()
            ) as mock_gen,
        ):
            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        assert isinstance(result, DailyValueCapBlocked)
        assert result.cap_krw == 10_000_000.0
        assert result.today_total_krw == 5_000_000.0
        assert result.attempted_value_krw == 6_000_000.0
        mock_gen.assert_not_called()

    @pytest.mark.asyncio
    async def test_daily_value_cap_under_threshold_still_generates_plan(self):
        alert = _make_alert(threshold_pct=5.0)
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(
            items=[SimpleNamespace(weight_diff_pct=10.0, diff_krw=-1_000_000.0)], ticker_account_map={}
        )
        mock_db = _make_mock_db()
        mock_db.scalar = AsyncMock(side_effect=[10_000_000.0, 5_000_000.0])
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, "buy-token", None)),
            ) as mock_gen,
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            result = await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        assert result == (plan, "buy-token", None)
        mock_gen.assert_called_once()

    @pytest.mark.asyncio
    async def test_daily_value_cap_unset_skips_check_entirely(self):
        """상한 미설정(None, 기본값)이면 오늘 합산 조회 자체를 하지 않는다 — 불필요한 쿼리 스킵."""
        alert = _make_alert(threshold_pct=5.0)
        portfolio = _make_portfolio()
        analysis = SimpleNamespace(
            items=[SimpleNamespace(weight_diff_pct=10.0, diff_krw=-1_000_000.0)], ticker_account_map={}
        )
        mock_db = _make_mock_db()  # db.scalar 기본값 None(상한 미설정)
        plan = _make_plan()

        with (
            patch(
                "app.services.portfolio.portfolio_service.build_portfolio_overview",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
            patch("app.services.rebalancing.plan_generation.refresh_live_prices", new=AsyncMock()),
            patch(
                "app.services.rebalancing.plan_generation.sum_today_auto_plan_value_krw", new=AsyncMock()
            ) as mock_sum,
            patch(
                "app.services.rebalancing.plan_generation.generate_pending_plan_for_alert",
                new=AsyncMock(return_value=(plan, "buy-token", None)),
            ),
        ):
            from app.services.rebalancing.plan_service import build_pending_plan_for_alert

            await build_pending_plan_for_alert(alert, portfolio, mock_db, "GREEN")

        mock_sum.assert_not_called()


class TestAutoExecutionPlanGenerationFailure:
    @pytest.mark.asyncio
    async def test_job_logs_and_continues_when_plan_generation_raises(self):
        """job 루프는 build_pending_plan_for_alert()의 예외를 잡고 다음 alert로 계속 진행한다."""
        mock_db = _make_mock_db()
        portfolio = _make_portfolio()

        # 알림 2개 — 첫 번째가 실패해도 두 번째까지 시도해야 "계속 진행"이 증명된다
        all_rows = [
            (_make_alert(), portfolio, "u@test.com", None, None),
            (_make_alert(), portfolio, "u@test.com", None, None),
        ]

        with (
            _patch_common(mock_db),
            patch(
                "app.jobs.rebalancing_auto_execution._load_auto_alert_rows",
                new=AsyncMock(side_effect=_rows_loader(all_rows)),
            ),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert",
                new=AsyncMock(side_effect=RuntimeError("DB error")),
            ) as mock_build,
            patch("app.jobs.rebalancing_auto_execution.delete_durable", new=AsyncMock()) as release,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        assert mock_build.await_count == 2
        # 생성 실패는 claim을 풀어 다음 tick 재시도를 막지 않는다
        assert release.await_count == 2

    @pytest.mark.asyncio
    async def test_notify_failure_rolls_back_and_continues_with_reloaded_rows(self):
        """notify_* 실패(내부 commit 오류 등)가 남은 알림 전체를 PendingRollbackError로 막지 않는다(plans/61 C1)."""
        mock_db = _make_mock_db()
        portfolio = _make_portfolio()
        all_rows = [(_make_alert(), portfolio, "u@test.com", None, None) for _ in range(3)]
        notify = AsyncMock(side_effect=[RuntimeError("commit failed"), None, None])

        with (
            _patch_common(mock_db),
            patch(
                "app.jobs.rebalancing_auto_execution._load_auto_alert_rows",
                new=AsyncMock(side_effect=_rows_loader(all_rows)),
            ),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert",
                new=AsyncMock(return_value=(_make_plan(), [("KR", "t")], [])),
            ),
            patch("app.jobs.rebalancing_auto_execution.notify_plan_generated", new=notify),
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        assert notify.await_count == 3
        mock_db.rollback.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_claim_held_by_other_instance_skips_generation(self):
        """다른 인스턴스가 같은 알림+날짜를 이미 선점했으면 플랜을 만들지 않는다(plans/61 C1)."""
        mock_db = _make_mock_db()
        rows = [(_make_alert(), _make_portfolio(), "u@test.com", None, None)]

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution._load_auto_alert_rows", new=AsyncMock(return_value=rows)),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch("app.jobs.rebalancing_auto_execution.claim_durable", new=AsyncMock(return_value=False)),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock()) as mock_build,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        mock_build.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_claim_released_when_no_plan_generated(self):
        """지정 시각 알림은 게이트 차단·주문 없음이면 claim을 풀어 다음 tick(±4분 창)에 다시 평가한다."""
        mock_db = _make_mock_db()
        rows = [(_make_alert(auto_execution_time="09:30"), _make_portfolio(), "u@test.com", None, None)]
        release = AsyncMock()

        with (
            _patch_common(mock_db),
            patch("app.jobs.rebalancing_auto_execution._load_auto_alert_rows", new=AsyncMock(return_value=rows)),
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch("app.jobs.rebalancing_auto_execution.claim_durable", new=AsyncMock(return_value=True)),
            patch("app.jobs.rebalancing_auto_execution.delete_durable", new=release),
            patch("app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock(return_value=None)),
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()

        release.assert_awaited_once()


class TestOncePerDayEvaluation:
    """plans/78 D1 — 실행 시각이 없는 AUTO 알림은 플랜 없이 끝난 평가도 그날 한 번으로 친다."""

    @contextmanager
    def _run(self, mock_db, alert, *, build_result, durable_value=None):
        rows = [(alert, _make_portfolio(), "u@test.com", None, None)]
        release = AsyncMock()
        build = AsyncMock(return_value=build_result)
        claim = AsyncMock(return_value=True)
        with ExitStack() as stack:
            stack.enter_context(_patch_common(mock_db))
            for target, mock in [
                ("_load_auto_alert_rows", AsyncMock(return_value=rows)),
                ("is_alert_execution_time", MagicMock(return_value=True)),
                ("already_fired_today", MagicMock(return_value=False)),
                ("get_alert_ids_with_pending_plan", AsyncMock(return_value=set())),
                ("get_durable", AsyncMock(return_value=durable_value)),
                ("claim_durable", claim),
                ("delete_durable", release),
                ("build_pending_plan_for_alert", build),
            ]:
                stack.enter_context(patch(f"app.jobs.rebalancing_auto_execution.{target}", new=mock))
            yield build, claim, release

    @pytest.mark.asyncio
    async def test_no_drift_keeps_claim_for_untimed_alert(self):
        with self._run(_make_mock_db(), _make_alert(), build_result=None) as (build, _claim, release):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        build.assert_awaited_once()
        release.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_already_evaluated_today_skips_analysis(self):
        with self._run(_make_mock_db(), _make_alert(), build_result=None, durable_value="1") as (
            build,
            claim,
            _release,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        build.assert_not_awaited()
        claim.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_timed_alert_still_releases_claim(self):
        with self._run(
            _make_mock_db(), _make_alert(auto_execution_time="09:30"), build_result=None, durable_value="1"
        ) as (_build, _claim, release):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        # 지정 시각 알림은 저장된 평가 표시를 보지 않고 평가한 뒤, 플랜이 없으면 claim을 푼다
        release.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_lock_contention_releases_claim_for_untimed_alert(self):
        from app.services.rebalancing.plan_service import PlanGenerationInProgress

        with self._run(_make_mock_db(), _make_alert(), build_result=PlanGenerationInProgress()) as (
            _build,
            _claim,
            release,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        release.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_stale_snapshot_releases_claim_so_sync_can_retry_same_day(self):
        """동기화 오래됨으로 막힌 평가는 끝난 게 아니다 — 정기 적립은 지정일 하루만 대상이라 claim을 남기면 사용자가
        안내를 보고 동기화해도 그달 회차가 빠진다."""
        from app.services.rebalancing.plan_service import SnapshotTooStale

        with (
            self._run(
                _make_mock_db(), _make_alert(), build_result=SnapshotTooStale(account_name="키움", days_since_sync=6)
            ) as (_build, _claim, release),
            patch("app.jobs.rebalancing_auto_execution.notify_stale_snapshot_blocked", new=AsyncMock()) as notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        release.assert_awaited_once()
        notify.assert_awaited_once()


class TestDcaLateExecution:
    """plans/163 A1 — 정기 적립(정액·매수만)은 지정 시각을 놓쳐도 그날 장중에 늦게 실행한다."""

    @staticmethod
    def _dca_alert(**kwargs):
        defaults = {
            "auto_execution_time": "09:30",
            "schedule_type": "MONTHLY",
            "schedule_day_of_month": 1,
            "trigger_condition": "SCHEDULE_ONLY",
            "strategy": "BUY_ONLY",
            "dca_amount_krw": 500_000,
        }
        defaults.update(kwargs)
        return _make_alert(**defaults)

    @contextmanager
    def _run(self, alert, *, in_window, due, market_open=True, build_result=None, durable_value=None):
        """`market_open`: 포트폴리오 시장(국내·미국)이 지금 열려 있는지 — 잡 진입 조건은 통과한 tick이라 본다."""
        mock_db = _make_mock_db()
        rows = [(alert, _make_portfolio(), "u@test.com", None, None)]
        build = AsyncMock(return_value=build_result or (_make_plan(), [("KR", "t")], []))
        release = AsyncMock()
        with ExitStack() as stack:
            stack.enter_context(_patch_common(mock_db))
            for target, mock in [
                ("_load_auto_alert_rows", AsyncMock(return_value=rows)),
                ("is_alert_execution_time", MagicMock(return_value=in_window)),
                ("is_auto_execution_due", MagicMock(return_value=due)),
                ("_any_portfolio_market_open", MagicMock(return_value=market_open)),
                ("is_auto_schedule_day", MagicMock(return_value=True)),
                ("already_fired_today", MagicMock(return_value=False)),
                ("get_alert_ids_with_pending_plan", AsyncMock(return_value=set())),
                ("get_durable", AsyncMock(return_value=durable_value)),
                ("claim_durable", AsyncMock(return_value=True)),
                ("delete_durable", release),
                ("build_pending_plan_for_alert", build),
                ("notify_plan_generated", AsyncMock()),
            ]:
                stack.enter_context(patch(f"app.jobs.rebalancing_auto_execution.{target}", new=mock))
            yield build, release

    @pytest.mark.asyncio
    async def test_late_dca_generates_plan(self):
        with self._run(self._dca_alert(), in_window=False, due=True) as (build, _release):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        build.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_dca_generates_plan_when_both_markets_closed(self):
        with self._run(self._dca_alert(), in_window=True, due=True, market_open=False) as (build, _release):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution(dca_only=True)
        build.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("overrides", "due"),
        [({"dca_amount_krw": None}, True), ({"auto_execution_time": None}, True), ({}, False)],
    )
    async def test_closed_tick_skips_others_before_market_signal(self, overrides, due):
        """일반 AUTO·시각 미지정·아직 때가 아닌 적립은 장 밖에서 평가하지 않고 시장 신호도 조회하지 않는다."""
        with (
            self._run(self._dca_alert(**overrides), in_window=True, due=due) as (build, _release),
            patch(
                "app.services.market_signal.market_signal_service.get_confirmed_composite_level", new=AsyncMock()
            ) as signal,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution(dca_only=True)
        build.assert_not_awaited()
        signal.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_closed_tick_keeps_filter_after_failure_reload(self):
        """한 건이 실패해 남은 행을 다시 읽을 때도 정액 적립만 남는다."""
        failing, general, ok = self._dca_alert(), self._dca_alert(dca_amount_krw=None), self._dca_alert()
        rows = [(a, _make_portfolio(), "u@test.com", None, None) for a in (failing, general, ok)]
        process = AsyncMock(side_effect=[RuntimeError("boom"), True])
        with (
            self._run(failing, in_window=True, due=True),
            patch("app.jobs.rebalancing_auto_execution._load_auto_alert_rows", new=_rows_loader(rows)),
            patch("app.jobs.rebalancing_auto_execution._process_one_alert", new=process),
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution(dca_only=True)
        assert [c.args[0][0] for c in process.await_args_list] == [failing, ok]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("in_window", [True, False])
    async def test_dca_ignores_portfolio_market(self, in_window):
        """정기 적립은 포트폴리오 시장이 닫혀 있어도 만든다 — 닫힌 시장 몫의 leg는 다음 개장까지 기한을 미룬다
        (plans/165 A). 164는 늦은 실행에 국내 장중을 요구해 저녁 시각 혼합·국내 포트폴리오가 그날 아무것도 못 샀다."""
        with self._run(self._dca_alert(), in_window=in_window, due=True, market_open=False) as (build, _release):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        build.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_unscheduled_alert_still_waits_for_portfolio_market(self):
        """시각 미지정 알림은 그대로 포트폴리오 시장이 열릴 때까지 미룬다."""
        with self._run(_make_alert(auto_execution_time=None), in_window=True, due=False, market_open=False) as (
            build,
            _release,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        build.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_late_window_not_applied_to_regular_auto(self):
        alert = _make_alert(auto_execution_time="09:30")  # 정액 아님
        with self._run(alert, in_window=False, due=True) as (build, _release):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        build.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_dca_blocked_evaluation_keeps_claim(self):
        """늦은 창은 하루 종일이라 게이트 차단이면 claim을 남겨 5분마다 재평가·재알림하지 않는다."""
        with self._run(self._dca_alert(), in_window=False, due=True, build_result=None) as (build, release):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        build.assert_awaited_once()
        release.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_dca_already_evaluated_today_skips(self):
        with self._run(self._dca_alert(), in_window=False, due=True, durable_value="1") as (build, _release):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        build.assert_not_awaited()


class TestTacticalGate:
    """plans/71 — 적립 자동매수 `TACTICAL` 게이트: 같은 포트폴리오 전술 배분이 방어 국면이면 계획을 만들지 않는다."""

    async def _run(self, regime):
        mock_db = _make_mock_db()
        mock_db.scalar = AsyncMock(return_value=regime)  # TacticalStrategy.last_regime 조회
        alert = _make_alert(market_condition_mode="TACTICAL", portfolio_id=uuid4())
        portfolio = _make_portfolio()
        execute_result = MagicMock()
        execute_result.all.return_value = [(alert, portfolio, "u@test.com", None, None)]
        mock_db.execute = AsyncMock(return_value=execute_result)

        with (
            _patch_common(mock_db, composite_level="RED"),  # 복합 신호는 무시돼야 한다
            patch("app.jobs.rebalancing_auto_execution.is_alert_execution_time", return_value=True),
            patch("app.jobs.rebalancing_auto_execution.already_fired_today", return_value=False),
            patch(
                "app.jobs.rebalancing_auto_execution.get_alert_ids_with_pending_plan",
                new=AsyncMock(return_value=set()),
            ),
            patch(
                "app.jobs.rebalancing_auto_execution.build_pending_plan_for_alert", new=AsyncMock(return_value=None)
            ) as mock_gen,
            patch(
                "app.jobs.rebalancing_auto_execution.notify_market_signal_gate_blocked", new=AsyncMock()
            ) as mock_notify,
        ):
            from app.jobs.rebalancing_auto_execution import _run_auto_execution

            await _run_auto_execution()
        return mock_gen, mock_notify

    @pytest.mark.asyncio
    async def test_risk_off_defers_buy_with_tactical_context(self):
        mock_gen, mock_notify = await self._run("RISK_OFF")
        mock_gen.assert_not_called()
        blocked = mock_notify.call_args.args[2]
        assert blocked.market_condition_mode == "TACTICAL"
        assert blocked.tactical_regime == "RISK_OFF"

    @pytest.mark.asyncio
    async def test_neutral_buys_even_when_macro_red(self):
        mock_gen, mock_notify = await self._run("NEUTRAL")
        mock_gen.assert_called_once()
        mock_notify.assert_not_called()
