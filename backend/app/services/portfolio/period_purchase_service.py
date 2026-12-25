"""기간별(월/연) 매수·매도 내역과 매수분의 수익률, 추정 확정 — `/trades/period-summary`·`/trades/confirm-estimates`.

브로커 sync는 체결내역을 가져오지 않으므로 기본은 **일별 스냅샷 포지션 추정**이다. 추정·기록 병합 규칙은
`trade_timeline.py`에 있다.
- 매수 단가: 이동평균 평단 역산 `(q1·a1 − q0·a0) / Δq`. 해외 종목은 원화 평단이 당일 환율로 매일
  재환산되므로(`providers/base.py`) USD 평단(`avg_price_usd`)으로 역산한 뒤 그 스냅샷의 `usd_rate`로
  환산한다. 역산값이 비정상(≤0, 직후 평단 대비 ±50% 밖)이면 그날 현재가→평단 순으로 대체한다.
- 매도: 이동평균 관례대로 보유분 중 이번 기간 매수분 비율만큼 차감한다. 매도 단가는 그 스냅샷
  현재가로 추정한다(실현손익 추정치).
- 종목별 수익률에서 매수는 기간 안에서만 집계하고, 매도는 기간 이후(오늘까지)도 반영한다. "이번 기간에 산 것이
  지금 어떻게 됐나"를 보여주기 위해서다. 거래 목록(`trades`)·매도 합계는 기간 안 거래만이다.

사용자가 `TradeRecord`로 기록한 수량은 추정에서 거래 단위로 뺀다. 기록상 남은 수량이 현재 보유 수량보다 많으면
현재 보유 수량으로 맞추고 `partially_sold`로 표시한다.

계좌의 기간 시작 이전 스냅샷이 없으면(기간 중 등록), 첫 스냅샷 보유분을 기존 보유로 간주하고
`tracking_started`에 기록한다. 그날 이전 매수는 보이지 않는다.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import DOMESTIC_MARKETS, POSITION_STOCK_ASSET_TYPES
from app.enums import TradeSide
from app.models.asset import AssetAccount, AssetSnapshot, Position
from app.models.trade import TradeRecord
from app.schemas.trade import EstimateConfirmItem
from app.services.accounts._account_queries import active_accounts_stmt
from app.services.portfolio.trade_timeline import (
    _QTY_EPS,
    SOURCE_ESTIMATED,
    SOURCE_MIXED,
    Key,
    Lot,
    PosState,
    Series,
    TimelineTrade,
    build_lots,
    estimate_events,
    merge_state,
    position_key_aligner,
    region_key,
    subtract_records,
    unify_markets,
)
from app.services.tax.securities_transaction_tax import calc_sell_tax, is_sell_taxable, sell_tax_rate_bp
from app.utils.quota_lock import lock_user_for_quota

# 기간 첫머리의 추정이 직전 기간 말 기록과 짝지어지도록 앞을 조금 더 읽는다(기록 매칭 범위 7일 + 여유)
_RECORD_LOOKBACK_DAYS = 7
_SERIES_LOOKBACK_DAYS = 10
_RECORD_QTY_STEP = 1e-4


def _build_item(
    account: AssetAccount,
    key: Key,
    lot: Lot,
    current: PosState | None,
    source: str,
    name: str,
) -> dict[str, Any]:
    held_qty = lot.qty
    held_cost = lot.cost
    if source != SOURCE_ESTIMATED:
        # 기록 밖에서(브로커 앱 등) 판 경우: 현재 보유 수량으로 상한
        now_qty = current.qty if current else 0.0
        # 기록 수량은 소수 4자리로 저장된다 — 반올림 차이를 "일부 매도"로 보지 않는다
        if held_qty > now_qty + _RECORD_QTY_STEP:
            held_cost = held_cost * (now_qty / held_qty) if held_qty else 0.0
            held_qty = now_qty
            lot.partially_sold = True
    cur_price = (current.current_price or current.avg_price) if current else None
    # 현재가를 알 수 없으면 원가로 평가(손익 0) — 음수 손익으로 왜곡하지 않는다
    value = held_qty * cur_price if cur_price is not None else held_cost
    unrealized = value - held_cost if held_qty > _QTY_EPS else 0.0
    total_pnl = unrealized + lot.realized_pnl
    basis = held_cost + lot.realized_basis
    return {
        "account_id": account.id,
        "account_name": account.name,
        "ticker": key[0],
        "market": key[1],
        "name": name,
        "source": source,
        "bought_qty": round(lot.bought_qty, 4),
        "bought_amount_krw": round(lot.bought_cost, 2),
        "avg_buy_price_krw": round(lot.bought_cost / lot.bought_qty, 2) if lot.bought_qty else 0.0,
        "held_qty": round(held_qty, 4),
        "held_cost_krw": round(held_cost, 2),
        "current_price_krw": cur_price,
        "value_krw": round(value, 2),
        "unrealized_pnl_krw": round(unrealized, 2),
        "realized_pnl_krw": round(lot.realized_pnl, 2),
        "total_pnl_krw": round(total_pnl, 2),
        "cost_basis_krw": round(basis, 2),
        "return_pct": round(total_pnl / basis * 100, 2) if basis > 0 else None,
        "first_buy_date": lot.first_buy_date,
        "partially_sold": lot.partially_sold,
        "price_estimated": lot.price_estimated,
    }


def _summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
    bought = sum(i["bought_amount_krw"] for i in items)
    held_cost = sum(i["held_cost_krw"] for i in items)
    value = sum(i["value_krw"] for i in items)
    realized = sum(i["realized_pnl_krw"] for i in items)
    total_pnl = sum(i["total_pnl_krw"] for i in items)
    basis = sum(i["cost_basis_krw"] for i in items)
    return {
        "bought_amount_krw": round(bought, 2),
        "held_cost_krw": round(held_cost, 2),
        "value_krw": round(value, 2),
        "realized_pnl_krw": round(realized, 2),
        "total_pnl_krw": round(total_pnl, 2),
        "return_pct": round(total_pnl / basis * 100, 2) if basis > 0 else None,
    }


def _to_state(p: Position) -> PosState:
    return PosState(
        qty=float(p.qty or 0),
        avg_price=float(p.avg_price or 0),
        avg_price_usd=float(p.avg_price_usd) if p.avg_price_usd else None,
        current_price=float(p.current_price) if p.current_price else None,
        usd_rate=float(p.usd_rate) if p.usd_rate else None,
        name=p.name or "",
    )


async def _load_series(
    db: AsyncSession, account_ids: list[uuid.UUID], start: date, today: date
) -> dict[uuid.UUID, Series]:
    """계좌별 [기준 스냅샷] + 기간 시작~오늘 스냅샷 시계열."""
    baseline_rows = await db.execute(
        select(AssetSnapshot.account_id, func.max(AssetSnapshot.snapshot_date))
        .where(AssetSnapshot.account_id.in_(account_ids), AssetSnapshot.snapshot_date < start)
        .group_by(AssetSnapshot.account_id)
    )
    baseline_date: dict[uuid.UUID, date] = {acc_id: d for acc_id, d in baseline_rows.all() if acc_id is not None}
    lower = min([start, *baseline_date.values()])

    snap_rows = await db.execute(
        select(AssetSnapshot.id, AssetSnapshot.account_id, AssetSnapshot.snapshot_date).where(
            AssetSnapshot.account_id.in_(account_ids),
            AssetSnapshot.snapshot_date >= lower,
            AssetSnapshot.snapshot_date <= today,
        )
    )
    snap_meta: dict[uuid.UUID, tuple[uuid.UUID, date]] = {}
    for snap_id, acc_id, snap_date in snap_rows.all():
        if acc_id is None:  # account_id.in_() 필터로 실제론 없음 — 타입 좁히기
            continue
        floor = baseline_date.get(acc_id, start)
        if snap_date >= floor:
            snap_meta[snap_id] = (acc_id, snap_date)

    states_by_snap: dict[uuid.UUID, dict[Key, PosState]] = defaultdict(dict)
    if snap_meta:
        # 계좌마다 하한(기준일)이 달라 날짜 범위로 거르면 가장 오래된 기준일 이후 전 계좌 포지션을 읽는다
        pos_rows = await db.execute(select(Position).where(Position.snapshot_id.in_(list(snap_meta))))
        for p in pos_rows.scalars().all():
            if p.snapshot_id is not None:
                merge_state(states_by_snap[p.snapshot_id], (p.ticker, p.market), _to_state(p))

    series: dict[uuid.UUID, Series] = defaultdict(list)
    for snap_id, (acc_id, snap_date) in snap_meta.items():
        series[acc_id].append((snap_date, states_by_snap.get(snap_id, {})))
    for acc_series in series.values():
        acc_series.sort(key=lambda x: x[0])
    return series


async def _load_current_positions(
    db: AsyncSession, account_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[Key, PosState]]:
    """스냅샷이 없는 계좌용 현재 포지션(snapshot_id IS NULL)."""
    result: dict[uuid.UUID, dict[Key, PosState]] = defaultdict(dict)
    if not account_ids:
        return result
    rows = await db.execute(
        select(Position).where(Position.account_id.in_(account_ids), Position.snapshot_id.is_(None))
    )
    for p in rows.scalars().all():
        merge_state(result[p.account_id], (p.ticker, p.market), _to_state(p))
    return result


@dataclass
class AccountTimeline:
    """한 계좌의 거래 목록 — `estimated`는 기록으로 설명되지 않은 추정만."""

    account: AssetAccount
    series: Series
    current: dict[Key, PosState]
    estimated: list[TimelineTrade]
    recorded: list[TimelineTrade]

    def name_for(self, key: Key) -> str:
        recorded = next((t.record.name for t in self.recorded if t.key == key and t.record and t.record.name), "")
        return recorded or _name_for(key, self.current.get(key), self.series)


async def _load_timelines(
    db: AsyncSession, user_id: uuid.UUID, start: date, today: date, account_ids: set[uuid.UUID] | None
) -> list[AccountTimeline]:
    stmt = active_accounts_stmt(user_id).where(AssetAccount.asset_type.in_(POSITION_STOCK_ASSET_TYPES))
    if account_ids is not None:
        stmt = stmt.where(AssetAccount.id.in_(account_ids))
    accounts = list((await db.execute(stmt)).scalars().all())
    if not accounts:
        return []

    ids = [a.id for a in accounts]
    load_from = start - timedelta(days=_SERIES_LOOKBACK_DAYS)
    series = await _load_series(db, ids, load_from, today)
    record_rows = await db.execute(
        select(TradeRecord).where(
            TradeRecord.user_id == user_id,
            TradeRecord.account_id.in_(ids),
            # 추정을 확정하며 날짜를 더 앞으로 고친 기록도 읽어야 그 추정이 되살아나지 않는다
            or_(
                TradeRecord.trade_date >= start - timedelta(days=_RECORD_LOOKBACK_DAYS),
                TradeRecord.estimated_on >= load_from,
            ),
            TradeRecord.trade_date <= today,
        )
    )
    records: dict[uuid.UUID, list[TradeRecord]] = defaultdict(list)
    for t in record_rows.scalars().all():
        if t.account_id is not None:
            records[t.account_id].append(t)

    current_fallback = await _load_current_positions(db, [i for i in ids if not series.get(i)])
    timelines = []
    for account in accounts:
        acc_series = unify_markets(series.get(account.id, []))
        current = acc_series[-1][1] if acc_series else current_fallback.get(account.id, {})
        key_of = position_key_aligner([states for _, states in acc_series] + [current])
        estimated, recorded = subtract_records(
            estimate_events(acc_series), records.get(account.id, []), acc_series, key_of
        )
        timelines.append(AccountTimeline(account, acc_series, current, estimated, recorded))
    return timelines


def _lot_source(lot: Lot) -> str:
    return next(iter(lot.sources)) if len(lot.sources) == 1 else SOURCE_MIXED


def _trade_row(timeline: AccountTimeline, t: TimelineTrade) -> dict[str, Any]:
    record = t.record
    pnl = t.realized_pnl
    return {
        "trade_id": record.id if record else None,
        "account_id": timeline.account.id,
        "account_name": timeline.account.name,
        "side": t.side,
        "source": t.source,
        "trade_date": t.on,
        "ticker": t.key[0],
        # 기록 수정·삭제는 저장된 market으로 찾는다. 추정은 포지션 market
        "market": record.market if record else t.key[1],
        "name": timeline.name_for(t.key),
        "qty": round(t.qty, 4),
        "price_krw": round(t.price_krw, 2),
        "price_usd": round(t.price_usd, 4) if t.price_usd else None,
        "amount_krw": round(t.qty * t.price_krw, 2),
        "fee": float(record.fee) if record and record.fee is not None else None,
        "notes": record.notes if record else None,
        "realized_pnl_krw": round(pnl, 2) if pnl is not None else None,
        "price_estimated": t.price_estimated,
        "estimated_on": t.estimated_on,
    }


def _summarize_sells(trades: list[dict[str, Any]]) -> dict[str, Any]:
    sells = [t for t in trades if t["side"] == TradeSide.SELL]
    known = [t["realized_pnl_krw"] for t in sells if t["realized_pnl_krw"] is not None]
    return {
        "sold_amount_krw": round(sum(t["amount_krw"] for t in sells), 2),
        "realized_pnl_krw": round(sum(known), 2) if known else None,
        "unknown_pnl_count": len(sells) - len(known),
    }


async def get_period_purchases(
    db: AsyncSession,
    user_id: uuid.UUID,
    start: date,
    end: date,
    today: date,
    account_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """기간 [start, end] 매수 종목별 현황·거래 목록과 합계. today는 매도·현재가 반영 상한(KST 오늘)."""
    end = min(end, today)
    timelines = (
        await _load_timelines(db, user_id, start, today, {account_id} if account_id else None) if start <= end else []
    )
    items: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    tracking_started: list[dict[str, Any]] = []
    for tl in timelines:
        # 같은 날이면 확정한 매도를 남은 추정보다 먼저 — 보유 수량 비율이 그 순서로 계산돼 있다
        merged = tl.recorded + tl.estimated
        for key, lot in build_lots(merged, start, end).items():
            items.append(_build_item(tl.account, key, lot, tl.current.get(key), _lot_source(lot), tl.name_for(key)))
        trades.extend(_trade_row(tl, t) for t in merged if start <= t.on <= end)
        if tl.series and tl.series[0][0] >= start:
            tracking_started.append(
                {"account_id": tl.account.id, "account_name": tl.account.name, "since": tl.series[0][0]}
            )

    items.sort(key=lambda i: i["bought_amount_krw"], reverse=True)
    trades.sort(key=lambda t: (t["trade_date"], t["amount_krw"]), reverse=True)
    return {
        "start": start,
        "end": end,
        "items": items,
        "summary": _summarize(items),
        "trades": trades,
        "sell_summary": _summarize_sells(trades),
        "tracking_started": tracking_started,
    }


def calc_trade_fee(qty: float, price_krw: float, pct: float) -> float:
    """수수료(원). 프론트 `utils/tradeFee.calcTradeFee`와 같은 식·반올림(0.5 올림) — 함께 고칠 것."""
    return float(math.floor(qty * price_krw * pct / 100 + 0.5))


def _confirm_fee(item: EstimateConfirmItem, account: AssetAccount, record: TradeRecord) -> float | None:
    """확정할 수수료·세금. 보내지 않은 매도만 계좌 요율 + 국내 주식 거래세로 계산한다(명시적 null은 "없음").

    추정 매수는 평단 변화로 단가를 역산해 증권사가 평단에 넣은 수수료가 이미 들어 있을 수 있다 — 계산하지 않는다.
    """
    if "fee" in item.model_fields_set or item.side != TradeSide.SELL:
        return item.fee
    qty, price = record.qty, record.price_krw
    tax = 0.0
    if is_sell_taxable(record.market, record.name):
        rate_bp = sell_tax_rate_bp(record.trade_date)
        # 세율을 모르는 옛 거래 — 수수료만 넣으면 다 계산된 값처럼 보인다
        if rate_bp is None:
            return None
        tax = calc_sell_tax(qty, price, rate_bp)
    domestic = record.market.upper() in DOMESTIC_MARKETS
    pct = account.trade_fee_pct_domestic if domestic else account.trade_fee_pct_overseas
    if pct is None:
        return tax or None
    return calc_trade_fee(qty, price, float(pct)) + tax


async def confirm_estimates(
    db: AsyncSession, user_id: uuid.UUID, items: list[EstimateConfirmItem], today: date
) -> tuple[int, int]:
    """추정 매매를 기록으로 저장하고 (저장, 건너뜀) 건수를 반환한다. 커밋은 여기서 한다.

    화면이 받은 값이 아니라 서버가 다시 계산한 추정을 저장한다 — 이미 확정했거나 동기화로 사라진 추정은 건너뛴다.
    """
    # 두 번 누른 요청이 같은 추정을 나란히 읽어 두 번 저장하지 않게 사용자 단위로 줄 세운다
    await lock_user_for_quota(db, user_id)
    # 같은 달 매칭(subtract_records 3)이 화면과 같게 달의 첫날부터 읽는다
    start = min(i.estimated_on for i in items).replace(day=1)
    timelines = await _load_timelines(db, user_id, start, today, {i.account_id for i in items})
    # 화면을 연 뒤 동기화로 시장 이름이 바뀌어도 같은 추정을 찾는다
    pending = {(tl.account.id, region_key(*t.key), t.side, t.on): (tl, t) for tl in timelines for t in tl.estimated}
    created = 0
    for item in items:
        pending_key = (item.account_id, region_key(item.ticker, item.market), item.side.value, item.estimated_on)
        found = pending.get(pending_key)
        if found is None:
            continue
        tl, t = found
        price = item.price_krw or round(t.price_krw, 2)
        # 고친 단가는 화면이 보낸 달러 단가, 추정 단가 그대로면 역산한 달러 단가
        price_usd = item.price_usd if item.price_krw else (round(t.price_usd, 4) if t.price_usd else None)
        # 단가를 모르는 추정은 사용자가 단가를 넣어야만 저장한다
        if price <= 0 or (t.price_estimated and item.price_krw is None):
            continue
        del pending[pending_key]
        record = TradeRecord(
            user_id=user_id,
            account_id=item.account_id,
            side=item.side,
            ticker=t.key[0],
            market=t.key[1],
            name=tl.name_for(t.key),
            qty=item.qty or round(t.qty, 4),
            price_krw=price,
            price_usd=price_usd,
            trade_date=item.trade_date or t.on,
            notes=item.notes,
            estimated_on=t.on,
            estimated_qty=round(t.qty, 4),
        )
        record.fee = _confirm_fee(item, tl.account, record)
        db.add(record)
        created += 1
    await db.commit()
    return created, len(items) - created


def _name_for(key: Key, current: PosState | None, acc_series: Series) -> str:
    if current and current.name:
        return current.name
    for _, states in reversed(acc_series):
        s = states.get(key)
        if s and s.name:
            return s.name
    return key[0]


def resolve_period(period: str, year: int, month: int | None) -> tuple[date, date]:
    """period=month|year → (start, end) — end는 말일 포함."""
    if period == "month":
        if month is None:
            raise ValueError("month is required for period=month")
        next_first = date(year + (month == 12), (month % 12) + 1, 1)
        return date(year, month, 1), next_first - timedelta(days=1)
    return date(year, 1, 1), date(year, 12, 31)
