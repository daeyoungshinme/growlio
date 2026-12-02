"""포트폴리오 월별 자산 배분 이력 서비스 (portfolio_service.py에서 분리)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import DOMESTIC_MARKETS, POSITION_STOCK_ASSET_TYPES
from app.enums import AssetType
from app.utils.cache_keys import (
    TTL_ALLOC_HISTORY,
    alloc_history_key,
    get_cached_json,
    set_cached_json,
)
from app.utils.kst import today_kst

_EXTENDED_ASSET_TYPE_LABELS: dict[str, str] = {
    AssetType.BANK_ACCOUNT: "통장잔고",
    AssetType.DEPOSIT: "예금/적금",
    AssetType.STOCK_KIS: "주식",
    AssetType.STOCK_KIWOOM: "주식",
    AssetType.STOCK_TOSS: "주식",
    AssetType.STOCK_MERITZ: "주식",
    AssetType.STOCK_OTHER: "주식",
    AssetType.CASH_OTHER: "예수금(기타)",
    AssetType.CASH_STOCK: "예수금(증권계좌)",
    AssetType.OTHER: "기타자산",
    AssetType.REAL_ESTATE: "부동산",
    "STOCK_DOMESTIC": "국내주식",
    "STOCK_FOREIGN": "해외주식",
}

_STOCK_ASSET_TYPES = tuple(sorted(POSITION_STOCK_ASSET_TYPES))
# 스냅샷 금액 − 포지션 분해 합계 차액이 이 값 이하면 부동소수점 오차로 보고 예수금으로 잡지 않는다.
_RESIDUAL_EPSILON_KRW = 1.0


def _months_ago_start_date(months: int, today: date | None = None) -> date:
    """`months`개월 전 1일을 반환한다 (예: today=2026-03-15, months=12 → 2025-04-01)."""
    today = today or today_kst()
    start_month = today.month - (months - 1)
    start_year = today.year
    while start_month <= 0:
        start_month += 12
        start_year -= 1
    return date(start_year, start_month, 1)


async def _fetch_monthly_by_asset_type(
    db: AsyncSession, user_id: uuid.UUID, start_date: date, account_id: uuid.UUID | None = None
) -> dict[str, dict[str, float]]:
    """계좌 최신 스냅샷 기준 월별 asset_type별 금액 집계. account_id 지정 시 해당 계좌만 집계."""
    result = await db.execute(
        text("""
            WITH ranked AS (
                SELECT
                    date_trunc('month', s.snapshot_date)::date AS month,
                    a.asset_type,
                    s.amount_krw,
                    ROW_NUMBER() OVER (
                        PARTITION BY s.account_id, date_trunc('month', s.snapshot_date)
                        ORDER BY s.snapshot_date DESC
                    ) AS rn
                FROM asset_snapshots s
                JOIN asset_accounts a ON a.id = s.account_id
                WHERE s.user_id = :uid
                    AND a.is_active = TRUE
                    -- 계좌를 지정하면 합산 제외 계좌도 그 계좌 추이를 보여준다(plans/144 C1, overview와 같은 원칙)
                    AND (a.include_in_total = TRUE OR CAST(:account_id AS uuid) IS NOT NULL)
                    AND s.snapshot_date >= :start_date
                    AND (CAST(:account_id AS uuid) IS NULL OR a.id = CAST(:account_id AS uuid))
            )
            SELECT month, asset_type, SUM(amount_krw) AS amount_krw
            FROM ranked WHERE rn = 1
            GROUP BY month, asset_type
            ORDER BY month, asset_type
        """),
        {"uid": str(user_id), "start_date": start_date, "account_id": str(account_id) if account_id else None},
    )
    monthly: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for row in result.all():
        monthly[str(row.month)][row.asset_type] += float(row.amount_krw or 0)
    return monthly


async def _fetch_stock_breakdown_by_market(
    db: AsyncSession, user_id: uuid.UUID, start_date: date, account_id: uuid.UUID | None = None
) -> dict[str, dict[str, float]]:
    """주식 계좌의 positions.market 기반 국내(STOCK_DOMESTIC)/해외(STOCK_FOREIGN) 월별 금액 산출.

    account_id 지정 시 해당 계좌만 집계.
    """
    result = await db.execute(
        text("""
            WITH ranked AS (
                SELECT
                    s.id AS snapshot_id,
                    date_trunc('month', s.snapshot_date)::date AS month,
                    ROW_NUMBER() OVER (
                        PARTITION BY s.account_id, date_trunc('month', s.snapshot_date)
                        ORDER BY s.snapshot_date DESC
                    ) AS rn
                FROM asset_snapshots s
                JOIN asset_accounts a ON a.id = s.account_id
                WHERE s.user_id = :uid
                    AND a.is_active = TRUE
                    -- 계좌를 지정하면 합산 제외 계좌도 그 계좌 추이를 보여준다(plans/144 C1, overview와 같은 원칙)
                    AND (a.include_in_total = TRUE OR CAST(:account_id AS uuid) IS NOT NULL)
                    AND a.asset_type IN :stock_types
                    AND s.snapshot_date >= :start_date
                    AND (CAST(:account_id AS uuid) IS NULL OR a.id = CAST(:account_id AS uuid))
            ),
            last_stock AS (
                SELECT snapshot_id, month FROM ranked WHERE rn = 1
            )
            SELECT
                ls.month,
                CASE
                    WHEN p.market IN :domestic_markets THEN 'STOCK_DOMESTIC'
                    ELSE 'STOCK_FOREIGN'
                END AS asset_type,
                SUM(COALESCE(p.value_krw, p.qty * p.current_price, p.qty * p.avg_price, 0)) AS amount_krw
            FROM last_stock ls
            JOIN positions p ON p.snapshot_id = ls.snapshot_id
            WHERE p.market IS NOT NULL
            GROUP BY ls.month, asset_type
            HAVING SUM(COALESCE(p.value_krw, p.qty * p.current_price, p.qty * p.avg_price, 0)) > 0
            ORDER BY ls.month, asset_type
        """).bindparams(bindparam("stock_types", expanding=True), bindparam("domestic_markets", expanding=True)),
        {
            "uid": str(user_id),
            "start_date": start_date,
            "account_id": str(account_id) if account_id else None,
            "stock_types": sorted(POSITION_STOCK_ASSET_TYPES),
            "domestic_markets": sorted(DOMESTIC_MARKETS),
        },
    )
    position_data: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for row in result.all():
        position_data[str(row.month)][row.asset_type] += float(row.amount_krw or 0)
    return position_data


def _merge_stock_breakdown(monthly: dict[str, dict[str, float]], position_data: dict[str, dict[str, float]]) -> None:
    """포지션 데이터가 있는 월의 STOCK_* 항목을 STOCK_DOMESTIC/STOCK_FOREIGN으로 교체한다 (in-place).

    증권계좌 스냅샷 금액에는 예수금이 포함되지만 포지션 분해 합계에는 없으므로, 둘의 차액을
    CASH_STOCK("예수금(증권계좌)")으로 보존한다 — 버리면 증권 예수금이 차트에서 사라지고 월 합계가 과소 표시된다.
    차액에는 포지션이 없는(전액 현금) 증권계좌 금액과 market 미지정 포지션 평가액도 함께 흡수된다.
    """
    for month_str, asset_amounts in position_data.items():
        stock_total = sum(monthly[month_str].pop(stock_type, 0.0) for stock_type in _STOCK_ASSET_TYPES)
        for asset_type, amount in asset_amounts.items():
            monthly[month_str][asset_type] += amount
        residual = stock_total - sum(asset_amounts.values())
        if residual > _RESIDUAL_EPSILON_KRW:
            monthly[month_str][AssetType.CASH_STOCK] += residual


def _build_allocation_output(monthly: dict[str, dict[str, float]]) -> list[dict]:
    """월별 asset_type 금액 맵을 label/weight_pct가 포함된 응답 형태로 변환한다."""
    output = []
    for month_str in sorted(monthly.keys()):
        type_amounts = monthly[month_str]
        total_krw = sum(type_amounts.values())
        if total_krw <= 0:
            continue

        allocations = [
            {
                "asset_type": asset_type,
                "label": _EXTENDED_ASSET_TYPE_LABELS.get(asset_type, asset_type),
                "amount_krw": round(amount_krw, 2),
                "weight_pct": round(amount_krw / total_krw * 100, 2),
            }
            for asset_type, amount_krw in sorted(type_amounts.items())
        ]

        output.append(
            {
                "month": month_str,
                "total_krw": round(total_krw, 2),
                "allocations": allocations,
            }
        )
    return output


async def get_allocation_history(
    user_id: uuid.UUID,
    db: AsyncSession,
    months: int = 12,
    cache=None,
    account_id: uuid.UUID | None = None,
) -> list[dict]:
    """월별 자산 유형별 배분 이력 조회.

    각 월의 마지막 스냅샷 기준으로 asset_type별 금액/비중을 반환한다.
    주식 계좌는 positions.market으로 국내/해외 분리를 시도하고,
    포지션 데이터가 없는 월은 원래 asset_type으로 fallback한다.
    분리 시 스냅샷에 포함된 증권 예수금(스냅샷 − 포지션 합계 차액)은 CASH_STOCK("예수금(증권계좌)")으로 보존한다.
    is_active = TRUE 필터 필수 — 비활성 계좌 스냅샷 합산 방지.
    account_id 지정 시 해당 계좌만 집계(미지정 시 전체 계좌 통합).
    """
    cache_key = alloc_history_key(user_id, months, str(account_id) if account_id else "all")
    cached = await get_cached_json(cache, cache_key)
    if cached is not None:
        return cached

    start_date = _months_ago_start_date(months)

    monthly = await _fetch_monthly_by_asset_type(db, user_id, start_date, account_id)
    position_data = await _fetch_stock_breakdown_by_market(db, user_id, start_date, account_id)
    _merge_stock_breakdown(monthly, position_data)

    output = _build_allocation_output(monthly)

    await set_cached_json(cache, cache_key, output, TTL_ALLOC_HISTORY)
    return output
