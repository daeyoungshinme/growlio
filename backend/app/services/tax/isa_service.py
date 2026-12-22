from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import date
from typing import TypedDict

from dateutil.relativedelta import relativedelta
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.constants import OVERSEAS_MARKETS
from app.models.asset import AssetAccount, AssetSnapshot, Transaction
from app.services.accounts._account_queries import active_accounts_stmt
from app.services.accounts._snapshot_queries import latest_snapshot_subquery
from app.services.etf.etf_index_classifier import classify_holding, exposure_region
from app.services.tax.tax_service import get_tax_rates
from app.utils.kst import kst_day_start, today_kst

ISA_MATURITY_YEARS = 3
_ISA_TAX_FREE_LIMIT: dict[str, int] = {"GENERAL": 2_000_000, "PREFERENTIAL": 4_000_000}
_ISA_EXCESS_TAX_RATE = 0.099  # 비과세 한도 초과분 9.9% 분리과세 (지방소득세 포함)

# 일반계좌 대비 절세액은 tax_service의 연도별 세율(get_tax_rates)로 계산한다.
# 해외시장 분류는 app.constants.OVERSEAS_MARKETS. 여기 없는 시장(국내 KOSPI/KOSDAQ/KONEX 포함)은 전부 국내로
# 취급 — 기존 손익통산 합계(시장 구분 없이 전량 합산)를 그대로 보존하기 위함(미분류 시장을 누락시키지 않음).

_ISA_STATUS_NOTE = (
    "ISA 손익은 최신 스냅샷 기준 미실현손익과 배당/이자 내역(수기 입력분 포함) 합산 추정치입니다. "
    "계좌 내 실현 매매차익(매도 이력)은 반영되지 않으므로, 정확한 손익은 직접 입력으로 보정할 수 있습니다. "
    "절세액은 동일 손익을 일반계좌로 보유했을 경우의 예상세금(배당/이자소득 15.4%, 국내주식·국내주식형 ETF "
    "매매손익 비과세, 국내상장 해외·채권형 ETF 매매손익 15.4%, 해외주식 매매손익 22%-250만원 공제)과 "
    "ISA 저율과세(9.9%)의 차액입니다. 손익을 직접 입력한 계좌는 구성요소가 "
    "분리되지 않아 전체를 배당소득으로 가정한 근사치입니다."
)


# 국내상장 ETF 중 매매차익이 배당소득(15.4%)으로 과세되는 비주식형 — 이름·기초지수 키워드로 판별
_NON_EQUITY_ETF_RE = re.compile(
    r"국고채|국채|통안|CD금리|KOFR|단기채|머니마켓|채권|회사채|금융채|금리|골드|금현물|원유|달러|원자재|리츠",
    re.IGNORECASE,
)
_DERIVATIVE_ETF_RE = re.compile(r"레버리지|인버스|선물|2X|\bX2\b", re.IGNORECASE)
_NON_EQUITY_INDEX_KEYS = frozenset({"KR_TREASURY_3Y", "KR_CD_RATE", "KR_SHORT_BOND"})


def is_taxable_domestic_listed_etf(ticker: str, market: str, name: str) -> bool:
    """일반계좌에서 매매차익이 과세(배당소득 15.4%)되는 국내상장 ETF인지 — 해외지수·채권·원자재형.

    국내주식형 ETF만 매매차익 비과세다. 지역·유형을 판별 못 하면 기존처럼 비과세(국내)로 둔다.
    """
    if market.upper() in OVERSEAS_MARKETS:
        return False
    cls = classify_holding(ticker, market, name, None)
    if cls.kind == "STOCK":
        return False
    if exposure_region(market, name, cls) == "OVERSEAS":
        return True
    if cls.kind == "LEVERAGED" or _DERIVATIVE_ETF_RE.search(name):
        # 국내지수라도 레버리지·인버스(파생형)는 매매차익이 배당소득 과세다(plans/146 B3)
        return True
    return cls.index_key in _NON_EQUITY_INDEX_KEYS or bool(_NON_EQUITY_ETF_RE.search(name))


class IsaAccountStatus(TypedDict):
    account_id: str
    account_name: str
    isa_type: str
    isa_open_date: str | None
    maturity_date: str | None
    is_mature: bool
    days_remaining: int | None
    needs_open_date: bool
    estimated_cumulative_pnl_krw: float
    is_manual_override: bool
    isa_baseline_captured_at: str | None
    tax_free_limit_krw: int
    taxable_excess_krw: float
    estimated_tax_krw: float
    general_account_tax_krw: float
    tax_saved_krw: float
    tax_calculation_basis: str


_EMPTY_UNREALIZED: dict[str, float] = {"domestic": 0.0, "overseas": 0.0, "domestic_taxed_etf": 0.0}


class IsaStatusSummary(TypedDict):
    accounts: list[IsaAccountStatus]
    note: str


async def get_isa_status_summary(user_id: uuid.UUID, db: AsyncSession) -> IsaStatusSummary:
    """사용자의 ISA 계좌별 의무가입(3년) 진행 상황과 비과세 한도 대비 세금 추정치를 반환한다."""
    accounts_result = await db.execute(active_accounts_stmt(user_id).where(AssetAccount.tax_type == "ISA"))
    accounts = accounts_result.scalars().all()
    if not accounts:
        return {"accounts": [], "note": _ISA_STATUS_NOTE}

    account_ids = [acc.id for acc in accounts]
    unrealized_by_account = await _calc_unrealized_by_account_and_market(account_ids, db)
    dividend_by_account = await _calc_dividend_total_by_account(user_id, account_ids, db)
    late_by_account = await _calc_backdated_income_after_baseline(user_id, accounts, db)

    today = today_kst()
    rates = get_tax_rates(today.year)
    statuses: list[IsaAccountStatus] = []
    for acc in accounts:
        unrealized = unrealized_by_account.get(acc.id, _EMPTY_UNREALIZED)
        dividend = dividend_by_account.get(acc.id, 0.0)
        auto_pnl = unrealized["domestic"] + unrealized["overseas"] + dividend
        manual_pnl = acc.isa_manual_cumulative_pnl_krw
        baseline_auto_pnl = acc.isa_baseline_auto_pnl_krw
        is_override = manual_pnl is not None
        if manual_pnl is None:
            effective_pnl = auto_pnl
        elif baseline_auto_pnl is not None:
            # baseline 저장 시점 이후의 auto_pnl 변화분(가격변동·신규배당)을 기준값에 더한다. 기준일 전 배당을
            # 나중에 기록한 행(증권사 자동 가져오기의 과거 내역·소급 입력)은 수기 값에 이미 들어 있어 뺀다
            late = late_by_account.get(acc.id, 0.0)
            effective_pnl = float(manual_pnl) + (auto_pnl - late - float(baseline_auto_pnl))
        else:
            # 레거시 계좌: baseline 스냅샷이 없어 델타를 계산할 수 없으므로 완전 대체 유지
            effective_pnl = float(manual_pnl)

        maturity_date: date | None = None
        is_mature = False
        days_remaining: int | None = None
        if acc.isa_open_date is not None:
            maturity_date = acc.isa_open_date + relativedelta(years=ISA_MATURITY_YEARS)
            is_mature = today >= maturity_date
            days_remaining = max(0, (maturity_date - today).days)

        isa_type = acc.isa_type or "GENERAL"
        limit = _ISA_TAX_FREE_LIMIT.get(isa_type, _ISA_TAX_FREE_LIMIT["GENERAL"])
        excess = max(0.0, effective_pnl - limit)
        estimated_tax = excess * _ISA_EXCESS_TAX_RATE

        if is_override:
            # 수기 입력값은 배당/국내/해외 구성요소가 분리되지 않으므로 전체를 배당소득으로 가정한 근사치
            general_account_tax = max(0.0, effective_pnl) * rates["dividend"]
            calculation_basis = "MANUAL_OVERRIDE_APPROX"
        else:
            # 국내상장 해외·채권형 ETF 매매차익은 일반계좌에서 배당소득으로 과세된다
            dividend_tax = (max(0.0, dividend) + max(0.0, unrealized["domestic_taxed_etf"])) * rates["dividend"]
            overseas_taxable = max(0.0, unrealized["overseas"] - rates["overseas_deduction"])
            overseas_tax = overseas_taxable * rates["overseas_gain"]
            # 국내주식·국내주식형 ETF 매매손익은 일반계좌에서도 비과세이므로 세금 기여분 없음
            general_account_tax = dividend_tax + overseas_tax
            calculation_basis = "AUTO_SPLIT"
        tax_saved = max(0.0, general_account_tax - estimated_tax)

        statuses.append(
            {
                "account_id": str(acc.id),
                "account_name": acc.name,
                "isa_type": isa_type,
                "isa_open_date": acc.isa_open_date.isoformat() if acc.isa_open_date else None,
                "maturity_date": maturity_date.isoformat() if maturity_date else None,
                "is_mature": is_mature,
                "days_remaining": days_remaining,
                "needs_open_date": acc.isa_open_date is None,
                "estimated_cumulative_pnl_krw": round(effective_pnl, 0),
                "is_manual_override": is_override,
                "isa_baseline_captured_at": (
                    acc.isa_baseline_captured_at.isoformat() if acc.isa_baseline_captured_at else None
                ),
                "tax_free_limit_krw": limit,
                "taxable_excess_krw": round(excess, 0),
                "estimated_tax_krw": round(estimated_tax, 0),
                "general_account_tax_krw": round(general_account_tax, 0),
                "tax_saved_krw": round(tax_saved, 0),
                "tax_calculation_basis": calculation_basis,
            }
        )

    return {"accounts": statuses, "note": _ISA_STATUS_NOTE}


async def calc_account_auto_pnl(user_id: uuid.UUID, account_id: uuid.UUID, db: AsyncSession) -> float:
    """계좌 1개의 자동 추정 누적손익(국내+해외 미실현손익+배당)을 계산한다.

    ISA 누적손익 수기 입력(baseline) 저장 시점의 스냅샷을 캡처하는 데 쓰인다.
    """
    unrealized = await _calc_unrealized_by_account_and_market([account_id], db)
    dividend = await _calc_dividend_total_by_account(user_id, [account_id], db)
    u = unrealized.get(account_id, _EMPTY_UNREALIZED)
    return u["domestic"] + u["overseas"] + dividend.get(account_id, 0.0)


async def calc_isa_baseline_auto_pnl(user_id: uuid.UUID, account_id: uuid.UUID, db: AsyncSession) -> float:
    """수기 누적손익을 오늘 기준으로 저장할 때 함께 둘 자동 추정치.

    조회 때 "기준일 전 날짜·기준일 이후 기록" 배당·이자를 빼므로(`_backdated_income`), 같은 조건에 드는 오늘 이미
    기록된 행도 여기서 빼 둬야 짝이 맞는다 — 기준일은 날짜뿐이라 저장 전후를 가를 수 없다(plans/205).
    """
    auto = await calc_account_auto_pnl(user_id, account_id, db)
    return auto - await _backdated_income(user_id, account_id, today_kst(), db)


async def _calc_unrealized_by_account_and_market(
    account_ids: list[uuid.UUID], db: AsyncSession
) -> dict[uuid.UUID, dict[str, float]]:
    """계좌별 국내/해외 미실현손익을 분리 집계한다 (일반계좌 대비 절세액 비교용).

    `domestic_taxed_etf`는 `domestic`에 포함된 부분집합 — 일반계좌라면 과세되는 국내상장 해외·채권형 ETF 몫.
    """
    subq = latest_snapshot_subquery(account_ids=account_ids)
    result = await db.execute(
        select(AssetSnapshot)
        .options(selectinload(AssetSnapshot.position_items))
        .join(
            subq,
            (AssetSnapshot.account_id == subq.c.account_id) & (AssetSnapshot.snapshot_date == subq.c.max_date),
        )
    )
    snapshots = result.scalars().all()

    unrealized_by_account: dict[uuid.UUID, dict[str, float]] = {}
    for snap in snapshots:
        if snap.account_id is None:
            continue
        domestic = 0.0
        overseas = 0.0
        taxed_etf = 0.0
        for pos in snap.position_items:
            qty = float(pos.qty or 0)
            avg = float(pos.avg_price or 0)
            cur = float(pos.current_price or avg)
            gain = (cur - avg) * qty
            if pos.market in OVERSEAS_MARKETS:
                overseas += gain
            else:
                domestic += gain
                ticker = getattr(pos, "ticker", None) or ""
                if ticker and is_taxable_domestic_listed_etf(ticker, pos.market or "", getattr(pos, "name", "") or ""):
                    taxed_etf += gain
        unrealized_by_account[snap.account_id] = {
            "domestic": domestic,
            "overseas": overseas,
            "domestic_taxed_etf": taxed_etf,
        }
    return unrealized_by_account


async def _backdated_income(user_id: uuid.UUID, account_id: uuid.UUID, captured: date, db: AsyncSession) -> float:
    """기준일보다 앞선 날짜인데 기준일(KST) 이후에 기록된 배당·이자 합계."""
    value = await db.scalar(
        select(func.sum(Transaction.amount)).where(
            Transaction.user_id == user_id,
            Transaction.account_id == account_id,
            Transaction.transaction_type.in_(("DIVIDEND", "INTEREST")),
            Transaction.transaction_date < captured,
            Transaction.created_at >= kst_day_start(captured),
        )
    )
    return float(value or 0)


async def _calc_backdated_income_after_baseline(
    user_id: uuid.UUID, accounts: Sequence[AssetAccount], db: AsyncSession
) -> dict[uuid.UUID, float]:
    """수기 누적손익 기준일보다 앞선 날짜인데 기준일 이후에 기록된 배당·이자 합계(계좌별).

    수기 누적손익은 증권사 화면의 그날까지 누계라 그 전 배당을 이미 담고 있다. 기준을 잡을 때의 자동 추정치엔
    그때까지 기록된 행만 있으므로, 나중에 소급 기록된 행이 "신규 배당"으로 더해지면 이중 반영된다(plans/204).
    기준을 잡은 날 그 전에 기록된 행은 `calc_isa_baseline_auto_pnl`이 기준값에서 미리 빼 둬 상쇄된다.
    """
    total: dict[uuid.UUID, float] = {}
    for acc in accounts:
        captured = acc.isa_baseline_captured_at
        if acc.isa_manual_cumulative_pnl_krw is None or acc.isa_baseline_auto_pnl_krw is None or captured is None:
            continue
        value = await _backdated_income(user_id, acc.id, captured, db)
        if value:
            total[acc.id] = value
    return total


async def _calc_dividend_total_by_account(
    user_id: uuid.UUID, account_ids: list[uuid.UUID], db: AsyncSession
) -> dict[uuid.UUID, float]:
    """계좌별 배당+이자 합계 — 일반계좌라면 둘 다 15.4%라 같이 센다. 이자를 빼면 ISA 안의 RP·예금 이자가
    누적손익·한도 초과분·절세액에서 빠진다(안내 문구도 "배당/이자 내역 합산")."""
    result = await db.execute(
        select(Transaction.account_id, func.sum(Transaction.amount))
        .where(
            Transaction.user_id == user_id,
            Transaction.account_id.in_(account_ids),
            Transaction.transaction_type.in_(("DIVIDEND", "INTEREST")),
        )
        .group_by(Transaction.account_id)
    )
    return {row[0]: float(row[1] or 0) for row in result.all() if row[0] is not None}


# ISA 납입한도 — 연 2,000만원, 총 1억원, 미납입분은 다음 해로 이월(조세특례제한법 §91의18, 2026년 기준).
# 2026-12-02 통과한 세법에서도 기존 ISA의 이월·무기한 연장은 그대로다(정부안의 이월 폐지·5년 제한은 빠짐, 보도 기준).
# 2027년 신설되는 생산적금융 ISA(이자·배당 비과세, 총 2억)는 다른 계좌라 이 한도·비과세 계산을 쓰면 안 된다(plans/241).
ISA_ANNUAL_CONTRIBUTION_LIMIT_KRW = 20_000_000
ISA_TOTAL_CONTRIBUTION_LIMIT_KRW = 100_000_000


class IsaContributionStatus(TypedDict):
    account_id: str
    account_name: str
    year_deposit_krw: float
    cumulative_deposit_krw: float
    available_limit_krw: float
    remaining_krw: float
    carryover_applied: bool


async def calc_isa_contribution_status(user_id: uuid.UUID, year: int, db: AsyncSession) -> list[IsaContributionStatus]:
    """ISA 계좌별 올해 납입 가능 잔여한도.

    가입일이 있으면 미납입분 이월을 반영해 `min(연 2,000만 × 가입 후 경과 연수, 1억) - 누적 납입액`으로,
    가입일이 없으면 이월 없이 `연 2,000만 - 올해 납입액`으로 계산한다. 중도인출해도 납입한도는 복원되지
    않으므로 DEPOSIT만 합산한다. 납입액은 입출금 내역(수기 입력) 기준 — 연금 납입 집계와 같은 한계.
    """
    accounts_result = await db.execute(active_accounts_stmt(user_id).where(AssetAccount.tax_type == "ISA"))
    accounts = accounts_result.scalars().all()
    if not accounts:
        return []

    result = await db.execute(
        select(
            Transaction.account_id,
            func.sum(Transaction.amount),
            func.sum(Transaction.amount).filter(Transaction.transaction_date >= date(year, 1, 1)),
        )
        .where(
            Transaction.user_id == user_id,
            Transaction.account_id.in_([acc.id for acc in accounts]),
            Transaction.transaction_type == "DEPOSIT",
            # 범위 조건 — extract(year)는 (user_id, transaction_date) 인덱스를 타지 못한다(plans/118 B3)
            Transaction.transaction_date <= date(year, 12, 31),
        )
        .group_by(Transaction.account_id)
    )
    sums = {row[0]: (float(row[1] or 0), float(row[2] or 0)) for row in result.all()}

    statuses: list[IsaContributionStatus] = []
    for acc in accounts:
        cumulative, this_year = sums.get(acc.id, (0.0, 0.0))
        if acc.isa_open_date is not None and acc.isa_open_date.year <= year:
            years_open = year - acc.isa_open_date.year + 1
            available = float(min(ISA_ANNUAL_CONTRIBUTION_LIMIT_KRW * years_open, ISA_TOTAL_CONTRIBUTION_LIMIT_KRW))
            used = cumulative
            carryover = years_open > 1
        else:
            available = float(ISA_ANNUAL_CONTRIBUTION_LIMIT_KRW)
            used = this_year
            carryover = False
        statuses.append(
            {
                "account_id": str(acc.id),
                "account_name": acc.name,
                "year_deposit_krw": round(this_year, 0),
                "cumulative_deposit_krw": round(cumulative, 0),
                "available_limit_krw": available,
                "remaining_krw": round(max(0.0, available - used), 0),
                "carryover_applied": carryover,
            }
        )
    return statuses
