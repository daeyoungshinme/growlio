"""추정·기록 병합 규칙(trade_timeline) 테스트 — plans/233."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.services.portfolio.trade_timeline import (
    SOURCE_ESTIMATED,
    SOURCE_MANUAL,
    PosState,
    build_lots,
    estimate_events,
    subtract_records,
    unify_markets,
)

KEY = ("005930", "KOSPI")
US = ("AAPL", "NASDAQ")
START, END = date(2026, 10, 1), date(2026, 10, 31)


def _d(day, month=10):
    return date(2026, month, day)


def _s(qty, avg=70_000, cur=70_000, **kw):
    return PosState(qty=qty, avg_price=avg, current_price=cur, **kw)


def _r(side, qty, on, price=70_000, fee=None, est=None, est_qty=None):
    return SimpleNamespace(
        side=side, qty=qty, price_krw=price, fee=fee, trade_date=on, estimated_on=est, estimated_qty=est_qty
    )


def _merge(series, *records, key=KEY):
    left, recorded = subtract_records(estimate_events(series), list(records), series, lambda _: key)
    return left, recorded


def _qty(trades):
    return [(t.side, t.on, t.qty) for t in trades]


TWO_BUYS = [(_d(30, 9), {}), (_d(5), {KEY: _s(10)}), (_d(20), {KEY: _s(15)})]


class TestSubtract:
    def test_confirming_one_keeps_the_other(self):
        left, recorded = _merge(TWO_BUYS, _r("BUY", 10, _d(5), est=_d(5), est_qty=10))
        assert _qty(left) == [("BUY", _d(20), 5)]
        lot = build_lots(recorded + left, START, END)[KEY]
        assert lot.bought_qty == 15
        assert lot.sources == {SOURCE_ESTIMATED, SOURCE_MANUAL}

    def test_manual_record_near_estimate_replaces_only_that_one(self):
        assert _qty(_merge(TWO_BUYS, _r("BUY", 10, _d(4)))[0]) == [("BUY", _d(20), 5)]

    def test_monthly_lump_record_covers_whole_month(self):
        assert _merge(TWO_BUYS, _r("BUY", 15, _d(5)))[0] == []

    def test_day_trade_leftover_does_not_eat_other_estimate(self):
        # 10/5 하루에 14주 사고 4주 팔아 순증 10주 — 남는 4주로 10/20 추정을 깎으면 안 된다
        left, _ = _merge(TWO_BUYS, _r("BUY", 14, _d(5)), _r("SELL", 4, _d(5)))
        assert _qty(left) == [("BUY", _d(20), 5)]

    def test_more_bought_same_day_after_confirming(self):
        """확정 뒤 같은 날 더 사면 늘어난 만큼만, 남은 금액으로 나눈 단가로 추정에 남는다."""
        series = [(_d(30, 9), {}), (_d(5), {KEY: _s(15, avg=72_000)})]
        [left] = _merge(series, _r("BUY", 10, _d(5), price=70_000, est=_d(5), est_qty=10))[0]
        assert left.qty == 5
        assert left.price_krw == pytest.approx(76_000)

    def test_prior_month_record_covers_estimate_after_month_start(self):
        series = [(_d(30, 9), {}), (_d(2), {KEY: _s(10)})]
        assert _merge(series, _r("BUY", 10, _d(30, 9)))[0] == []

    def test_unrelated_month_record_leaves_estimate(self):
        assert len(_merge(TWO_BUYS, _r("BUY", 10, _d(5, 9)))[0]) == 2

    def test_split_sell_same_day_keeps_lot_share(self):
        # 기존 10 + 이번 달 10 → 하루 10주 매도 중 4주만 확정: 합치면 추정 10주 매도와 같은 몫(5주)
        series = [(_d(30, 9), {KEY: _s(10)}), (_d(5), {KEY: _s(20)}), (_d(20), {KEY: _s(10)})]
        left, recorded = _merge(series, _r("SELL", 4, _d(20), est=_d(20), est_qty=4))
        assert _qty(left) == [("BUY", _d(5), 10), ("SELL", _d(20), 6)]
        assert build_lots(recorded + left, START, END)[KEY].qty == pytest.approx(5)

    def test_confirmed_record_whose_estimate_disappeared(self):
        series = [(_d(30, 9), {KEY: _s(10, avg=60_000)}), (_d(5), {KEY: _s(10, avg=60_000)})]
        left, [t] = _merge(series, _r("SELL", 3, _d(5), est=_d(5), est_qty=3))
        assert left == []
        assert (t.held_before, t.realized_pnl) == (10, 30_000)


class TestUnifyMarkets:
    def test_one_day_market_flip_is_not_a_trade(self):
        """키움이 하루만 NYSE → NASDAQ으로 저장해도 매도·재매수로 보지 않는다(운영에서 5번 확인)."""
        nyse, nasdaq = ("SPY", "NYSE"), ("SPY", "NASDAQ")
        series = [(_d(1), {nyse: _s(31)}), (_d(2), {nasdaq: _s(31)}), (_d(3), {nyse: _s(33)})]
        assert len(estimate_events(series)) == 3 + 1
        [e] = estimate_events(unify_markets(series))
        assert (e.key, e.side, e.on, e.qty) == (nyse, "BUY", _d(3), 2)

    def test_domestic_and_overseas_same_code_stay_apart(self):
        states = {("ABC", "KOSPI"): _s(1), ("ABC", "NYSE"): _s(2)}
        assert unify_markets([(_d(1), states)])[0][1].keys() == states.keys()

    def test_rows_split_by_market_are_summed(self):
        states = {("SPY", "NYSE"): _s(1), ("SPY", "NASDAQ"): _s(2)}
        [(_, merged)] = unify_markets([(_d(1), states)])
        assert [s.qty for s in merged.values()] == [3]


class TestBuyPrice:
    def test_buy_far_above_average_but_at_market_is_trusted(self):
        # 운영 사례: 평단 284달러 종목을 시세 707달러에 추가 매수
        prev = _s(43, 376_985, 939_253, avg_price_usd=284.3923, usd_rate=1325.58)
        cur = _s(46, 413_531, 937_379, avg_price_usd=311.9862, usd_rate=1325.48)
        [e] = estimate_events([(_d(1), {US: prev}), (_d(2), {US: cur})])
        assert not e.price_estimated
        assert e.price_usd == pytest.approx(707.5, abs=0.5)

    def test_average_reset_still_needs_check(self):
        # 평단 기준이 통째로 바뀐 날 — 역산값이 시세와도 동떨어진다
        series = [(_d(1), {KEY: _s(169, 22_363, 34_460)}), (_d(2), {KEY: _s(199, 34_463, 34_235)})]
        [e] = estimate_events(series)
        assert e.price_estimated


class TestSell:
    def test_full_sell_uses_previous_price(self):
        [e] = estimate_events([(_d(1), {KEY: _s(10, 60_000, 65_000)}), (_d(2), {})])
        assert (e.side, e.qty, e.price_krw, e.realized_pnl) == ("SELL", 10, 65_000, 50_000)
        assert not e.price_estimated

    def test_unknown_price(self):
        [e] = estimate_events([(_d(1), {KEY: _s(10, cur=None)}), (_d(2), {})])
        assert e.price_estimated
        assert e.realized_pnl is None

    def test_overseas_pnl_excludes_fx_move(self):
        prev = _s(10, 100 * 1300, 110 * 1300, avg_price_usd=100, usd_rate=1300)
        cur = _s(4, 100 * 1400, 110 * 1400, avg_price_usd=100, usd_rate=1400)
        [e] = estimate_events([(_d(1), {US: prev}), (_d(2), {US: cur})])
        assert e.price_usd == pytest.approx(110)
        assert e.realized_pnl == pytest.approx(6 * 10 * 1400)

    def test_manual_sell_pnl_from_prior_snapshot_and_fee(self):
        series = [(_d(1), {KEY: _s(10, 60_000)}), (_d(2), {KEY: _s(5, 60_000)})]
        left, [t] = _merge(series, _r("SELL", 5, _d(2), price=66_000, fee=1_000))
        assert left == []
        assert t.realized_pnl == 29_000

    def test_manual_sell_without_snapshot_unknown(self):
        _, [t] = _merge([], _r("SELL", 5, _d(2)))
        assert t.realized_pnl is None
