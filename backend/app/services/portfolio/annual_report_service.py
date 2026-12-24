"""연간 투자 결산 (plans/261 E) — 한 해의 기초·기말 자산, 순입금, 시장 손익, 배당·이자, 실현손익(저장 없음).

월별 값은 월별 추이와 같은 규칙이다: 계좌마다 **그달 마지막 동기화 스냅샷**을 활성·합산 계좌만 더한다 — 월말 스냅샷이
아니라 추정이다. 순입금도 같은 계좌 조건(`get_net_deposits_between`)이라 "자산 변화 − 순입금 = 시장 손익"이 맞물린다.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.portfolio.period_purchase_service import get_period_purchases
from app.utils.cache_keys import (
    TTL_ANNUAL_REPORT_CURRENT,
    TTL_ANNUAL_REPORT_PAST,
    CacheStoreType,
    annual_report_key,
    get_cached_json,
    set_cached_json,
)
from app.utils.kst import today_kst

# 아래 두 쿼리의 계좌 조건(활성·합산 계좌)은 월별 추이·순입금과 같다 — 셋이 어긋나면 시장 손익에 계좌 이동분이 섞인다.
# f-string으로 끼워 넣지 않고 SQL에 그대로 쓴다(bandit B608)


@dataclass(frozen=True)
class FlowEvent:
    on: date
    amount: float  # 입금 +, 출금 −


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _prev_month_key(key: str) -> str:
    y, m = int(key[:4]), int(key[5:7])
    return f"{y - 1:04d}-12" if m == 1 else f"{y:04d}-{m - 1:02d}"


def _year_fraction_remaining(on: date, start: date, end: date) -> float:
    """Modified Dietz 가중치 — 흐름이 기간 끝까지 남아 있던 비율."""
    span = (end - start).days
    if span <= 0:
        return 0.0
    return max(0.0, min(1.0, (end - on).days / span))


def modified_dietz(
    start_value: float, end_value: float, flows: list[FlowEvent], start: date, end: date
) -> float | None:
    """기간 수익률(%, 연환산 아님). 분모(평균 투입 자본)가 0 이하면 계산하지 않는다."""
    net = sum(f.amount for f in flows)
    weighted = sum(f.amount * _year_fraction_remaining(f.on, start, end) for f in flows)
    base = start_value + weighted
    if base <= 0:
        return None
    return round((end_value - start_value - net) / base * 100, 2)


def build_annual_report(
    year: int,
    today: date,
    month_totals: dict[str, float],
    flows: list[FlowEvent],
    income_by_month: dict[str, dict[str, float]],
    sell_summary: dict[str, Any],
) -> dict[str, Any]:
    """조회한 재료로 결산을 만든다(순수). `month_totals`는 전년 12월~당해 12월의 "YYYY-MM" → 총자산."""
    last_month = 12 if year < today.year else today.month
    months = [f"{year:04d}-{m:02d}" for m in range(1, last_month + 1)]
    flows_by_month: dict[str, float] = {}
    for f in flows:
        flows_by_month[_month_key(f.on)] = flows_by_month.get(_month_key(f.on), 0.0) + f.amount

    rows: list[dict[str, Any]] = []
    for key in months:
        total = month_totals.get(key)
        prev = month_totals.get(_prev_month_key(key))
        net = round(flows_by_month.get(key, 0.0), 2)
        market = round(total - prev - net, 2) if total is not None and prev is not None else None
        income = income_by_month.get(key, {})
        rows.append(
            {
                "month": key,
                "total_krw": total,
                "net_deposit_krw": net,
                "market_gain_krw": market,
                "dividend_krw": round(income.get("DIVIDEND", 0.0), 2),
                "interest_krw": round(income.get("INTEREST", 0.0), 2),
            }
        )

    # 기초는 전년 12월 값. 첫해처럼 없으면 그해 첫 기록 달 값을 기초로 삼고, 그 달까지의 입출금은 기초에 이미 들어 있다
    prior_key = f"{year - 1:04d}-12"
    recorded = [k for k in months if month_totals.get(k) is not None]
    start_month: str | None = prior_key if prior_key in month_totals else (recorded[0] if recorded else None)
    end_month = recorded[-1] if recorded else None
    start_total = month_totals.get(start_month) if start_month else None
    end_total = month_totals.get(end_month) if end_month else None

    period_start = date(year - 1, 12, 31) if start_month == prior_key else _month_end(start_month)
    end_month_last = _month_end(end_month)
    period_end = min(end_month_last, today) if end_month_last else None
    period_flows = [
        f for f in flows if period_start is not None and period_end is not None and period_start < f.on <= period_end
    ]
    net_deposit = round(sum(f.amount for f in period_flows), 2)
    market_gain = (
        round(end_total - start_total - net_deposit, 2)
        if start_total is not None and end_total is not None and start_month != end_month
        else None
    )
    return_pct = (
        modified_dietz(start_total, end_total, period_flows, period_start, period_end)
        if market_gain is not None
        and start_total is not None
        and end_total is not None
        and period_start is not None
        and period_end is not None
        else None
    )

    gains = [r for r in rows if r["market_gain_krw"] is not None]
    best = max(gains, key=lambda r: r["market_gain_krw"])["month"] if gains else None
    worst = min(gains, key=lambda r: r["market_gain_krw"])["month"] if gains else None
    return {
        "year": year,
        "is_partial": year == today.year,
        "start_month": start_month,
        "end_month": end_month,
        "start_total_krw": start_total,
        "end_total_krw": end_total,
        "net_deposit_krw": net_deposit,
        "market_gain_krw": market_gain,
        "return_pct": return_pct,
        "dividend_krw": round(sum(r["dividend_krw"] for r in rows), 2),
        "interest_krw": round(sum(r["interest_krw"] for r in rows), 2),
        "sold_amount_krw": sell_summary.get("sold_amount_krw", 0.0),
        "realized_pnl_krw": sell_summary.get("realized_pnl_krw"),
        "unknown_pnl_count": sell_summary.get("unknown_pnl_count", 0),
        "best_month": best,
        "worst_month": worst,
        "months": rows,
    }


def _month_end(key: str | None) -> date | None:
    if key is None:
        return None
    y, m = int(key[:4]), int(key[5:7])
    first_next = date(y + (m == 12), m % 12 + 1, 1)
    return date.fromordinal(first_next.toordinal() - 1)


async def _load_month_totals(db: AsyncSession, user_id: uuid.UUID, year: int) -> dict[str, float]:
    result = await db.execute(
        text("""
            WITH ranked AS (
                SELECT
                    date_trunc('month', s.snapshot_date)::date AS month,
                    s.amount_krw,
                    ROW_NUMBER() OVER (
                        PARTITION BY s.account_id, date_trunc('month', s.snapshot_date)
                        ORDER BY s.snapshot_date DESC
                    ) AS rn
                FROM asset_snapshots s
                JOIN asset_accounts a ON a.id = s.account_id
                WHERE s.user_id = :uid AND a.is_active = TRUE AND a.include_in_total = TRUE
                    AND s.snapshot_date >= :start AND s.snapshot_date < :end
            )
            SELECT month, SUM(amount_krw) AS total_krw
            FROM ranked WHERE rn = 1
            GROUP BY month ORDER BY month
        """),
        {"uid": str(user_id), "start": date(year - 1, 12, 1), "end": date(year + 1, 1, 1)},
    )
    return {_month_key(row.month): float(row.total_krw) for row in result}


async def _load_transactions(
    db: AsyncSession, user_id: uuid.UUID, year: int
) -> tuple[list[FlowEvent], dict[str, dict[str, float]]]:
    """입출금 흐름(날짜별)과 월별 배당·이자. 계좌 미지정 내역은 넣고 삭제·합산 제외 계좌는 뺀다."""
    result = await db.execute(
        text("""
            SELECT t.transaction_date AS on_date, t.transaction_type AS kind, SUM(t.amount) AS amount
            FROM transactions t
            LEFT JOIN asset_accounts a ON a.id = t.account_id
            WHERE t.user_id = :uid
              AND t.transaction_date >= :start AND t.transaction_date < :end
              AND t.transaction_type IN ('DEPOSIT', 'WITHDRAWAL', 'DIVIDEND', 'INTEREST')
              AND (t.account_id IS NULL OR (a.is_active = TRUE AND a.include_in_total = TRUE))
            GROUP BY t.transaction_date, t.transaction_type
            ORDER BY t.transaction_date
        """),
        {"uid": str(user_id), "start": date(year, 1, 1), "end": date(year + 1, 1, 1)},
    )
    flows: list[FlowEvent] = []
    income: dict[str, dict[str, float]] = {}
    for row in result:
        amount = float(row.amount)
        if row.kind == "DEPOSIT":
            flows.append(FlowEvent(row.on_date, amount))
        elif row.kind == "WITHDRAWAL":
            flows.append(FlowEvent(row.on_date, -amount))
        else:
            bucket = income.setdefault(_month_key(row.on_date), {})
            bucket[row.kind] = bucket.get(row.kind, 0.0) + amount
    return flows, income


async def get_annual_report(
    user_id: uuid.UUID, year: int, db: AsyncSession, cache: CacheStoreType = None
) -> dict[str, Any]:
    today = today_kst()
    key = annual_report_key(user_id, year)
    cached = await get_cached_json(cache, key)
    if cached is not None:
        return cached

    month_totals = await _load_month_totals(db, user_id, year)
    flows, income = await _load_transactions(db, user_id, year)
    purchases = await get_period_purchases(db, user_id, date(year, 1, 1), date(year, 12, 31), today)
    report = build_annual_report(year, today, month_totals, flows, income, purchases["sell_summary"])

    ttl = TTL_ANNUAL_REPORT_CURRENT if year == today.year else TTL_ANNUAL_REPORT_PAST
    await set_cached_json(cache, key, report, ttl)
    return report
