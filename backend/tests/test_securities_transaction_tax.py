"""국내 주식 매도 증권거래세(plans/237)."""

from datetime import date

import pytest

from app.services.portfolio.period_purchase_service import calc_trade_fee
from app.services.tax.securities_transaction_tax import (
    calc_sell_tax,
    is_sell_taxable,
    sell_tax_rate_bp,
    settlement_date,
)


@pytest.mark.parametrize(
    ("on", "bp"),
    [
        (date(2026, 12, 21), 20),
        (date(2025, 6, 2), 15),
        # 증권사 공지: 2025년 세율은 2025-01-02 결제분 = 2024-12-27 체결분부터
        (date(2024, 12, 27), 15),
        (date(2024, 12, 26), 18),
        (date(2024, 3, 4), 18),
        (date(2023, 3, 6), 20),
        (date(2022, 6, 1), None),
    ],
)
def test_rate_follows_settlement_year(on, bp):
    assert sell_tax_rate_bp(on) == bp


def test_settlement_skips_weekend():
    assert settlement_date(date(2026, 12, 17)) == date(2026, 12, 21)


@pytest.mark.parametrize(
    ("market", "name", "taxable"),
    [
        ("KOSPI", "삼성전자우", True),
        ("KOSDAQ", "에코프로비엠", True),
        ("KOSPI", "BNK금융지주", True),
        ("KOSPI", "현대백화점", True),
        ("KOSPI", "KODEX 200", False),
        ("KOSPI", "삼성 레버리지 WTI원유 선물 ETN", False),
        ("KOSPI", "TIME 미국나스닥100액티브", False),
        ("KOSPI", "MIDAS 코스피액티브", False),
        ("KOSPI", "IBK K-AI반도체코어테크", False),
        ("KOSPI", "HK 머니마켓액티브", False),
        ("KOSPI", "DAISHIN AI반도체&인프라액티브", False),
        ("KOSPI", "DS 코스닥액티브", False),
        ("KOSPI", "아이엠에셋 200", False),
        # 브랜드와 앞글자만 같은 일반주
        ("KOSPI", "HK이노엔", True),
        ("KOSPI", "DS단석", True),
        ("KOSDAQ", "IBKS제22호스팩", True),
        ("US", "Apple", False),
    ],
)
def test_taxable(market, name, taxable):
    assert is_sell_taxable(market, name) is taxable


# 프론트 `utils/__tests__/tradeFee.test.ts`와 같은 표 — 함께 고친다
@pytest.mark.parametrize(
    ("qty", "price", "bp", "tax"), [(50, 160_000, 20, 16_000), (3, 33_333, 15, 149), (1, 100, 20, 0)]
)
def test_calc_sell_tax(qty, price, bp, tax):
    assert calc_sell_tax(qty, price, bp) == tax


def test_matches_real_deduction():
    """삼성전자우 50주 × 160,000원 매도에서 실제로 빠진 16,340원."""
    assert calc_sell_tax(50, 160_000, 20) + calc_trade_fee(50, 160_000, 0.00425) == 16_340
