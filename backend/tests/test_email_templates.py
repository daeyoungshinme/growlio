"""email_templates.py 단위 테스트 — 순수 함수이므로 외부 의존 없음."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from app.services.notifications.email_templates import (
    exchange_rate_alert_template,
    market_signal_change_template,
    rebalancing_alert_template,
    rebalancing_plan_pending_template,
    stock_price_alert_template,
)


class TestExchangeRateAlertTemplate:
    def test_returns_subject_and_html_tuple(self):
        subject, html = exchange_rate_alert_template(target_rate=1300.0, direction="BELOW", current_rate=1295.5)
        assert isinstance(subject, str)
        assert isinstance(html, str)

    def test_subject_contains_target_rate(self):
        subject, _ = exchange_rate_alert_template(target_rate=1300.0, direction="BELOW", current_rate=1295.0)
        assert "1,300" in subject

    def test_below_direction_label(self):
        subject, html = exchange_rate_alert_template(target_rate=1300.0, direction="BELOW", current_rate=1295.0)
        assert "이하" in subject
        assert "이하" in html

    def test_above_direction_label(self):
        subject, html = exchange_rate_alert_template(target_rate=1400.0, direction="ABOVE", current_rate=1405.0)
        assert "이상" in subject
        assert "이상" in html

    def test_html_contains_current_rate(self):
        _, html = exchange_rate_alert_template(target_rate=1300.0, direction="BELOW", current_rate=1295.55)
        assert "1,295.55" in html

    def test_html_is_nonempty(self):
        _, html = exchange_rate_alert_template(1300.0, "BELOW", 1295.0)
        assert len(html) > 100


class TestRebalancingAlertTemplate:
    def test_drift_alert_subject_format(self):
        subject, _ = rebalancing_alert_template(
            portfolio_name="성장형",
            threshold_pct=5.0,
            items_to_show=[],
            drifting_count=2,
            is_scheduled_report=False,
        )
        assert "성장형" in subject
        assert "비중 이탈 감지" in subject

    def test_scheduled_report_subject(self):
        subject, _ = rebalancing_alert_template(
            portfolio_name="안정형",
            threshold_pct=5.0,
            items_to_show=[],
            drifting_count=0,
            is_scheduled_report=True,
            schedule_type="WEEKLY",
        )
        assert "안정형" in subject
        assert "매주" in subject

    def test_html_contains_portfolio_name(self):
        _, html = rebalancing_alert_template(
            portfolio_name="내포트폴리오",
            threshold_pct=3.0,
            items_to_show=[],
            drifting_count=1,
        )
        assert "내포트폴리오" in html

    def test_relative_threshold_rule_and_row_highlight(self):
        """상대 기준(plans/136)이 켜지면 문구에 함께 적고, 상대 기준으로만 이탈한 행도 강조한다."""
        small = SimpleNamespace(
            ticker="AAA",
            name="작은 종목",
            target_weight_pct=5.0,
            current_weight_pct=2.0,
            weight_diff_pct=3.0,
            diff_krw=30000.0,
        )
        _, html_on = rebalancing_alert_template("P", 5.0, [small], 1, relative_threshold_pct=25.0)
        _, html_off = rebalancing_alert_template("P", 5.0, [small], 1)
        assert "목표 대비 25%" in html_on
        assert "background:#fffbeb;" in html_on
        assert "background:#fffbeb;" not in html_off

    def test_html_is_nonempty(self):
        _, html = rebalancing_alert_template("P", 5.0, [], 0)
        assert len(html) > 100

    def test_composite_triggered_without_drift_uses_dedicated_heading(self):
        """복합신호는 특정 포트폴리오가 아닌 계정 전체 기준이므로 제목에 포트폴리오명을 넣지 않는다."""
        subject, html = rebalancing_alert_template(
            portfolio_name="복합신호포트폴리오",
            threshold_pct=5.0,
            items_to_show=[],
            drifting_count=0,
            is_composite_triggered=True,
            composite_reason="시장 위험 신호가 RED 단계입니다",
        )
        assert "점검 권장" in subject
        assert "복합신호포트폴리오" not in subject
        assert "시장 위험 신호가 RED 단계입니다" in html

    def test_composite_triggered_with_drift_uses_normal_drift_heading(self):
        """drift가 있으면 복합신호 여부와 무관하게 기존 '비중 이탈 감지' 문구를 사용한다."""
        subject, _ = rebalancing_alert_template(
            portfolio_name="P",
            threshold_pct=5.0,
            items_to_show=[],
            drifting_count=2,
            is_composite_triggered=True,
            composite_reason="시장 위험 신호가 RED 단계입니다",
        )
        assert "비중 이탈 감지" in subject

    def test_composite_triggered_false_uses_normal_heading(self):
        subject, _ = rebalancing_alert_template(
            portfolio_name="P",
            threshold_pct=5.0,
            items_to_show=[],
            drifting_count=0,
            is_scheduled_report=True,
        )
        assert "점검 권장" not in subject

    def test_composite_triggered_footer_mentions_daily_cap_and_settings(self):
        """복합신호 전용 분기는 포트폴리오 스케줄과 무관하므로 '하루 1회' + 설정 경로를 안내해야 한다."""
        _, html = rebalancing_alert_template(
            portfolio_name="P",
            threshold_pct=5.0,
            items_to_show=[],
            drifting_count=0,
            is_composite_triggered=True,
            composite_reason="시장 위험 신호가 RED 단계입니다",
        )
        assert "하루 1회" in html
        assert "알림 설정 &gt; 시장 모니터링" in html

    def test_scheduled_footer_unchanged_for_non_composite(self):
        _, html = rebalancing_alert_template(
            portfolio_name="P",
            threshold_pct=5.0,
            items_to_show=[],
            drifting_count=2,
            is_scheduled_report=True,
            schedule_type="WEEKLY",
        )
        assert "이 알림은 매주 발송됩니다" in html

    def test_no_app_link_renders_no_cta_button(self):
        _, html = rebalancing_alert_template("P", 5.0, [], 0)
        assert "앱에서 확인하기" not in html

    def test_app_link_renders_cta_button(self):
        _, html = rebalancing_alert_template(
            portfolio_name="P",
            threshold_pct=5.0,
            items_to_show=[],
            drifting_count=2,
            app_link="https://app.growlio.example/rebalancing?rtab=%EC%A7%84%EB%8B%A8",
        )
        assert "앱에서 확인하기" in html
        assert "https://app.growlio.example/rebalancing?rtab=%EC%A7%84%EB%8B%A8" in html


class TestMarketSignalChangeTemplate:
    def test_returns_subject_and_html_tuple(self):
        subject, html = market_signal_change_template("GREEN", "YELLOW", "시장 변동성이 확대되는 국면입니다")
        assert isinstance(subject, str)
        assert isinstance(html, str)
        assert "안정" in subject
        assert "주의" in subject

    def test_footer_explains_frequency_and_settings_path(self):
        _, html = market_signal_change_template("GREEN", "RED", "시장 위험 신호가 높은 국면입니다")
        assert "등급이 바뀔 때마다" in html
        assert "1시간 간격" in html
        assert "알림 설정 &gt; 시장 모니터링" in html


class TestStockPriceAlertTemplate:
    def test_returns_tuple(self):
        subject, html = stock_price_alert_template(
            ticker="005930",
            name="삼성전자",
            target_price=80000.0,
            current_price=80500.0,
            direction="ABOVE",
        )
        assert isinstance(subject, str)
        assert isinstance(html, str)

    def test_subject_contains_ticker_and_name(self):
        subject, _ = stock_price_alert_template(
            ticker="AAPL",
            name="Apple",
            target_price=150.0,
            current_price=148.0,
            direction="BELOW",
        )
        assert "AAPL" in subject
        assert "Apple" in subject

    def test_direction_label_in_subject(self):
        subject, _ = stock_price_alert_template(
            ticker="005930",
            name="삼성전자",
            target_price=70000.0,
            current_price=68000.0,
            direction="BELOW",
        )
        assert "이하" in subject


class TestRebalancingPlanPendingTemplate:
    """매수/매도 leg가 서로 독립적으로 존재할 수 있음(둘 중 하나만 있는 플랜도 유효) — 각 섹션은
    해당 leg가 있을 때만 렌더링되어야 한다. buy leg가 없을 때 buy_deadline_at=None으로 인한
    크래시가 없는지가 핵심 회귀 방지 포인트."""

    def _item(self, ticker="005930"):
        return SimpleNamespace(
            ticker=ticker, name="삼성전자", market="KOSPI", quantity=5, order_type="MARKET", limit_price=None
        )

    def _section(self, market="KR", ticker="005930", link="https://growlio.app/rebalancing/plan-confirm?token=t"):
        return {
            "market": market,
            "items": [self._item(ticker)],
            "deadline_at": datetime.now(UTC),
            "link": link,
        }

    def test_sell_only_plan_renders_without_buy_section(self):
        subject, html = rebalancing_plan_pending_template(
            portfolio_name="성장 포트폴리오",
            account_name="증권계좌",
            buy_sections=[],
            sell_sections=[self._section(link="https://growlio.app/rebalancing/plan-confirm?token=sell-token")],
        )

        assert "매도" in subject
        assert "매수" not in subject
        assert "매수 주문" not in html
        assert "매수 취소하기" not in html
        assert "매도 확인하러 가기" in html

    def test_buy_only_plan_renders_without_sell_section(self):
        subject, html = rebalancing_plan_pending_template(
            portfolio_name="성장 포트폴리오",
            account_name=None,
            buy_sections=[self._section(link="https://growlio.app/rebalancing/plan-confirm?token=buy-token")],
            sell_sections=[],
        )

        assert "매수" in subject
        assert "매도" not in subject
        assert "매수 취소하기" in html
        assert "매도 확인하러 가기" not in html

    def test_both_legs_present_renders_both_sections(self):
        subject, html = rebalancing_plan_pending_template(
            portfolio_name="성장 포트폴리오",
            account_name=None,
            buy_sections=[
                self._section("KR", "005930", "https://growlio.app/rebalancing/plan-confirm?token=buy-token")
            ],
            sell_sections=[
                self._section("KR", "000660", "https://growlio.app/rebalancing/plan-confirm?token=sell-token")
            ],
        )

        assert "매수/매도" in subject
        assert "매수 취소하기" in html
        assert "매도 확인하러 가기" in html

    def test_mixed_kr_us_legs_render_separate_sections_with_market_labels(self):
        subject, html = rebalancing_plan_pending_template(
            portfolio_name="성장 포트폴리오",
            account_name=None,
            buy_sections=[
                self._section("KR", "005930", "https://growlio.app/rebalancing/plan-confirm?token=buy-kr"),
                self._section("US", "AAPL", "https://growlio.app/rebalancing/plan-confirm?token=buy-us"),
            ],
            sell_sections=[],
        )

        assert "매수" in subject
        assert "매수 주문 (국내)" in html
        assert "매수 주문 (미국)" in html
        assert "token=buy-kr" in html
        assert "token=buy-us" in html


class TestUserProvidedNamesAreEscaped:
    """plans/126 D3 — 사용자가 지은 이름(항목·포트폴리오·계좌)은 HTML 본문에서 이스케이프하고 제목은 그대로 둔다."""

    def test_fx_need_name_escaped_in_html_not_subject(self):
        subject, html = exchange_rate_alert_template(
            target_rate=1380.0, direction="BELOW", current_rate=1379.0, planned_usd=300.0, plan_label="<b>도쿄</b>"
        )
        assert "&lt;b&gt;도쿄&lt;/b&gt;" in html
        assert "<b>도쿄</b>" not in html
        assert "<b>도쿄</b>" in subject

    def test_portfolio_name_escaped_in_kv_rows(self):
        from app.services.notifications.email_templates import rebalancing_plan_execution_failed_template

        _, html = rebalancing_plan_execution_failed_template("A&B <코어>", "BUY", None)
        assert "A&amp;B &lt;코어&gt;" in html

    def test_failure_reason_is_escaped(self):
        from app.services.notifications.email_templates import rebalancing_plan_execution_failed_template

        _, html = rebalancing_plan_execution_failed_template("코어", "BUY", "<script>x</script>")
        assert "<script>" not in html

    def test_outcome_unknown_asks_to_check_before_rerun(self):
        """결과 유실 leg는 '체결 안 됨·직접 실행'이 아니라 체결 내역 확인을 먼저 요청한다 (plans/156 A3)."""
        from app.services.notifications.email_templates import rebalancing_plan_execution_failed_template

        subject, html = rebalancing_plan_execution_failed_template("코어", "SELL", "확인 못 함", outcome_unknown=True)
        assert "결과 확인 필요" in subject
        assert "체결되지 않았습니다" not in html
        assert "직접 리밸런싱을 실행" not in html
        assert "다시 실행하기 전에" in html


def test_stock_price_alert_template_usd():
    """달러 목표가 알림은 메일도 달러로 보인다(plans/189)."""
    from app.services.notifications.email_templates import stock_price_alert_template

    subject, html = stock_price_alert_template("SCHD", "SCHD", 27.5, 27.2, "BELOW", "USD")
    assert "$27.50" in subject
    assert "$27.20" in html
    assert "원" not in subject.split("—")[1]


class TestMonthlyReportPnlColors:
    """월간 리포트 손익 색은 앱과 같은 한국 관례 — 수익 빨강·손실 파랑 (plans/212 B1)."""

    @staticmethod
    def _render(sign: float) -> str:
        from app.services.notifications.email_templates import monthly_report_template

        _, html = monthly_report_template(
            report_month="2026-11",
            total_assets_krw=100_000_000,
            mom_change_krw=1_000_000 * sign,
            mom_change_pct=1.0 * sign,
            annual_return_pct=5.0 * sign,
            xirr_pct=4.0 * sign,
            goal_amount=None,
            goal_achievement_pct=None,
            annual_deposit_goal=None,
            deposit_achievement_pct=None,
            annual_dividends_received=0,
            asset_allocation=[],
        )
        return html

    def test_gain_is_red(self):
        html = self._render(1)
        assert html.count("color:#ef4444") == 3
        assert "#16a34a" not in html

    def test_loss_is_blue(self):
        html = self._render(-1)
        assert html.count("color:#3b82f6") == 3
        assert "#dc2626" not in html


class TestMonthlyReportMomBreakdown:
    """전월 대비를 순입금과 시장 손익으로 나눠 보인다 (plans/212 D4)."""

    @staticmethod
    def _render(mom: float, net_deposit: float | None) -> str:
        from app.services.notifications.email_templates import monthly_report_template

        _, html = monthly_report_template(
            report_month="2026-11",
            total_assets_krw=100_000_000,
            mom_change_krw=mom,
            mom_change_pct=1.0,
            annual_return_pct=None,
            xirr_pct=None,
            goal_amount=None,
            goal_achievement_pct=None,
            annual_deposit_goal=None,
            deposit_achievement_pct=None,
            annual_dividends_received=0,
            asset_allocation=[],
            mom_net_deposit_krw=net_deposit,
        )
        return html

    def test_deposit_larger_than_change_shows_market_loss(self):
        html = self._render(1_000_000, 3_000_000)
        assert "순입금" in html
        assert "+3,000,000원" in html
        assert "-2,000,000원" in html
        assert "color:#3b82f6;'>-2,000,000원" in html  # 시장 손실은 파랑

    def test_without_net_deposit_no_breakdown(self):
        assert "순입금" not in self._render(1_000_000, None)
