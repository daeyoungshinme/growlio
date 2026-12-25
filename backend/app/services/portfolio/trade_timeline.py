"""스냅샷 추정 + 매매 기록을 거래 단위로 합치는 순수 함수(plans/233) — 기간별 매수·매도 내역의 공통 재료.

연속한 두 스냅샷 사이의 보유 수량 증감을 매수·매도 한 건으로 추정하고(`estimate_events`), 사용자가 기록한 수량만큼
추정에서 뺀다(`subtract_records`). 종목 단위로 통째로 바꾸면 한 건만 확정해도 나머지 추정이 사라진다.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.constants import DOMESTIC_MARKETS
from app.enums import TradeSide

SOURCE_ESTIMATED = "ESTIMATED"
SOURCE_MANUAL = "MANUAL"
SOURCE_MIXED = "MIXED"  # 종목 합계에 기록과 추정이 섞임

_IMPLIED_PRICE_TOLERANCE = 0.5  # 역산 단가가 직후 평단·현재가 모두의 ±50% 밖이면 비정상으로 본다
_QTY_EPS = 1e-6

Key = tuple[str, str]  # (ticker, market)

# 연결 없는 수기 기록이 설명하는 추정의 스냅샷 날짜 범위(거래일 기준). 앞 1일은 미국 거래일·KST 차이, 뒤는 동기화 공백
RECORD_MATCH_BEFORE_DAYS = 1
RECORD_MATCH_AFTER_DAYS = 7

Series = list[tuple[date, dict[Key, "PosState"]]]


@dataclass
class PosState:
    """스냅샷 1개 시점의 종목 상태(계산에 필요한 필드만)."""

    qty: float
    avg_price: float  # KRW
    avg_price_usd: float | None = None
    current_price: float | None = None  # KRW
    usd_rate: float | None = None
    name: str = ""


@dataclass
class Lot:
    """이번 기간 매수분 누적 상태."""

    bought_qty: float = 0.0
    bought_cost: float = 0.0
    qty: float = 0.0
    cost: float = 0.0
    realized_pnl: float = 0.0
    realized_basis: float = 0.0
    first_buy_date: date | None = None
    partially_sold: bool = False
    price_estimated: bool = False
    sources: set[str] = field(default_factory=set)

    def buy(self, qty: float, unit_price: float, on: date, fee: float = 0.0) -> None:
        amount = qty * unit_price + fee
        self.bought_qty += qty
        self.bought_cost += amount
        self.qty += qty
        self.cost += amount
        if self.first_buy_date is None or on < self.first_buy_date:
            self.first_buy_date = on

    def sell(self, qty: float, unit_price: float | None, fee: float = 0.0) -> None:
        """lot에서 qty만큼 이동평균 원가로 차감. unit_price가 없으면 실현손익 0으로 처리."""
        qty = min(qty, self.qty)
        if qty <= _QTY_EPS:
            return
        basis = self.cost * qty / self.qty
        proceeds = qty * unit_price - fee if unit_price else basis
        self.realized_pnl += proceeds - basis
        self.realized_basis += basis
        self.qty -= qty
        self.cost -= basis
        self.partially_sold = True
        if self.qty <= _QTY_EPS:
            self.qty = 0.0
            self.cost = 0.0


@dataclass
class TimelineTrade:
    """매수·매도 한 건 — 추정이면 `record`가 None."""

    key: Key
    side: str  # TradeSide
    on: date  # 추정은 스냅샷 날짜, 기록은 거래일
    qty: float
    price_krw: float  # 0이면 모름(매도 추정에 현재가가 없을 때)
    price_usd: float | None = None
    fee: float = 0.0
    price_estimated: bool = False  # 단가를 역산하지 못해 대체했거나 모른다 — 그대로 확정하면 안 된다
    estimated_on: date | None = None
    held_before: float | None = None  # 직전 보유 수량(매도를 이번 기간 매수분에 비례 배분할 때)
    avg_before: float | None = None  # 직전 평단(원화, 매도일 환율)
    record: Any | None = None

    @property
    def source(self) -> str:
        return SOURCE_ESTIMATED if self.record is None else SOURCE_MANUAL

    @property
    def realized_pnl(self) -> float | None:
        """보유 전체 평단 기준 매도 손익 — 매수이거나 단가·평단을 모르면 None."""
        if self.side != TradeSide.SELL or not self.avg_before or not self.price_krw:
            return None
        return self.qty * (self.price_krw - self.avg_before) - self.fee


def _is_near(value: float, reference: float | None) -> bool:
    return reference is not None and abs(value - reference) <= reference * _IMPLIED_PRICE_TOLERANCE


def _implied_unit_price_krw(prev: PosState | None, cur: PosState, added_qty: float) -> tuple[float, bool]:
    """수량 증가분의 매수 단가(KRW)와 대체 사용 여부를 반환한다."""
    q0 = prev.qty if prev else 0.0
    if cur.avg_price_usd and cur.usd_rate and (prev is None or prev.avg_price_usd is not None):
        a0_usd = (prev.avg_price_usd or 0.0) if prev else 0.0
        implied_usd = (cur.qty * cur.avg_price_usd - q0 * a0_usd) / added_qty
        implied = implied_usd * cur.usd_rate
        reference = cur.avg_price_usd * cur.usd_rate
    else:
        a0 = prev.avg_price if prev else 0.0
        implied = (cur.qty * cur.avg_price - q0 * a0) / added_qty
        reference = cur.avg_price

    # 많이 오른 종목은 정상 추가 매수도 평단과 50% 넘게 벌어진다 — 그날 현재가와 비슷하면 믿는다
    if implied > 0 and (reference <= 0 or _is_near(implied, reference) or _is_near(implied, cur.current_price)):
        return implied, False
    fallback = cur.current_price or cur.avg_price or 0.0
    return float(fallback), True


def _avg_krw(prev: PosState | None, rate: float | None) -> float | None:
    """직전 평단(원화). 달러 평단이 있으면 매도 시점 환율로 — 원화 평단은 전날 환율이라 환율 변동이 손익에 섞인다."""
    if prev is None:
        return None
    rate = rate or prev.usd_rate
    if prev.avg_price_usd and rate:
        return prev.avg_price_usd * rate
    return prev.avg_price or None


def _to_usd(price: float, state: PosState | None) -> float | None:
    if state is None or not state.avg_price_usd or not state.usd_rate or not price:
        return None
    return price / state.usd_rate


def _event(key: Key, on: date, prev: PosState | None, cur: PosState | None) -> TimelineTrade | None:
    q0 = prev.qty if prev else 0.0
    delta = (cur.qty if cur else 0.0) - q0
    if delta > _QTY_EPS and cur is not None:
        unit, fallback = _implied_unit_price_krw(prev, cur, delta)
        return TimelineTrade(
            key, TradeSide.BUY, on, delta, unit, _to_usd(unit, cur), price_estimated=fallback, estimated_on=on
        )
    if delta < -_QTY_EPS:
        # 전량 매도면 그날 현재가가 없다 → 직전 현재가
        priced = cur if cur and cur.current_price else prev
        price = (priced.current_price if priced else None) or 0.0
        return TimelineTrade(
            key,
            TradeSide.SELL,
            on,
            -delta,
            price,
            _to_usd(price, priced),
            price_estimated=not price,
            estimated_on=on,
            held_before=q0,
            avg_before=_avg_krw(prev, priced.usd_rate if priced else None),
        )
    return None


def estimate_events(series: Series) -> list[TimelineTrade]:
    """날짜순 스냅샷 시계열(첫 원소=기준, 그 보유분은 기존 보유)에서 매수·매도를 추정한다."""
    events: list[TimelineTrade] = []
    for (_, prev_states), (on, states) in zip(series, series[1:], strict=False):
        for key in sorted(set(prev_states) | set(states)):
            event = _event(key, on, prev_states.get(key), states.get(key))
            if event is not None:
                events.append(event)
    return events


def _state_before(series: Series, key: Key, on: date) -> PosState | None:
    before = [states for d, states in series if d < on]
    return before[-1].get(key) if before else None


def _consume(event: TimelineTrade, qty: float, price_krw: float) -> float:
    """추정에서 기록된 수량을 빼고 뺀 수량을 반환한다. 남은 매수 단가는 기록 단가를 뺀 나머지로 다시 구한다."""
    taken = min(qty, event.qty)
    left = event.qty - taken
    if left > _QTY_EPS and event.side == TradeSide.BUY:
        rest = (event.qty * event.price_krw - taken * price_krw) / left
        tolerance = event.price_krw * _IMPLIED_PRICE_TOLERANCE
        if abs(rest - event.price_krw) <= tolerance:
            if event.price_usd:
                event.price_usd *= rest / event.price_krw
            event.price_krw = rest
    if event.held_before is not None:
        event.held_before -= taken
    event.qty = left if left > _QTY_EPS else 0.0
    return taken


def _netted_qty(trade: TimelineTrade, trades: list[TimelineTrade]) -> float:
    """같은 날 반대 매매 기록 수량 — 스냅샷에는 순증감만 남아 추정에서 찾을 수 없는 몫."""
    return sum(t.qty for t in trades if t.key == trade.key and t.side != trade.side and t.on == trade.on)


def subtract_records(
    events: list[TimelineTrade], records: list[Any], series: Series, key_of: Callable[[Any], Key]
) -> tuple[list[TimelineTrade], list[TimelineTrade]]:
    """(남은 추정, 기록 거래)를 반환한다. `events`는 수정된다.

    1. 추정을 확정한 기록(`estimated_on`)은 그 추정에서 확정 당시 수량만큼 — 날짜·수량을 고쳐도 되살아나지 않는다.
    2. 직접 적은 기록은 거래일 근처 추정에서 수량만큼.
    3. 그래도 남으면 같은 달 추정에서 — 한 달치를 한 건으로 적은 기록이 추정과 이중 집계되지 않게.
    """
    pool: dict[tuple[Key, str], list[TimelineTrade]] = defaultdict(list)
    for e in events:
        pool[(e.key, e.side)].append(e)
    trades: list[TimelineTrade] = []
    loose: list[TimelineTrade] = []
    for r in sorted(records, key=lambda r: r.trade_date):
        t = TimelineTrade(
            key_of(r),
            r.side,
            r.trade_date,
            float(r.qty),
            float(r.price_krw),
            price_usd=float(r.price_usd) if getattr(r, "price_usd", None) else None,
            fee=float(r.fee or 0),
            record=r,
        )
        t.estimated_on = r.estimated_on
        prev = _state_before(series, t.key, t.estimated_on or t.on)
        t.avg_before = _avg_krw(prev, None) if t.side == TradeSide.SELL else None
        trades.append(t)
        if t.estimated_on is None:
            loose.append(t)
            continue
        event = next((e for e in pool[(t.key, t.side)] if e.on == t.estimated_on), None)
        if event is None:
            t.held_before = prev.qty if prev else None
            continue
        t.held_before, t.avg_before = event.held_before, event.avg_before
        _consume(event, float(r.estimated_qty or r.qty), t.price_krw)

    for t in loose:
        candidates = pool[(t.key, t.side)]
        left = t.qty
        lo, hi = t.on - timedelta(days=RECORD_MATCH_BEFORE_DAYS), t.on + timedelta(days=RECORD_MATCH_AFTER_DAYS)
        near = sorted((e for e in candidates if lo <= e.on <= hi), key=lambda e: (e.on < t.on, abs((e.on - t.on).days)))
        for e in near:
            left -= _consume(e, left, t.price_krw)
        left -= _netted_qty(t, trades)
        for e in candidates:
            if left > _QTY_EPS and (e.on.year, e.on.month) == (t.on.year, t.on.month):
                left -= _consume(e, left, t.price_krw)
    return [e for e in events if e.qty > 0], trades


def build_lots(trades: list[TimelineTrade], start: date, end: date) -> dict[Key, Lot]:
    """기간 [start, end] 매수분 lot. 매도는 기간 뒤(오늘까지)도 반영한다."""
    lots: dict[Key, Lot] = {}
    for t in sorted(trades, key=lambda t: (t.on, 0 if t.side == TradeSide.BUY else 1)):
        if t.side == TradeSide.BUY:
            if start <= t.on <= end:
                lot = lots.setdefault(t.key, Lot())
                lot.buy(t.qty, t.price_krw, t.on, t.fee)
                lot.price_estimated = lot.price_estimated or t.price_estimated
                lot.sources.add(t.source)
        elif t.on >= start and t.key in lots:
            lot = lots[t.key]
            # 추정·확정 매도는 보유분 중 이번 기간 매수분 비율만큼. 직접 적은 매도는 이번 기간 매수분에서 먼저 뺀다
            share = min(lot.qty / t.held_before, 1.0) if t.estimated_on and t.held_before else 1.0
            lot.sell(t.qty * share, t.price_krw, t.fee * share)
    return lots


def _region(market: str) -> str:
    return "DOMESTIC" if market.upper() in DOMESTIC_MARKETS else "OVERSEAS"


def region_key(ticker: str, market: str) -> Key:
    """시장 이름이 흔들려도 같은 종목이면 같은 키 — 국내/해외만 구분한다."""
    return ticker, _region(market)


def merge_state(states: dict[Key, PosState], key: Key, s: PosState) -> None:
    """같은 스냅샷 안 동일 종목 행은 수량 가중 합산."""
    existing = states.get(key)
    if existing is None:
        states[key] = s
        return
    total = existing.qty + s.qty
    if total > 0:
        existing.avg_price = (existing.avg_price * existing.qty + s.avg_price * s.qty) / total
        if existing.avg_price_usd is not None and s.avg_price_usd is not None:
            existing.avg_price_usd = (existing.avg_price_usd * existing.qty + s.avg_price_usd * s.qty) / total
        else:
            # 한쪽에만 USD 평단이 있으면 합산 수량과 짝이 맞는 USD 평단이 없다 → KRW 역산으로 폴백
            existing.avg_price_usd = None
    existing.qty = total
    existing.current_price = existing.current_price or s.current_price


def unify_markets(series: Series) -> Series:
    """날짜마다 흔들리는 시장 이름을 종목별로 가장 많이 나온 이름 하나로 맞춘다.

    키움 해외 종목은 거래소를 못 찾은 날 NASDAQ으로 저장된다. 그대로 비교하면 수량이 그대로인데도 전량 매도 뒤
    재매수로 보이고, 그 가짜 매도를 확정하면 해외 실현손익까지 틀어진다(plans/234).
    """
    counts: dict[Key, Counter[str]] = defaultdict(Counter)
    for _, states in series:
        for ticker, market in states:
            counts[region_key(ticker, market)][market] += 1
    unified: Series = []
    for on, states in series:
        merged: dict[Key, PosState] = {}
        for (ticker, market), state in states.items():
            name = counts[region_key(ticker, market)].most_common(1)[0][0]
            merge_state(merged, (ticker, name), state)
        unified.append((on, merged))
    return unified


def position_key_aligner(state_maps: list[dict[Key, PosState]]) -> Callable[[Any], Key]:
    """수기 기록의 market을 같은 종목 포지션의 market으로 맞추는 key 함수.

    기록의 market은 종목 검색(네이버 typeCode·Yahoo 거래소)에서 오고, 포지션의 market은 브로커가
    정한다(국내는 코스닥도 "KOSPI", 토스 해외는 "US", Arca ETF는 NYSE/AMEX 혼재). 정확 일치로
    매칭하면 같은 종목이 추정·기록으로 이중 집계되거나 현재 보유 0으로 잘린다. 그래서 ticker와
    국내/해외 구분이 같으면 포지션 쪽 market을 쓴다(뒤 스냅샷 우선).
    """
    known: dict[tuple[str, str], str] = {}
    for states in state_maps:
        for ticker, market in states:
            known[(ticker, _region(market))] = market

    def key_of(t: Any) -> Key:
        return (t.ticker, known.get((t.ticker, _region(t.market)), t.market))

    return key_of
