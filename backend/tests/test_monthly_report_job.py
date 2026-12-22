"""monthly_report Job 테스트."""

import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def _make_user(user_id=None):
    return SimpleNamespace(
        id=user_id or uuid.uuid4(),
        email="user@test.com",
        is_active=True,
    )


def _make_settings(enabled=True, notification_email=None):
    return SimpleNamespace(
        monthly_report_enabled=enabled,
        notification_email=notification_email,
    )


_MOCK_TREND = [
    {"month": "2026-05-01", "total_krw": 48_000_000},
    {"month": "2026-06-01", "total_krw": 50_000_000},
]

_MOCK_SUMMARY = {
    "total_assets_krw": 50_000_000.0,
    "annual_return_pct": 5.0,
    "xirr_pct": 4.8,
    "goal_amount": 100_000_000,
    "goal_achievement_pct": 50.0,
    "annual_deposit_goal": 10_000_000,
    "deposit_achievement_pct": 60.0,
    "annual_dividends_received": 500_000.0,
    "asset_allocation": [],
}


@pytest.fixture(autouse=True)
def _email_configured():
    """발송 경로 테스트는 메일이 설정된 상태를 전제로 한다(미설정 조기 종료는 별도 테스트)."""
    with patch("app.jobs.monthly_report.email_configured", return_value=True):
        yield


@pytest.fixture(autouse=True)
def monthly_trend_mock():
    """월별 추이는 대시보드 요약이 아니라 잡이 직접 읽는다(plans/151 B1)."""
    with patch("app.jobs.monthly_report.get_monthly_trend", new_callable=AsyncMock, return_value=_MOCK_TREND) as m:
        yield m


class TestRunMonthlyReport:
    @pytest.fixture(autouse=True)
    def _fixed_today(self):
        """실행 날짜를 1월이 아닌 날로 고정한다 — 1월엔 지난해 배당·입금을 다시 집계하는데(`_report_year_figures`,
        따로 테스트함) 여기 가짜 세션은 모든 조회에 같은 행을 돌려줘 1월 한 달 내내 실패했다(plans/242).
        1월 경로를 보는 테스트는 안에서 다시 덮어쓴다."""
        with patch("app.jobs.monthly_report.today_kst", return_value=date(2026, 12, 2)):
            yield

    @pytest.mark.asyncio
    async def test_skips_before_aggregation_when_email_not_configured(self):
        """메일 미설정이면 유저 조회·대시보드 집계 전에 끝낸다 — catch-up이 매시간 헛돌지 않게(plans/115 A6)."""
        mock_db = AsyncMock()
        with (
            patch("app.jobs.monthly_report.email_configured", return_value=False),
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock) as summary,
        ):
            from app.jobs.monthly_report import _run_monthly_report

            await _run_monthly_report(mock_db, AsyncMock())

        mock_db.execute.assert_not_called()
        summary.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_users_does_nothing(self):
        """유저 없을 때 이메일 발송하지 않는다."""
        mock_session = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = []
        mock_session.execute = AsyncMock(return_value=execute_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.get_cache_store", new_callable=AsyncMock, return_value=AsyncMock()),
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock) as mock_email,
        ):
            from app.jobs.monthly_report import run_monthly_report

            await run_monthly_report()

        mock_email.assert_not_called()

    @pytest.mark.asyncio
    async def test_skips_disabled_users(self):
        """monthly_report_enabled=False인 유저는 이메일 건너뜀."""
        user = _make_user()
        settings = _make_settings(enabled=False)

        mock_session = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [(user, settings)]
        mock_session.execute = AsyncMock(return_value=execute_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.get_cache_store", new_callable=AsyncMock, return_value=AsyncMock()),
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock) as mock_email,
        ):
            from app.jobs.monthly_report import run_monthly_report

            await run_monthly_report()

        mock_email.assert_not_called()

    @pytest.mark.asyncio
    async def test_sends_report_to_enabled_user(self, monthly_trend_mock):
        """enabled=True 유저에게 이메일 발송."""
        user = _make_user()
        settings = _make_settings(enabled=True, notification_email="notify@test.com")

        mock_session = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [(user, settings)]
        mock_session.execute = AsyncMock(return_value=execute_result)
        mock_session.add = MagicMock()
        mock_session.commit = AsyncMock()
        mock_session.get = AsyncMock(return_value=None)  # dedup 키 없음 → 발송
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.get_cache_store", new_callable=AsyncMock, return_value=AsyncMock()),
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock, return_value=_MOCK_SUMMARY),
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock) as mock_email,
        ):
            from app.jobs.monthly_report import run_monthly_report

            await run_monthly_report()

        mock_email.assert_called_once()
        call_kwargs = mock_email.call_args.kwargs
        assert call_kwargs["to_email"] == "notify@test.com"
        assert call_kwargs["total_assets_krw"] == 50_000_000.0
        monthly_trend_mock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_uses_user_email_as_fallback(self):
        """notification_email 없으면 user.email 사용."""
        user = _make_user()
        settings = _make_settings(enabled=True, notification_email=None)

        mock_session = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [(user, settings)]
        mock_session.execute = AsyncMock(return_value=execute_result)
        mock_session.add = MagicMock()
        mock_session.commit = AsyncMock()
        mock_session.get = AsyncMock(return_value=None)  # dedup 키 없음 → 발송
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.get_cache_store", new_callable=AsyncMock, return_value=AsyncMock()),
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock, return_value=_MOCK_SUMMARY),
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock) as mock_email,
        ):
            from app.jobs.monthly_report import run_monthly_report

            await run_monthly_report()

        mock_email.assert_called_once()
        call_kwargs = mock_email.call_args.kwargs
        assert call_kwargs["to_email"] == user.email

    @pytest.mark.asyncio
    async def test_failure_does_not_stop_other_users(self):
        """한 유저 이메일 발송 실패해도 나머지 유저에게 계속 발송."""
        user1 = _make_user()
        user2 = _make_user()
        settings1 = _make_settings(enabled=True)
        settings2 = _make_settings(enabled=True)

        mock_session = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [(user1, settings1), (user2, settings2)]
        mock_session.execute = AsyncMock(return_value=execute_result)
        mock_session.add = MagicMock()
        mock_session.commit = AsyncMock()
        mock_session.get = AsyncMock(return_value=None)  # dedup 키 없음 → 발송
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        call_count = [0]

        async def failing_email(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] == 1:
                raise Exception("SMTP 오류")

        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.get_cache_store", new_callable=AsyncMock, return_value=AsyncMock()),
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock, return_value=_MOCK_SUMMARY),
            patch("app.jobs.monthly_report.send_monthly_report_email", side_effect=failing_email),
        ):
            from app.jobs.monthly_report import run_monthly_report

            await run_monthly_report()

        assert call_count[0] == 2

    @pytest.mark.asyncio
    async def test_skips_when_already_sent_this_month(self):
        """재시작·misfire로 같은 달 잡이 다시 돌면 이미 보낸 유저에겐 다시 보내지 않는다."""
        user = _make_user()
        settings = _make_settings(enabled=True)

        mock_session = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [(user, settings)]
        mock_session.execute = AsyncMock(return_value=execute_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.get_cache_store", new_callable=AsyncMock, return_value=AsyncMock()),
            patch("app.jobs.monthly_report.claim_durable", new_callable=AsyncMock, return_value=False),
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock) as mock_summary,
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock) as mock_email,
        ):
            from app.jobs.monthly_report import run_monthly_report

            await run_monthly_report()

        mock_summary.assert_not_called()
        mock_email.assert_not_called()

    @pytest.mark.asyncio
    async def test_marks_sent_after_success(self):
        """발송 성공 시 유저+대상월 dedup 키를 이력과 **따로**, 먼저 커밋한다 — 한 커밋으로 묶으면 그 커밋 실패 시
        30분 선점만 남아 catch-up이 다시 보낸다(plans/156 A6)."""
        user = _make_user()
        settings = _make_settings(enabled=True)

        mock_session = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [(user, settings)]
        mock_session.execute = AsyncMock(return_value=execute_result)
        mock_session.add = MagicMock()
        mock_session.commit = AsyncMock()
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.get_cache_store", new_callable=AsyncMock, return_value=AsyncMock()),
            patch("app.jobs.monthly_report.claim_durable", new_callable=AsyncMock, return_value=True) as mock_claim,
            patch("app.jobs.monthly_report.delete_durable", new_callable=AsyncMock) as mock_delete,
            patch("app.jobs.monthly_report.set_durable", new_callable=AsyncMock) as mock_set,
            patch("app.jobs.monthly_report.today_kst", return_value=date(2026, 1, 1)),
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock, return_value=_MOCK_SUMMARY),
            patch("app.jobs.monthly_report.get_net_deposits_for_year", new_callable=AsyncMock, return_value=0.0),
            patch("app.jobs.monthly_report.get_annual_dividends_received", new_callable=AsyncMock, return_value=0.0),
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock, return_value=True),
        ):
            from app.jobs.monthly_report import run_monthly_report

            await run_monthly_report()

        mock_set.assert_awaited_once()
        key = mock_set.await_args.args[1]
        assert key.endswith(f"monthly_report:sent:{user.id}:2025-12")
        assert mock_set.await_args.kwargs.get("commit", True) is True
        # 발송 전에 짧은 TTL로 선점하고, 성공하면 전체 TTL로 덮는다(plans/122 A4)
        assert mock_claim.await_args.args[1] == key
        mock_delete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_history_commit_failure_keeps_sent_mark(self):
        """인앱 이력 커밋이 실패해도 발송 확정은 이미 커밋돼 catch-up이 같은 리포트를 다시 보내지 않는다."""
        user = _make_user()
        settings = _make_settings(enabled=True)

        mock_session = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [(user, settings)]
        mock_session.execute = AsyncMock(return_value=execute_result)
        mock_session.add = MagicMock()

        async def commit():
            if mock_session.add.called:  # 이력 행을 넣은 뒤의 커밋만 실패
                raise RuntimeError("db blip")

        mock_session.commit = AsyncMock(side_effect=commit)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.get_cache_store", new_callable=AsyncMock, return_value=AsyncMock()),
            patch("app.jobs.monthly_report.claim_durable", new_callable=AsyncMock, return_value=True),
            patch("app.jobs.monthly_report.delete_durable", new_callable=AsyncMock) as mock_delete,
            patch("app.jobs.monthly_report.set_durable", new_callable=AsyncMock) as mock_set,
            patch("app.jobs.monthly_report.today_kst", return_value=date(2026, 1, 1)),
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock, return_value=_MOCK_SUMMARY),
            patch("app.jobs.monthly_report.get_net_deposits_for_year", new_callable=AsyncMock, return_value=0.0),
            patch("app.jobs.monthly_report.get_annual_dividends_received", new_callable=AsyncMock, return_value=0.0),
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock, return_value=True),
        ):
            from app.jobs.monthly_report import run_monthly_report

            await run_monthly_report()  # 유저 실패는 run_per_user가 격리

        mock_set.assert_awaited_once()
        mock_delete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_confirm_claim_retries_once(self):
        from app.jobs import monthly_report as mr

        mock_session = AsyncMock()
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)
        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch(
                "app.jobs.monthly_report.set_durable", new_callable=AsyncMock, side_effect=[RuntimeError("x"), None]
            ) as mock_set,
        ):
            await mr._confirm_claim("k")
        assert mock_set.await_count == 2

    @pytest.mark.asyncio
    async def test_releases_claim_when_send_fails(self):
        """발송 실패면 선점을 풀어 catch-up 잡이 다시 보낼 수 있게 한다."""
        user = _make_user()
        settings = _make_settings(enabled=True)

        mock_session = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [(user, settings)]
        mock_session.execute = AsyncMock(return_value=execute_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs._job_helpers.get_cache_store", new_callable=AsyncMock, return_value=AsyncMock()),
            patch("app.jobs.monthly_report.claim_durable", new_callable=AsyncMock, return_value=True),
            patch("app.jobs.monthly_report.delete_durable", new_callable=AsyncMock) as mock_delete,
            patch("app.jobs.monthly_report.set_durable", new_callable=AsyncMock) as mock_set,
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock, return_value=_MOCK_SUMMARY),
            patch("app.jobs.monthly_report.get_net_deposits_for_year", new_callable=AsyncMock, return_value=0.0),
            patch("app.jobs.monthly_report.get_annual_dividends_received", new_callable=AsyncMock, return_value=0.0),
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock, return_value=False),
        ):
            from app.jobs.monthly_report import run_monthly_report

            await run_monthly_report()

        mock_delete.assert_awaited_once()
        mock_set.assert_not_awaited()


class TestPrevMonthLabel:
    def test_january_returns_december_of_prev_year(self):
        from datetime import date

        from app.jobs.monthly_report import _prev_month_label

        result = _prev_month_label(date(2026, 1, 15))
        assert result == "2025년 12월"

    def test_other_month_returns_prev_month(self):
        from datetime import date

        from app.jobs.monthly_report import _prev_month_label

        result = _prev_month_label(date(2026, 6, 1))
        assert result == "2026년 5월"


class TestMomChange:
    _TREND = [
        {"month": "2026-08-01", "total_krw": 40_000_000},
        {"month": "2026-09-01", "total_krw": 50_000_000},
    ]

    def test_compares_report_month_with_previous_month(self):
        from app.jobs.monthly_report import _mom_change

        change, pct = _mom_change(self._TREND, "2026-09")
        assert change == 10_000_000
        assert pct == pytest.approx(25.0)

    def test_ignores_partial_current_month_entry(self):
        """발송(1일) 전에 당월 스냅샷이 생겨도 당월 부분합과 비교하지 않는다."""
        from app.jobs.monthly_report import _mom_change

        trend = [*self._TREND, {"month": "2026-10-01", "total_krw": 3_000_000}]
        change, pct = _mom_change(trend, "2026-09")
        assert change == 10_000_000
        assert pct == pytest.approx(25.0)

    def test_none_when_report_month_or_previous_missing(self):
        from app.jobs.monthly_report import _mom_change

        assert _mom_change(self._TREND, "2026-07") == (None, None)
        assert _mom_change(self._TREND, "2026-08") == (None, None)
        assert _mom_change([], "2026-09") == (None, None)

    def test_pct_none_when_previous_zero(self):
        from app.jobs.monthly_report import _mom_change

        trend = [{"month": "2026-08-01", "total_krw": 0}, {"month": "2026-09-01", "total_krw": 1_000}]
        assert _mom_change(trend, "2026-09") == (1_000, None)


class TestReportYearFigures:
    """1월 초 12월 리포트는 새해가 아니라 리포트 대상 연도의 연간 배당·입금 달성률을 보여야 한다."""

    @pytest.mark.asyncio
    async def test_same_year_uses_dashboard_values(self):
        from app.jobs import monthly_report as job

        with (
            patch.object(job, "today_kst", return_value=date(2026, 7, 1)),
            patch.object(job, "get_net_deposits_for_year", new_callable=AsyncMock) as deposits,
            patch.object(job, "get_annual_dividends_received", new_callable=AsyncMock) as dividends,
        ):
            figures = await job._report_year_figures(uuid.uuid4(), AsyncMock(), _MOCK_SUMMARY, 2026)

        assert figures == {"annual_dividends_received": 500_000.0, "deposit_achievement_pct": 60.0}
        deposits.assert_not_awaited()
        dividends.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_january_report_uses_previous_year(self):
        from app.jobs import monthly_report as job

        with (
            patch.object(job, "today_kst", return_value=date(2026, 1, 1)),
            patch.object(job, "get_net_deposits_for_year", new_callable=AsyncMock, return_value=12_000_000.0) as dep,
            patch.object(job, "get_annual_dividends_received", new_callable=AsyncMock, return_value=1_800_000.0) as div,
        ):
            figures = await job._report_year_figures(uuid.uuid4(), AsyncMock(), _MOCK_SUMMARY, 2025)

        assert figures == {"annual_dividends_received": 1_800_000.0, "deposit_achievement_pct": 120.0}
        assert dep.await_args.args[2] == 2025
        assert div.await_args.args[2] == 2025

    @pytest.mark.asyncio
    async def test_previous_year_without_deposit_goal(self):
        from app.jobs import monthly_report as job

        summary = {**_MOCK_SUMMARY, "annual_deposit_goal": None}
        with (
            patch.object(job, "today_kst", return_value=date(2026, 1, 2)),
            patch.object(job, "get_net_deposits_for_year", new_callable=AsyncMock, return_value=5_000_000.0),
            patch.object(job, "get_annual_dividends_received", new_callable=AsyncMock, return_value=0.0),
        ):
            figures = await job._report_year_figures(uuid.uuid4(), AsyncMock(), summary, 2025)

        assert figures["deposit_achievement_pct"] is None


class TestMomBreakdown:
    """전월 대비 = 순입금 + 시장 손익 (plans/212 D4)."""

    def test_month_bounds(self):
        from app.jobs.monthly_report import _month_bounds

        assert _month_bounds("2026-11") == (date(2026, 11, 1), date(2026, 12, 1))
        assert _month_bounds("2026-12") == (date(2026, 12, 1), date(2027, 1, 1))
        assert _month_bounds("2028-02") == (date(2028, 2, 1), date(2028, 3, 1))

    @pytest.mark.asyncio
    async def test_net_deposit_of_report_month_is_passed(self, monthly_trend_mock):
        from app.jobs.monthly_report import _build_and_send

        monthly_trend_mock.return_value = [
            {"month": "2026-10-01", "total_krw": 48_000_000},
            {"month": "2026-11-01", "total_krw": 50_000_000},
        ]
        mock_session = AsyncMock()
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)
        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock, return_value=_MOCK_SUMMARY),
            patch(
                "app.jobs.monthly_report._report_year_figures",
                new_callable=AsyncMock,
                return_value={"annual_dividends_received": 0.0, "deposit_achievement_pct": None},
            ),
            patch(
                "app.jobs.monthly_report.get_net_deposits_between", new_callable=AsyncMock, return_value=1_500_000.0
            ) as net,
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock) as mock_email,
        ):
            await _build_and_send(_make_user(), "a@test.com", "2026년 11월", "2026-11", AsyncMock())

        assert net.await_args.args[2:] == (date(2026, 11, 1), date(2026, 12, 1))
        kwargs = mock_email.call_args.kwargs
        assert kwargs["mom_change_krw"] == 2_000_000
        assert kwargs["mom_net_deposit_krw"] == 1_500_000.0

    @pytest.mark.asyncio
    async def test_no_mom_change_skips_net_deposit_query(self, monthly_trend_mock):
        from app.jobs.monthly_report import _build_and_send

        monthly_trend_mock.return_value = [{"month": "2026-11-01", "total_krw": 50_000_000}]
        mock_session = AsyncMock()
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)
        with (
            patch("app.jobs.monthly_report.AsyncSessionLocal", return_value=mock_session),
            patch("app.jobs.monthly_report.get_dashboard_summary", new_callable=AsyncMock, return_value=_MOCK_SUMMARY),
            patch(
                "app.jobs.monthly_report._report_year_figures",
                new_callable=AsyncMock,
                return_value={"annual_dividends_received": 0.0, "deposit_achievement_pct": None},
            ),
            patch("app.jobs.monthly_report.get_net_deposits_between", new_callable=AsyncMock) as net,
            patch("app.jobs.monthly_report.send_monthly_report_email", new_callable=AsyncMock) as mock_email,
        ):
            await _build_and_send(_make_user(), "a@test.com", "2026년 11월", "2026-11", AsyncMock())

        net.assert_not_awaited()
        assert mock_email.call_args.kwargs["mom_net_deposit_krw"] is None
