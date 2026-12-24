"""2027년 세율 표 (plans/262) — 2026-12-02 개정세법에 해당 변경이 없어 2026년과 같고, 폴백 경고 없이 바로 찾는다."""

from __future__ import annotations

from app.services.tax import tax_action_builders, tax_service


def test_2027_tax_rates_are_explicit_and_same_as_2026():
    assert 2027 in tax_service._TAX_RATES
    assert tax_service.get_tax_rates(2027) == tax_service.get_tax_rates(2026)


def test_2027_deduction_rules_are_explicit_and_same_as_2026():
    assert 2027 in tax_action_builders._DEDUCTION_RULES
    assert tax_action_builders._get_rules(2027) == tax_action_builders._get_rules(2026)
