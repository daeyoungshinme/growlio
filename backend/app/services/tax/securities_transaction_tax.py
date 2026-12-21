"""국내 주식 매도 증권거래세 — 매매 기록의 수수료·세금 자동 계산(plans/237).

세율은 체결일이 아니라 **결제일**의 연도로 정해진다(2025년 세율은 2024-12-27 체결분부터 — 교보·대신증권 공지).
코스피는 거래세 + 농어촌특별세 0.15%, 코스닥은 거래세만이지만 합계는 해마다 같아 시장을 나누지 않는다.
ETF·ETN에는 붙지 않는다.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

from app.constants import DOMESTIC_MARKETS
from app.services.rebalancing.krx_tick import is_etf_or_etn_name
from app.utils.market_hours import is_krx_trading_day

_SETTLEMENT_DAYS = 2

# (결제일 시작, 농특세 포함 만분율) 최신순 — 세율이 바뀌면 맨 앞에 추가한다. 그 전 결제분은 계산하지 않는다
_RATES_BP: tuple[tuple[date, int], ...] = (
    (date(2026, 1, 1), 20),
    (date(2025, 1, 1), 15),
    (date(2024, 1, 1), 18),
    (date(2023, 1, 1), 20),
)


def settlement_date(trade_date: date) -> date:
    """KRX 결제일 — 체결일에서 2거래일 뒤."""
    d = trade_date
    for _ in range(_SETTLEMENT_DAYS):
        d += timedelta(days=1)
        while not is_krx_trading_day(d):
            d += timedelta(days=1)
    return d


def sell_tax_rate_bp(trade_date: date) -> int | None:
    """그날 판 국내 주식의 거래세율(만분율, 농특세 포함). 표에 없는 과거면 None."""
    settled = settlement_date(trade_date)
    return next((bp for since, bp in _RATES_BP if settled >= since), None)


def is_sell_taxable(market: str, name: str | None) -> bool:
    """거래세가 붙는 종목인지. ETF·ETN은 종목명으로 가린다(코드 앞자리는 069960 현대백화점 같은 일반주가 섞임)."""
    return market.upper() in DOMESTIC_MARKETS and not is_etf_or_etn_name(name)


def calc_sell_tax(qty: float, price_krw: float, rate_bp: int) -> float:
    """거래세(원, 원 미만 버림). 프론트 `utils/tradeFee.calcSellTax`와 같은 식 — 함께 고칠 것."""
    return float(math.floor(qty * price_krw * rate_bp / 10_000))
