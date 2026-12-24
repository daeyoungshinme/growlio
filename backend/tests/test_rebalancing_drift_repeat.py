"""같은 드리프트 알림 반복 억제(plans/248)."""

from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.rebalancing.drift_repeat import (
    decode_sent,
    drift_signature,
    encode_sent,
    should_resend_drift,
)
from app.utils.cache_keys import drift_alert_sent_key
from tests.test_rebalancing_alert_service import _make_both_alert

TODAY = date(2026, 12, 23)


def _item(ticker: str, diff: float, *, market: str = "KOSPI", group_key: str | None = None):
    return SimpleNamespace(
        ticker=ticker,
        market=market,
        name=ticker,
        weight_diff_pct=diff,
        target_weight_pct=20.0,
        diff_krw=100_000,
        shares_to_trade=1.0,
        group_key=group_key,
    )


class TestDriftSignature:
    def test_keys_by_market_ticker_and_group(self):
        sig = drift_signature([_item("005930", 6.123), _item("QQQ", -7.0, market="NASDAQ", group_key="NDX")])
        assert sig == {"DOMESTIC:005930": 6.12, "group:NDX": -7.0}

    def test_item_without_group_attribute(self):
        item = SimpleNamespace(ticker="AAPL", market="NASDAQ", weight_diff_pct=5.5)
        assert drift_signature([item]) == {"OVERSEAS:AAPL": 5.5}

    def test_encode_decode_roundtrip(self):
        raw = encode_sent({"DOMESTIC:005930": 6.1}, TODAY)
        assert decode_sent(raw) == (TODAY, {"DOMESTIC:005930": 6.1})

    def test_market_name_flicker_same_key(self):
        """키움 해외 보유가 거래소를 못 찾은 날 NASDAQ으로 바뀌어도 같은 종목(plans/251)."""
        assert drift_signature([_item("SCHD", -6.0, market="NYSE")]) == drift_signature(
            [_item("SCHD", -6.0, market="NASDAQ")]
        )

    def test_decode_normalizes_old_market_keys(self):
        """248이 저장한 `KOSPI:…`·`NYSE:…` 키도 지금 형식으로 읽는다."""
        raw = encode_sent({"KOSPI:005930": 6.0, "NYSE:SCHD": -6.0, "group:NDX": 5.0}, TODAY)
        assert decode_sent(raw) == (TODAY, {"DOMESTIC:005930": 6.0, "OVERSEAS:SCHD": -6.0, "group:NDX": 5.0})

    @pytest.mark.parametrize("raw", [None, "", "1", "not json", '{"on": "x", "d": {}}', '{"d": {}}'])
    def test_decode_broken_is_none(self, raw):
        assert decode_sent(raw) is None


class TestShouldResend:
    prev = (date(2026, 12, 22), {"DOMESTIC:005930": 6.0, "DOMESTIC:000660": -5.5})

    def test_first_time_sends(self):
        assert should_resend_drift(None, {"DOMESTIC:005930": 6.0}, TODAY) is True

    def test_same_drift_next_day_suppressed(self):
        assert should_resend_drift(self.prev, {"DOMESTIC:005930": 6.5, "DOMESTIC:000660": -5.8}, TODAY) is False

    def test_fewer_items_suppressed(self):
        assert should_resend_drift(self.prev, {"DOMESTIC:005930": 6.0}, TODAY) is False

    def test_new_item_sends(self):
        current = {"DOMESTIC:005930": 6.0, "DOMESTIC:000660": -5.5, "OVERSEAS:QQQ": 5.1}
        assert should_resend_drift(self.prev, current, TODAY) is True

    def test_growth_2pp_sends(self):
        assert should_resend_drift(self.prev, {"DOMESTIC:005930": 8.0, "DOMESTIC:000660": -5.5}, TODAY) is True

    def test_growth_below_2pp_suppressed(self):
        assert should_resend_drift(self.prev, {"DOMESTIC:005930": 7.9, "DOMESTIC:000660": -5.5}, TODAY) is False

    def test_direction_flip_sends(self):
        assert should_resend_drift(self.prev, {"DOMESTIC:005930": -6.0}, TODAY) is True

    def test_weekly_reminder(self):
        prev = (date(2026, 12, 16), {"DOMESTIC:005930": 6.0})
        assert should_resend_drift(prev, {"DOMESTIC:005930": 6.0}, TODAY) is True
        prev = (date(2026, 12, 17), {"DOMESTIC:005930": 6.0})
        assert should_resend_drift(prev, {"DOMESTIC:005930": 6.0}, TODAY) is False


async def _run(mock_db, alert, items, store, *, schedule_day=True):
    """알림 한 건을 돌리고 (이메일 mock, 저장소)를 돌려준다."""
    portfolio = SimpleNamespace(id=alert.portfolio_id, name="일반계좌", account_ids=None, base_type="STOCK", items=[])
    execute_result = MagicMock()
    execute_result.all.return_value = [(alert, portfolio, "user@example.com", None, None, True)]
    mock_db.execute = AsyncMock(return_value=execute_result)
    analysis = SimpleNamespace(items=items, ticker_account_map={})
    overview = {"total_stock_krw": 10_000_000, "all_positions": [], "total_assets_krw": 10_000_000}

    async def fake_get(_db, key, **_kw):
        return store.get(key)

    async def fake_set(_db, key, value, ttl=None, **_kw):
        store[key] = value

    async def fake_delete(_db, key, **_kw):
        store.pop(key, None)

    with (
        patch(
            "app.services.portfolio.portfolio_service.build_portfolio_overview", new=AsyncMock(return_value=overview)
        ),
        patch("app.services.rebalancing.service.analyze_rebalancing", return_value=analysis),
        patch(
            "app.services.notifications.email_service.send_rebalancing_alert", new=AsyncMock(return_value=True)
        ) as mock_email,
        patch(
            "app.services.market_signal.market_signal_service.get_market_signal",
            new=AsyncMock(return_value={"composite_level": "GREEN", "data_freshness": "LIVE"}),
        ),
        patch(
            "app.services.rebalancing.diagnosis_service.fetch_market_and_risk_signal",
            new=AsyncMock(return_value=("GREEN", {"data_available": False})),
        ),
        # 실제 시계에 기대면 KST 00:00~07:25에 실패한다 — 07:30 이전 알림 시각은 07:30으로 올리기 때문(plans/169 C2·264)
        patch("app.services.rebalancing.alert_check.is_alert_execution_time", return_value=True),
        patch("app.services.rebalancing.alert_check.should_fire_today", return_value=schedule_day),
        patch("app.services.rebalancing.alert_check.today_kst", return_value=TODAY),
        patch("app.services.rebalancing.alert_check.get_durable", side_effect=fake_get),
        patch("app.services.rebalancing.alert_check.set_durable", side_effect=fake_set),
        patch("app.services.rebalancing.alert_check.delete_durable", side_effect=fake_delete),
    ):
        from app.services.rebalancing.alert_check import check_rebalancing_alerts

        await check_rebalancing_alerts(mock_db)
    return mock_email


def _alert(schedule_type="DAILY", mode="NOTIFY"):
    alert = _make_both_alert(uuid.uuid4(), uuid.uuid4(), schedule_type=schedule_type)
    alert.mode = mode
    return alert


@pytest.mark.asyncio
class TestAlertCheckRepeat:
    async def test_first_drift_sends_and_records(self, mock_db):
        alert = _alert()
        store: dict[str, str] = {}
        email = await _run(mock_db, alert, [_item("005930", 6.0)], store)
        email.assert_called_once()
        assert decode_sent(store[drift_alert_sent_key(alert.id)]) == (TODAY, {"DOMESTIC:005930": 6.0})

    async def test_same_drift_as_yesterday_suppressed(self, mock_db):
        """사용자 사례: 매일 09:30 같은 2개 종목 드리프트가 한 달 내내 왔다."""
        alert = _alert()
        key = drift_alert_sent_key(alert.id)
        store = {key: encode_sent({"DOMESTIC:005930": 6.0, "DOMESTIC:000660": -5.5}, date(2026, 12, 22))}
        email = await _run(mock_db, alert, [_item("005930", 6.3), _item("000660", -5.6)], store)
        email.assert_not_called()
        assert alert.last_triggered_at is None
        assert decode_sent(store[key])[0] == date(2026, 12, 22)  # 기록은 지난번 그대로(7일 재알림 기준)

    async def test_old_format_record_still_suppresses(self, mock_db):
        """248 배포분 기록(`KOSPI:…`)이 남아 있어도 같은 이탈이면 보내지 않는다(plans/251)."""
        alert = _alert()
        key = drift_alert_sent_key(alert.id)
        store = {key: encode_sent({"KOSPI:005930": 6.0, "NYSE:SCHD": -6.0}, date(2026, 12, 22))}
        email = await _run(mock_db, alert, [_item("005930", 6.0), _item("SCHD", -6.1, market="NASDAQ")], store)
        email.assert_not_called()

    async def test_new_item_sends(self, mock_db):
        alert = _alert()
        key = drift_alert_sent_key(alert.id)
        store = {key: encode_sent({"DOMESTIC:005930": 6.0}, date(2026, 12, 22))}
        email = await _run(mock_db, alert, [_item("005930", 6.0), _item("000660", -5.5)], store)
        email.assert_called_once()
        assert decode_sent(store[key]) == (TODAY, {"DOMESTIC:005930": 6.0, "DOMESTIC:000660": -5.5})

    async def test_no_drift_clears_record(self, mock_db):
        alert = _alert()
        key = drift_alert_sent_key(alert.id)
        store = {key: encode_sent({"DOMESTIC:005930": 6.0}, date(2026, 12, 22))}
        await _run(mock_db, alert, [_item("005930", 1.0)], store)
        assert key not in store

    async def test_weekly_scheduled_report_not_suppressed(self, mock_db):
        """주간 정기 보고일은 사용자가 고른 주기라 같은 이탈이어도 보낸다."""
        alert = _alert(schedule_type="WEEKLY")
        key = drift_alert_sent_key(alert.id)
        store = {key: encode_sent({"DOMESTIC:005930": 6.0}, date(2026, 12, 22))}
        email = await _run(mock_db, alert, [_item("005930", 6.0)], store, schedule_day=True)
        email.assert_called_once()
        assert key in store
        assert decode_sent(store[key])[0] == date(2026, 12, 22)  # 정기 보고는 기록하지 않는다

    async def test_weekly_alert_drift_on_off_day_suppressed(self, mock_db):
        """BOTH + 주간 일정의 일정 밖 날짜도 매일 이탈을 확인하므로 같은 내용은 억제한다."""
        alert = _alert(schedule_type="WEEKLY")
        key = drift_alert_sent_key(alert.id)
        store = {key: encode_sent({"DOMESTIC:005930": 6.0}, date(2026, 12, 22))}
        email = await _run(mock_db, alert, [_item("005930", 6.0)], store, schedule_day=False)
        email.assert_not_called()

    async def test_schedule_only_daily_report_not_suppressed(self, mock_db):
        """'주기마다 항상'은 매일이어도 무조건 리포트라 같은 이탈이어도 보내고 기록하지 않는다(plans/249)."""
        alert = _alert()
        alert.trigger_condition = "SCHEDULE_ONLY"
        key = drift_alert_sent_key(alert.id)
        store = {key: encode_sent({"DOMESTIC:005930": 6.0}, date(2026, 12, 22))}
        email = await _run(mock_db, alert, [_item("005930", 6.0)], store)
        email.assert_called_once()
        assert decode_sent(store[key])[0] == date(2026, 12, 22)

    async def test_drift_only_daily_suppressed(self, mock_db):
        alert = _alert()
        alert.trigger_condition = "DRIFT_ONLY"
        key = drift_alert_sent_key(alert.id)
        store = {key: encode_sent({"DOMESTIC:005930": 6.0}, date(2026, 12, 22))}
        email = await _run(mock_db, alert, [_item("005930", 6.0)], store)
        email.assert_not_called()

    async def test_auto_mode_untouched(self, mock_db):
        alert = _alert(mode="AUTO")
        key = drift_alert_sent_key(alert.id)
        store = {key: encode_sent({"DOMESTIC:005930": 6.0}, date(2026, 12, 22))}
        with patch(
            "app.services.rebalancing.alert_check.is_alert_blocked_by_market_gate", new=AsyncMock(return_value=False)
        ):
            email = await _run(mock_db, alert, [_item("005930", 6.0)], store)
        email.assert_called_once()
