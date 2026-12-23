"""배당락일 → 지급월 규칙(plans/246). 배당락일은 2026-12-22 Yahoo 실측, 기대값은 실제 입금 기록·공시."""

from datetime import date

import pytest

from app.services.dividend.fetcher import _payment_rule
from app.services.dividend.sync_sources import (
    PAYMENT_RULE_DEFAULT,
    PAYMENT_RULE_KR_ETF,
    PAYMENT_RULE_KR_STOCK,
    PAYMENT_RULE_US,
    payment_months,
)


def _d(*ymd: str) -> list[date]:
    return [date.fromisoformat(v) for v in ymd]


@pytest.mark.parametrize(
    ("symbol", "rule", "ex", "expected"),
    [
        # 삼성전자 — 정적 표·삼성전자우 입금(4/17 결산, 5/29 1분기)과 같다
        (
            "005930.KS",
            PAYMENT_RULE_KR_STOCK,
            _d("2025-03-28", "2025-06-27", "2025-09-29", "2025-12-29", "2026-03-30", "2026-06-29", "2026-09-29"),
            [4, 5, 8, 11],
        ),
        # SK하이닉스 — 개편된 기준일(2·5·8·11월 말) → 다음 달(8/31 기준 → 9/30 지급)
        (
            "000660.KS",
            PAYMENT_RULE_KR_STOCK,
            _d("2025-02-27", "2025-05-29", "2025-08-28", "2025-11-27", "2026-02-26", "2026-05-28", "2026-08-28"),
            [3, 6, 9, 12],
        ),
        # SK하이닉스 실측 2년치 — 2024년 분기 말 일정이 섞여도 최근 1년(새 일정)만 본다
        (
            "000660.KS",
            PAYMENT_RULE_KR_STOCK,
            _d("2024-03-28", "2024-06-27", "2024-09-27", "2024-12-27", "2025-02-27", "2025-05-29", "2025-08-28")
            + _d("2025-11-27", "2026-02-26", "2026-05-28", "2026-08-28", "2026-11-27"),
            [3, 6, 9, 12],
        ),
        # 대한항공 — 연 1회, 주총 뒤 결산 배당. 작년 12월 배당락이 섞여도 최근 일정(3월)만
        ("003490.KS", PAYMENT_RULE_KR_STOCK, _d("2024-12-27", "2026-03-30"), [4]),
        # 대한항공 — 연 1회, 주총 뒤 결산 배당
        ("003490.KS", PAYMENT_RULE_KR_STOCK, _d("2026-03-30"), [4]),
        # 국내 ETF — 월말 기준 → 다음 달 초. 정적 표 ACE 미국나스닥100 [2, 5, 8, 11]과 같다
        (
            "360200.KS",
            PAYMENT_RULE_KR_ETF,
            _d("2025-01-24", "2025-04-29", "2025-07-30", "2025-10-30", "2026-01-29", "2026-04-29"),
            [2, 5, 8, 11],
        ),
        # 미국 ETF — 배당락 며칠 뒤 같은 달(SCHD 12/9 배당락 → 12/15 입금). 정적 표 SCHD [3, 6, 9, 12]
        ("SCHD", PAYMENT_RULE_US, _d("2025-03-26", "2025-06-25", "2025-09-24", "2025-12-10"), [3, 6, 9, 12]),
        ("VOO", PAYMENT_RULE_US, _d("2026-03-27", "2026-06-26", "2026-09-28", "2026-12-21"), [3, 6, 9, 12]),
        ("DBC", PAYMENT_RULE_US, _d("2025-12-22"), [12]),
        # 월말 배당락은 다음 달 지급 — JEPI 2025-12-31 → 1월(월배당 12개월이 모두 나온다)
        (
            "JEPI",
            PAYMENT_RULE_US,
            _d("2025-12-31", "2026-02-02", "2026-03-02", "2026-04-01", "2026-05-01", "2026-06-01")
            + _d("2026-07-01", "2026-08-03", "2026-09-01", "2026-10-01", "2026-11-02", "2026-12-01"),
            list(range(1, 13)),
        ),
        ("VOO", PAYMENT_RULE_US, _d("2025-06-30"), [7]),
        # SPY(UIT)는 다음 달 말 — 정적 표 SPY [1, 4, 7, 10]
        ("SPY", PAYMENT_RULE_US, _d("2026-03-20", "2026-06-18", "2026-09-18", "2025-12-19"), [1, 4, 7, 10]),
        # 종류를 모르면 예전 규칙(+1)
        ("XXXX.KS", PAYMENT_RULE_DEFAULT, _d("2026-03-30", "2026-12-29"), [1, 4]),
        ("AAPL", PAYMENT_RULE_US, [], []),
    ],
)
def test_payment_months(symbol, rule, ex, expected):
    assert payment_months(ex, rule, symbol=symbol) == expected


def test_calendar_offset_wins_over_rule():
    # KO: calendar 배당락 12/1 → 지급 12/15(차이 0). 같은 달이면 규칙과 무관하게 calendar
    assert payment_months(_d("2026-03-13", "2026-06-15"), PAYMENT_RULE_US, calendar_offset=1) == [4, 7]
    assert payment_months(_d("2026-12-29"), PAYMENT_RULE_KR_STOCK, calendar_offset=0) == [12]


@pytest.mark.parametrize(
    ("is_korean", "etf_answered", "not_etf", "expected"),
    [
        (False, False, False, PAYMENT_RULE_US),
        (True, True, False, PAYMENT_RULE_KR_ETF),
        (True, False, True, PAYMENT_RULE_KR_STOCK),
        (True, False, False, PAYMENT_RULE_DEFAULT),  # Naver 장애 — 종류를 모른다
    ],
)
def test_payment_rule(is_korean, etf_answered, not_etf, expected):
    assert _payment_rule(is_korean, etf_answered=etf_answered, not_etf=not_etf) == expected
