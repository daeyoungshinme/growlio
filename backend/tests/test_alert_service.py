"""alert_service 단위 테스트 — 환율/주가 알림 트리거 로직 및 공통 알림 저장 검증."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── _should_fire_today 테스트 ────────────────────────────────


class TestShouldFireToday:
    def _make_alert(self, schedule_type="DAILY", **kwargs):
        return SimpleNamespace(
            schedule_type=schedule_type,
            schedule_day_of_week=kwargs.get("schedule_day_of_week"),
            schedule_day_of_month=kwargs.get("schedule_day_of_month"),
            last_triggered_at=kwargs.get("last_triggered_at"),
        )

    def test_daily_always_fires(self):
        from app.services.alerts.calculator import should_fire_today

        alert = self._make_alert("DAILY")
        assert should_fire_today(alert) is True

    def test_weekly_fires_on_correct_day(self):
        from datetime import timezone

        from app.services.alerts.calculator import should_fire_today

        # today의 요일을 구해 schedule_day_of_week로 설정 — 주말 지정은 월요일로 밀리므로 평일에만 True(plans/168)
        today = datetime.now(tz=timezone(timedelta(hours=9))).date()
        alert = self._make_alert("WEEKLY", schedule_day_of_week=today.weekday())
        assert should_fire_today(alert) is (today.weekday() < 5)

    def test_weekly_does_not_fire_on_wrong_day(self):
        from datetime import timezone

        from app.services.alerts.calculator import should_fire_today

        today = datetime.now(tz=timezone(timedelta(hours=9))).date()
        wrong_day = (today.weekday() + 1) % 7
        alert = self._make_alert("WEEKLY", schedule_day_of_week=wrong_day)
        result = should_fire_today(alert)
        # 오늘 요일 != wrong_day이면 False여야 함
        if today.weekday() != wrong_day:
            assert result is False

    def test_quarterly_fires_first_time(self):
        import calendar
        from datetime import timezone

        from app.services.alerts.calculator import should_fire_today

        today = datetime.now(tz=timezone(timedelta(hours=9))).date()
        last_day = calendar.monthrange(today.year, today.month)[1]
        target_day = min(today.day, last_day)

        alert = self._make_alert(
            "QUARTERLY",
            schedule_day_of_month=target_day,
            last_triggered_at=None,  # 최초 발송
        )
        assert should_fire_today(alert) is (today.weekday() < 5)

    def test_quarterly_does_not_fire_before_cooldown(self):
        import calendar
        from datetime import timezone

        from app.services.alerts.calculator import should_fire_today

        today = datetime.now(tz=timezone(timedelta(hours=9))).date()
        last_day = calendar.monthrange(today.year, today.month)[1]
        target_day = min(today.day, last_day)

        # 마지막 발송이 30일 전 (쿨다운 80일 미만)
        recent_trigger = datetime.now(tz=UTC) - timedelta(days=30)
        alert = self._make_alert(
            "QUARTERLY",
            schedule_day_of_month=target_day,
            last_triggered_at=recent_trigger,
        )
        result = should_fire_today(alert)
        # 30일은 80일 쿨다운 미만이므로 False
        if today.day == target_day:
            assert result is False


# ── _already_fired_today 테스트 ──────────────────────────────


class TestAlreadyFiredToday:
    def test_returns_false_when_never_triggered(self):
        from app.services.alerts.calculator import already_fired_today

        alert = SimpleNamespace(last_triggered_at=None)
        assert already_fired_today(alert) is False

    def test_returns_true_when_fired_today(self):
        from app.services.alerts.calculator import already_fired_today

        now = datetime.now(tz=UTC)
        alert = SimpleNamespace(last_triggered_at=now)
        assert already_fired_today(alert) is True

    def test_returns_false_when_fired_yesterday(self):
        from app.services.alerts.calculator import already_fired_today

        yesterday = datetime.now(tz=UTC) - timedelta(days=1)
        alert = SimpleNamespace(last_triggered_at=yesterday)
        assert already_fired_today(alert) is False


# ── check_and_trigger_alerts (환율) ─────────────────────────


@pytest.mark.asyncio
async def test_check_and_trigger_alerts_no_rate(mock_db):
    """환율 조회 실패(0 반환) 시 알림을 발송하지 않는다."""
    with patch("app.services.alerts.exchange_rate_service.fetch_usd_krw", AsyncMock(return_value=0)):
        from app.services.alerts.exchange_rate_service import check_and_trigger_alerts

        await check_and_trigger_alerts(mock_db)
        mock_db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_check_and_trigger_alerts_below_condition(mock_db):
    """BELOW 조건 충족 시 이메일 발송 + AlertHistory 저장 + 비활성화."""
    user_id = uuid.uuid4()
    current_rate = 1290.0

    alert = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        target_rate=1300.0,
        direction="BELOW",
        is_active=True,
        max_trigger_count=1,
        trigger_count=0,
        triggered_at=None,
        source="MANUAL",
        planned_usd=None,
    )

    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, "user@example.com", None, None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)

    # send_exchange_rate_alert는 함수 내부에서 로컬 임포트됨 → 소스 모듈 경로로 패치
    with (
        patch("app.services.alerts.exchange_rate_service.fetch_usd_krw", AsyncMock(return_value=current_rate)),
        patch("app.services.notifications.email_service.send_exchange_rate_alert", AsyncMock()) as mock_email,
    ):
        from app.services.alerts.exchange_rate_service import check_and_trigger_alerts

        await check_and_trigger_alerts(mock_db)

    mock_email.assert_called_once()
    assert alert.trigger_count == 1
    assert alert.is_active is False
    mock_db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_check_and_trigger_alerts_above_not_met(mock_db):
    """ABOVE 조건 미충족 시 이메일을 발송하지 않는다."""
    user_id = uuid.uuid4()
    current_rate = 1350.0

    alert = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        target_rate=1400.0,  # 현재 1350 < 목표 1400 → 미충족
        direction="ABOVE",
        is_active=True,
        max_trigger_count=1,
        trigger_count=0,
        triggered_at=None,
        source="MANUAL",
        planned_usd=None,
    )

    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, "user@example.com", None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)

    with (
        patch("app.services.alerts.exchange_rate_service.fetch_usd_krw", AsyncMock(return_value=current_rate)),
        patch("app.services.notifications.email_service.send_exchange_rate_alert", AsyncMock()) as mock_email,
    ):
        from app.services.alerts.exchange_rate_service import check_and_trigger_alerts

        await check_and_trigger_alerts(mock_db)

    mock_email.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_check_and_trigger_alerts_multi_trigger_cooldown(mock_db):
    """다회 발동 알림은 쿨다운 1시간 이내 재발동하지 않는다."""
    user_id = uuid.uuid4()
    current_rate = 1290.0

    alert = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        target_rate=1300.0,
        direction="BELOW",
        is_active=True,
        max_trigger_count=3,
        trigger_count=1,
        triggered_at=datetime.now(tz=UTC) - timedelta(minutes=30),  # 30분 전 — 쿨다운 내
    )

    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, "user@example.com", None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)

    with (
        patch("app.services.alerts.exchange_rate_service.fetch_usd_krw", AsyncMock(return_value=current_rate)),
        patch("app.services.notifications.email_service.send_exchange_rate_alert", AsyncMock()) as mock_email,
    ):
        from app.services.alerts.exchange_rate_service import check_and_trigger_alerts

        await check_and_trigger_alerts(mock_db)

    mock_email.assert_not_called()


@pytest.mark.asyncio
async def test_check_and_trigger_alerts_email_failure_continues(mock_db):
    """이메일 발송 실패 시 다음 알림 처리를 계속한다."""
    user_id = uuid.uuid4()
    current_rate = 1290.0

    alert1 = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        target_rate=1300.0,
        direction="BELOW",
        is_active=True,
        max_trigger_count=1,
        trigger_count=0,
        triggered_at=None,
        source="MANUAL",
        planned_usd=None,
    )

    execute_result = MagicMock()
    execute_result.all.return_value = [(alert1, "user@example.com", None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)

    with (
        patch("app.services.alerts.exchange_rate_service.fetch_usd_krw", AsyncMock(return_value=current_rate)),
        patch(
            "app.services.notifications.email_service.send_exchange_rate_alert",
            AsyncMock(return_value=False),
        ),
    ):
        from app.services.alerts.exchange_rate_service import check_and_trigger_alerts

        await check_and_trigger_alerts(mock_db)

    # 이메일 실패 → commit 없음
    mock_db.commit.assert_not_called()


# ── check_and_trigger_stock_price_alerts ────────────────────


@pytest.mark.asyncio
async def test_check_stock_price_alerts_no_alerts(mock_db, mock_cache):
    """활성 주가 알림이 없으면 조기 반환한다."""
    execute_result = MagicMock()
    execute_result.all.return_value = []
    mock_db.execute = AsyncMock(return_value=execute_result)

    # fetch_prices_batch는 함수 내부에서 로컬 임포트됨 → 소스 모듈 경로로 패치
    with patch("app.services.market_data.price_service.fetch_prices_batch", AsyncMock(return_value={})):
        from app.services.alerts.stock_price_service import check_and_trigger_stock_price_alerts

        await check_and_trigger_stock_price_alerts(mock_db, mock_cache)

    mock_db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_check_stock_price_alerts_triggers_on_below(mock_db, mock_cache):
    """주가가 목표가 이하이면 이메일을 발송하고 알림을 비활성화한다."""
    user_id = uuid.uuid4()
    current_price = 79_000.0

    alert = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        ticker="005930",
        market="KOSPI",
        name="삼성전자",
        target_price=80_000.0,
        currency="KRW",
        direction="BELOW",
        is_active=True,
        max_trigger_count=1,
        trigger_count=0,
        triggered_at=None,
        source="MANUAL",
        planned_usd=None,
    )

    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, "user@example.com", None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)

    with (
        patch(
            "app.services.market_data.price_service.fetch_prices_batch",
            AsyncMock(return_value={"005930": current_price}),
        ),
        patch("app.services.notifications.email_service.send_stock_price_alert", AsyncMock()) as mock_email,
    ):
        from app.services.alerts.stock_price_service import check_and_trigger_stock_price_alerts

        await check_and_trigger_stock_price_alerts(mock_db, mock_cache)

    mock_email.assert_called_once()
    assert alert.trigger_count == 1
    assert alert.is_active is False
    mock_db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_check_stock_price_alerts_skips_suspect_usd_unit(mock_db, mock_cache):
    """plans/119 A3: 달러 숫자가 원화로 저장된 옛 해외 알림(SCHD 27원)은 ABOVE라도 거짓 발동하지 않는다."""
    alert = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        ticker="SCHD",
        market="NYSE",
        name="SCHD",
        target_price=27.0,
        currency="KRW",
        direction="ABOVE",
        is_active=True,
        max_trigger_count=1,
        trigger_count=0,
        triggered_at=None,
        source="MANUAL",
        planned_usd=None,
    )
    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, "user@example.com", None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)

    with (
        patch(
            "app.services.market_data.price_service.fetch_prices_batch_krw",
            AsyncMock(return_value={"SCHD": 38_000.0}),
        ),
        patch("app.services.notifications.email_service.send_stock_price_alert", AsyncMock()) as mock_email,
    ):
        from app.services.alerts.stock_price_service import check_and_trigger_stock_price_alerts

        await check_and_trigger_stock_price_alerts(mock_db, mock_cache)

    mock_email.assert_not_called()
    assert alert.trigger_count == 0
    assert alert.is_active is True


def test_stock_price_alert_response_flags_suspect_usd_unit():
    """plans/119 A3: 목록 응답의 needs_reentry — 해외 종목의 1,000원 미만 목표가만 의심한다."""
    from datetime import UTC, datetime

    from app.schemas.alert import StockPriceAlertResponse

    base = {
        "id": uuid.uuid4(),
        "ticker": "SCHD",
        "name": "SCHD",
        "direction": "BELOW",
        "is_active": True,
        "max_trigger_count": 1,
        "trigger_count": 0,
        "triggered_at": None,
        "created_at": datetime.now(UTC),
    }
    assert StockPriceAlertResponse(**base, market="NYSE", target_price=27.0).needs_reentry is True
    assert StockPriceAlertResponse(**base, market="NYSE", target_price=37_800.0).needs_reentry is False
    assert StockPriceAlertResponse(**base, market="KOSDAQ", target_price=500.0).needs_reentry is False
    assert "needs_reentry" in StockPriceAlertResponse(**base, market="NYSE", target_price=27.0).model_dump()


@pytest.mark.asyncio
async def test_check_stock_price_alerts_no_price_skips(mock_db, mock_cache):
    """가격 조회 실패(ticker 미포함) 시 해당 알림을 건너뛴다."""
    user_id = uuid.uuid4()

    alert = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        ticker="UNKNOWN",
        market="KOSPI",
        name="미조회 종목",
        target_price=50_000.0,
        currency="KRW",
        direction="BELOW",
        is_active=True,
        max_trigger_count=1,
        trigger_count=0,
        triggered_at=None,
        source="MANUAL",
        planned_usd=None,
    )

    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, "user@example.com", None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)

    with (
        patch(
            "app.services.market_data.price_service.fetch_prices_batch",
            AsyncMock(return_value={}),  # ticker 없음
        ),
        patch("app.services.notifications.email_service.send_stock_price_alert", AsyncMock()) as mock_email,
    ):
        from app.services.alerts.stock_price_service import check_and_trigger_stock_price_alerts

        await check_and_trigger_stock_price_alerts(mock_db, mock_cache)

    mock_email.assert_not_called()
    mock_db.commit.assert_not_called()


# ── _save_alert_history ──────────────────────────────────────


@pytest.mark.asyncio
async def test_save_alert_history_adds_to_session(mock_db):
    """_save_alert_history가 AlertHistory 객체를 session에 추가한다."""
    user_id = uuid.uuid4()

    from app.services.alerts.alert_service import save_alert_history

    await save_alert_history(mock_db, user_id, "EXCHANGE_RATE", "환율 알림: 1290원")

    mock_db.add.assert_called_once()
    added_obj = mock_db.add.call_args[0][0]
    assert added_obj.user_id == user_id
    assert added_obj.alert_type == "EXCHANGE_RATE"
    assert "1290" in added_obj.message


# ── check_and_trigger_stock_price_alerts (multi-trigger) ──


@pytest.mark.asyncio
async def test_stock_price_alert_multi_trigger_cooldown(mock_db, mock_cache):
    """다회 발동 주가 알림은 쿨다운 1시간 이내 재발동하지 않는다."""
    user_id = uuid.uuid4()
    current_price = 79_000.0

    alert = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        ticker="005930",
        market="KOSPI",
        name="삼성전자",
        target_price=80_000.0,
        currency="KRW",
        direction="BELOW",
        is_active=True,
        max_trigger_count=3,
        trigger_count=1,
        triggered_at=datetime.now(tz=UTC) - timedelta(minutes=30),
    )

    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, "user@example.com", None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)

    with (
        patch(
            "app.services.market_data.price_service.fetch_prices_batch",
            new=AsyncMock(return_value={"005930": current_price}),
        ),
        patch("app.services.notifications.email_service.send_stock_price_alert", new=AsyncMock()) as mock_email,
    ):
        from app.services.alerts.stock_price_service import check_and_trigger_stock_price_alerts

        await check_and_trigger_stock_price_alerts(mock_db, mock_cache)

    mock_email.assert_not_called()


@pytest.mark.asyncio
async def test_stock_price_alert_email_failure_handled(mock_db, mock_cache):
    """이메일 발송 실패 시 예외를 잡고 계속한다."""
    user_id = uuid.uuid4()
    current_price = 79_000.0

    alert = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        ticker="005930",
        market="KOSPI",
        name="삼성전자",
        target_price=80_000.0,
        currency="KRW",
        direction="BELOW",
        is_active=True,
        max_trigger_count=1,
        trigger_count=0,
        triggered_at=None,
        source="MANUAL",
        planned_usd=None,
    )

    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, "user@example.com", None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)

    with (
        patch(
            "app.services.market_data.price_service.fetch_prices_batch",
            new=AsyncMock(return_value={"005930": current_price}),
        ),
        patch("app.services.notifications.email_service.send_stock_price_alert", new=AsyncMock(return_value=False)),
    ):
        from app.services.alerts.stock_price_service import check_and_trigger_stock_price_alerts

        await check_and_trigger_stock_price_alerts(mock_db, mock_cache)

    mock_db.commit.assert_not_called()


# ── run_isolated_alert_loop (계획 57 C3) ─────────────────────────


@pytest.mark.asyncio
async def test_isolated_alert_loop_continues_after_item_failure_and_refreshes(mock_db):
    from types import SimpleNamespace

    from app.services.alerts.alert_service import run_isolated_alert_loop

    rows = [(SimpleNamespace(id=i),) for i in range(3)]
    handled: list[int] = []

    async def _handle(row) -> bool:
        handled.append(row[0].id)
        if row[0].id == 0:
            raise RuntimeError("commit failed")
        return True

    with patch("app.core.job_runner.sentry_sdk.capture_message") as capture:
        count = await run_isolated_alert_loop(mock_db, rows, _handle, "test_item_failed")

    assert count == 2
    capture.assert_called_once_with("test_item_failed: RuntimeError", level="error")
    assert handled == [0, 1, 2]
    mock_db.rollback.assert_awaited_once()
    # rollback 이후 행의 알림 객체는 expire됐으므로 쓰기 전에 refresh한다
    assert [c.args[0].id for c in mock_db.refresh.await_args_list] == [1, 2]


@pytest.mark.asyncio
async def test_send_push_safely_swallows_exception_and_returns_false():
    from app.services.alerts._dispatch import send_push_safely

    with (
        patch(
            "app.services.notifications.push_service.send_push_to_user",
            new=AsyncMock(side_effect=RuntimeError("fcm down")),
        ),
        patch("app.core.job_runner.sentry_sdk.capture_message") as capture,
    ):
        sent = await send_push_safely(
            uuid.uuid4(), title="t", body="b", fcm_token="tok", data=None, failure_event="x_push_failed"
        )
    assert sent is False
    capture.assert_called_once_with("x_push_failed: RuntimeError", level="error")


@pytest.mark.asyncio
async def test_notify_and_record_trigger_updates_trigger_even_if_push_raises(mock_db):
    """푸시 예외가 trigger 갱신을 막으면 이미 나간 이메일이 다음 실행에 또 나간다."""
    from app.services.alerts.alert_service import notify_and_record_trigger

    alert = SimpleNamespace(
        user_id=uuid.uuid4(), trigger_count=0, max_trigger_count=1, triggered_at=None, is_active=True
    )
    push = AsyncMock(side_effect=RuntimeError("fcm down"))
    with patch("app.services.notifications.push_service.send_push_to_user", new=push):
        recorded = await notify_and_record_trigger(
            mock_db, alert, "EXCHANGE_RATE", "msg", alert.user_id, "t", "b", "tok", email_sent=True
        )

    push.assert_awaited_once()
    assert recorded is True
    assert alert.trigger_count == 1
    assert alert.is_active is False
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_and_record_trigger_records_when_only_push_succeeds(mock_db):
    """메일이 실패해도 푸시가 나갔으면 발동으로 기록한다(plans/115 A3)."""
    from app.services.alerts.alert_service import notify_and_record_trigger

    alert = SimpleNamespace(
        user_id=uuid.uuid4(), trigger_count=0, max_trigger_count=1, triggered_at=None, is_active=True
    )
    push = AsyncMock(return_value=True)
    with patch("app.services.notifications.push_service.send_push_to_user", new=push):
        recorded = await notify_and_record_trigger(
            mock_db, alert, "EXCHANGE_RATE", "msg", alert.user_id, "t", "b", "tok", email_sent=False
        )

    push.assert_awaited_once()
    assert recorded is True
    assert alert.trigger_count == 1
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_and_record_trigger_skips_when_both_channels_fail(mock_db):
    """두 채널 모두 실패하면 기록하지 않아 다음 회차에 다시 시도한다."""
    from app.services.alerts.alert_service import notify_and_record_trigger

    alert = SimpleNamespace(
        user_id=uuid.uuid4(), trigger_count=0, max_trigger_count=1, triggered_at=None, is_active=True
    )
    with patch("app.services.notifications.push_service.send_push_to_user", new=AsyncMock(return_value=False)):
        recorded = await notify_and_record_trigger(
            mock_db, alert, "EXCHANGE_RATE", "msg", alert.user_id, "t", "b", None, email_sent=False
        )

    assert recorded is False
    assert alert.trigger_count == 0
    mock_db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_exchange_rate_trigger_invalidates_alert_list_cache(mock_db, mock_cache):
    """plans/128 C4 — 발동(triggered_at·비활성)이 목록 캐시(5분)에 안 보이면 환전 계획 카드가 등록된 것으로 센다."""
    from app.utils.cache_keys import exchange_rate_alerts_key

    user_id = uuid.uuid4()
    alert = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        target_rate=1300.0,
        direction="BELOW",
        is_active=True,
        max_trigger_count=1,
        trigger_count=0,
        triggered_at=None,
        source="MANUAL",
        planned_usd=None,
    )
    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, "user@example.com", None, None, None)]
    mock_db.execute = AsyncMock(return_value=execute_result)
    await mock_cache.setex(exchange_rate_alerts_key(user_id), 300, "[]")

    with (
        patch("app.services.alerts.exchange_rate_service.fetch_usd_krw", AsyncMock(return_value=1290.0)),
        patch("app.services.notifications.email_service.send_exchange_rate_alert", AsyncMock()),
    ):
        from app.services.alerts.exchange_rate_service import check_and_trigger_alerts

        await check_and_trigger_alerts(mock_db, mock_cache)

    assert alert.trigger_count == 1
    assert await mock_cache.get(exchange_rate_alerts_key(user_id)) is None
