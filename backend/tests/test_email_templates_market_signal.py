"""시장 신호·전술 배분 메일 템플릿 렌더링 — plans/195(커버리지 40% → 보강)."""

from __future__ import annotations

from app.services.notifications.email_templates.market_signal import (
    market_signal_change_template,
    market_signal_daily_digest_template,
    tactical_dip_template,
    tactical_regime_change_template,
)


def test_change_template_shows_both_levels_and_reason():
    subject, html = market_signal_change_template("GREEN", "RED", "VIX 5거래일 새 +35% 급등(+2점)")
    assert "→" in subject
    assert "이전 신호" in html
    assert "현재 신호" in html
    assert "VIX 5거래일 새 +35% 급등(+2점)" in html


def test_change_template_without_reason_and_unknown_level_falls_back():
    subject, html = market_signal_change_template("GREEN", "PURPLE", None)
    assert "PURPLE" in subject
    assert "#374151" in html  # 모르는 등급은 기본 색


def test_daily_digest_default_reason():
    subject, html = market_signal_daily_digest_template("GREEN", None)
    assert subject.startswith("[Growlio] 오늘의 시장 신호")
    assert "오늘도 안정적입니다." in html


def test_tactical_regime_change_escapes_portfolio_name_and_lists_reasons():
    subject, html = tactical_regime_change_template(
        "<연금>", "중립", "방어", "QQQ 30% · 현금 70%", ["200일선 이탈", "매크로 위험"], "https://app/x"
    )
    assert "중립 → 방어" in subject
    assert "&lt;연금&gt;" in html
    assert "<연금>" not in html
    assert "<li>200일선 이탈</li>" in html
    assert "href='https://app/x'" in html
    assert "자동 주문은 실행되지 않았습니다" in html


def test_tactical_regime_change_without_reasons_has_no_list():
    _, html = tactical_regime_change_template("연금", "중립", "공격", "QQQ 70%", [], "https://app/x")
    assert "<ul" not in html


def test_tactical_dip_template():
    subject, html = tactical_dip_template("연금", "2단계", 10.0, "QQQ 60%", ["QQQ −12%"], "https://app/y")
    assert "2단계" in subject
    assert "10%p" in html
    assert "<li>QQQ −12%</li>" in html
