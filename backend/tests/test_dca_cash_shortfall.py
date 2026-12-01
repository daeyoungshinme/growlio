"""정기 적립식 자동매수 예수금 부족 사전 알림 — 잡(jobs/dca_cash_shortfall)과 판정(services/dca_cash_shortfall_service).

계획 37 E5.
"""

from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.jobs import dca_cash_shortfall as job
from app.services import dca_cash_shortfall_service as svc


def _alert(day=25):
    return SimpleNamespace(
        id=uuid.uuid4(),
        schedule_type="MONTHLY",
        schedule_day_of_month=day,
        schedule_day_of_week=None,
        trigger_condition="SCHEDULE_ONLY",
        mode="AUTO",
        strategy="BUY_ONLY",
        last_triggered_at=None,
    )


def _portfolio(markets=("KOSPI",)):
    return SimpleNamespace(name="성장 적립", items=[SimpleNamespace(market=m) for m in markets])


def _account(deposit_krw=300_000.0, deposit_usd=None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        name="키움 연금",
        deposit_krw=deposit_krw,
        deposit_usd=deposit_usd,
        last_synced_at=None,
        is_active=True,
    )


def _user():
    return SimpleNamespace(id=uuid.uuid4(), email="u@test.com")


def _settings(monthly=1_000_000.0):
    return SimpleNamespace(monthly_deposit_amount=monthly, notification_email=None, fcm_token="tok")


def _db(rows):
    db = MagicMock()
    result = MagicMock()
    result.all.return_value = rows
    db.execute = AsyncMock(return_value=result)
    return db


def _session_factory():
    """알림별 `AsyncSessionLocal()` — async with 진입 시 새 세션 mock을 돌려준다."""

    def _make():
        cm = MagicMock()
        session = MagicMock()
        session.rollback = AsyncMock()
        cm.__aenter__ = AsyncMock(return_value=session)
        cm.__aexit__ = AsyncMock(return_value=False)
        return cm

    return MagicMock(side_effect=_make)


async def _run(rows, today, *, durable=None, usd_krw=1400.0, dispatch=None, release=None):
    dispatch = dispatch or AsyncMock(return_value=True)
    with (
        patch.object(job, "AsyncSessionLocal", new=_session_factory()),
        patch.object(svc, "today_kst", return_value=today),
        # 이미 보낸(또는 다른 실행 주체가 선점한) 실행일이면 선점 실패
        patch.object(job, "claim_durable", new=AsyncMock(return_value=durable is None)),
        patch.object(job, "delete_durable", new=release or AsyncMock()),
        patch.object(job, "dispatch_dual_channel_alert", new=dispatch),
        patch.object(svc, "fetch_usd_krw", new=AsyncMock(return_value=usd_krw)),
    ):
        await job._run_dca_cash_shortfall_check(_db(rows), MagicMock())
    return dispatch


@pytest.mark.asyncio
async def test_notifies_when_cash_below_monthly_amount_within_window():
    rows = [(_alert(25), _portfolio(), _account(300_000), _user(), _settings(1_000_000))]
    dispatch = await _run(rows, date(2026, 11, 23))  # 25일(수)까지 2일

    dispatch.assert_awaited_once()
    kwargs = dispatch.await_args.kwargs
    assert kwargs["alert_type"] == "DCA_CASH_SHORTFALL"
    assert kwargs["push_type"] == "DCA_CASH_SHORTFALL"
    assert "11월 25일(수)" in kwargs["push_body"]
    assert "700,000원 부족" in kwargs["push_body"]


@pytest.mark.parametrize("today", [date(2026, 11, 20), date(2026, 11, 25)])
@pytest.mark.asyncio
async def test_no_notice_outside_window(today):
    """실행일 4일 이상 전이거나 당일(다음 실행일은 다음 달)이면 알리지 않는다."""
    rows = [(_alert(25), _portfolio(), _account(0), _user(), _settings())]
    dispatch = await _run(rows, today)
    dispatch.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_notice_when_cash_is_enough():
    rows = [(_alert(25), _portfolio(), _account(1_200_000), _user(), _settings(1_000_000))]
    dispatch = await _run(rows, date(2026, 11, 24))
    dispatch.assert_not_awaited()


@pytest.mark.asyncio
async def test_dedup_skips_already_notified_run_date():
    rows = [(_alert(25), _portfolio(), _account(0), _user(), _settings())]
    dispatch = await _run(rows, date(2026, 11, 24), durable="1")
    dispatch.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_send_releases_claim():
    """plans/163 A4 — 두 채널 모두 실패하면 선점을 풀어 다음 실행(보충·백업)이 다시 보낸다."""
    rows = [(_alert(25), _portfolio(), _account(0), _user(), _settings())]
    release = AsyncMock()
    await _run(rows, date(2026, 11, 24), dispatch=AsyncMock(return_value=False), release=release)
    release.assert_awaited_once()
    assert release.await_args.args[1] == job._dedup_key(rows[0][0].id, date(2026, 11, 25))


@pytest.mark.asyncio
async def test_job_skips_outside_notice_hours():
    with (
        patch.object(job, "within_kst_hours", return_value=False),
        patch.object(job, "run_alert_job", new=AsyncMock()) as run,
    ):
        await job.run_dca_cash_shortfall_check()
    run.assert_not_awaited()


@pytest.mark.asyncio
async def test_one_alert_failure_does_not_block_following_alerts():
    """알림마다 세션이 분리돼 한 건의 DB 오류가 뒤 알림을 막지 않는다 (docs/plans/39 N3)."""
    rows = [(_alert(25), _portfolio(), _account(0), _user(), _settings()) for _ in range(2)]
    dispatch = AsyncMock(side_effect=[RuntimeError("db down"), True])
    with patch.object(job, "report_job_failure") as report:
        await _run(rows, date(2026, 11, 24), dispatch=dispatch)

    assert dispatch.await_count == 2
    report.assert_called_once()


@pytest.mark.asyncio
async def test_weekend_run_date_uses_rolled_monday():
    """2026-10-25(일) 지정 → 실제 실행 10/26(월) 기준으로 1~3일 전(10/23 금)에 알린다."""
    rows = [(_alert(25), _portfolio(), _account(0), _user(), _settings())]
    dispatch = await _run(rows, date(2026, 10, 23))
    dispatch.assert_awaited_once()
    assert "10월 26일(월)" in dispatch.await_args.kwargs["push_body"]


@pytest.mark.parametrize(
    ("cash", "expected", "short"),
    [(5_000, None, True), (50_000, None, False), (999_999, 1_000_000, True), (1_000_000, 1_000_000, False)],
)
def test_is_cash_short(cash, expected, short):
    """월 적립액 미설정이면 1만원 미만(사실상 빈 계좌)일 때만 부족으로 본다."""
    assert svc.is_cash_short(cash, expected) is short


def test_usd_counted_only_when_portfolio_has_overseas_items():
    account = _account(deposit_krw=100_000, deposit_usd=100)
    assert svc.account_cash_krw(account, _portfolio(("KOSPI",)), 1400.0) == 100_000
    assert svc.account_cash_krw(account, _portfolio(("KOSPI", "NASDAQ")), 1400.0) == 240_000


def test_email_template_shows_shortfall_and_run_date():
    from app.services.notifications.email_templates import dca_cash_shortfall_template

    subject, html = dca_cash_shortfall_template(
        "성장 적립", "키움 연금", "11월 25일(수)", 300_000, 1_000_000, "11/23 18:00"
    )
    assert "11월 25일(수)" in subject
    assert "700,000 원" in html
    assert "11/23 18:00 동기화 기준" in html


# ── 정액 모드(plans/120) — 알림마다 원화·달러 따로 ───────────────────


def _fixed_alert(amount=1_000_000.0):
    alert = _alert()
    alert.dca_amount_krw = amount
    return alert


def _weighted_portfolio():
    return SimpleNamespace(
        name="해외 적립",
        items=[
            SimpleNamespace(ticker="A", market="KOSPI", weight=50, group_key=None, members=[]),
            SimpleNamespace(ticker="VOO", market="NYSE", weight=50, group_key=None, members=[]),
        ],
    )


@pytest.mark.asyncio
async def test_fixed_amount_notifies_fx_needed_even_with_plenty_of_krw():
    account = _account(deposit_krw=5_000_000.0, deposit_usd=10.0)
    account.tax_type = "GENERAL"
    rows = [(_fixed_alert(), _weighted_portfolio(), account, _user(), _settings(monthly=None))]
    dispatch = await _run(rows, date(2026, 11, 23))

    dispatch.assert_awaited_once()
    kwargs = dispatch.await_args.kwargs
    assert kwargs["push_title"] == "자동매수 전 달러를 환전해주세요"
    assert "환전 필요" in kwargs["push_body"]


@pytest.mark.asyncio
async def test_fixed_amount_ignores_user_monthly_total():
    """정액 알림은 사용자 월 적립액 합산 판정과 섞지 않는다 — 원화·달러 모두 충분하면 알림 없음."""
    account = _account(deposit_krw=600_000.0, deposit_usd=400.0)
    account.tax_type = "GENERAL"
    rows = [(_fixed_alert(), _weighted_portfolio(), account, _user(), _settings(monthly=50_000_000.0))]
    dispatch = await _run(rows, date(2026, 11, 23))
    dispatch.assert_not_awaited()


# ── 키움 원화주문 계좌(plans/129 A1) — 달러 부족분은 원화로 결제 ──────


def _krw_order_account(deposit_krw, deposit_usd=0.0):
    account = _account(deposit_krw=deposit_krw, deposit_usd=deposit_usd)
    account.tax_type = "GENERAL"
    account.asset_type = "STOCK_KIWOOM"
    account.krw_overseas_order = True
    return account


@pytest.mark.asyncio
async def test_krw_order_account_no_fx_notice_when_krw_covers_overseas_share():
    """달러 0이어도 원화가 국내 몫 + 해외 몫(여유 3%)을 덮으면 알림 없음 — 예전엔 '환전 필요'가 갔다."""
    account = _krw_order_account(deposit_krw=1_100_000.0)
    rows = [(_fixed_alert(), _weighted_portfolio(), account, _user(), _settings(monthly=None))]
    dispatch = await _run(rows, date(2026, 11, 23))
    dispatch.assert_not_awaited()


@pytest.mark.asyncio
async def test_krw_order_account_flags_krw_short_for_overseas_share():
    """원화가 국내 몫(50만)은 넘지만 해외 몫까지는 못 덮으면 원화 부족 — 달러 환전 문구는 없다."""
    account = _krw_order_account(deposit_krw=700_000.0)
    rows = [(_fixed_alert(), _weighted_portfolio(), account, _user(), _settings(monthly=None))]
    dispatch = await _run(rows, date(2026, 11, 23))

    dispatch.assert_awaited_once()
    body = dispatch.await_args.kwargs["push_body"]
    assert "환전 필요" not in body
    assert "원 부족" in body


def test_krw_order_account_uses_held_usd_first():
    """보유 달러로 채우는 몫은 원화 필요액에 더하지 않는다."""
    account = _krw_order_account(deposit_krw=520_000.0, deposit_usd=400.0)
    sf = svc._fixed_amount_shortfall(
        _fixed_alert(), _weighted_portfolio(), account, _user(), None, date(2026, 11, 25), date(2026, 11, 23), 1250.0
    )
    assert sf is None  # 해외 몫 50만 = $400 → 달러로 전부, 원화는 국내 몫 50만만


def test_krw_order_account_without_live_rate_skips_only_overseas_share():
    """실환율이 없으면 해외 몫 원화 환산만 모른다 — 국내 몫(50만)을 못 덮는 원화 부족은 그대로 알린다(plans/132 A3)."""
    covered = _krw_order_account(deposit_krw=500_000.0)
    sf = svc._fixed_amount_shortfall(
        _fixed_alert(), _weighted_portfolio(), covered, _user(), None, date(2026, 11, 25), date(2026, 11, 23), None
    )
    assert sf is None

    short = _krw_order_account(deposit_krw=0.0)
    sf = svc._fixed_amount_shortfall(
        _fixed_alert(), _weighted_portfolio(), short, _user(), None, date(2026, 11, 25), date(2026, 11, 23), None
    )
    assert sf is not None
