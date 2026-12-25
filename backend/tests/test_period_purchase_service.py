"""기간별 매수 종목·수익률 추정(period_purchase_service) 테스트."""

from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.schemas.trade import EstimateConfirmItem
from app.services.portfolio.period_purchase_service import (
    _to_state,
    calc_trade_fee,
    confirm_estimates,
    get_period_purchases,
    resolve_period,
)
from app.services.portfolio.trade_timeline import (
    SOURCE_ESTIMATED,
    SOURCE_MANUAL,
    PosState,
    build_lots,
    estimate_events,
    merge_state,
    subtract_records,
)

START = date(2026, 10, 1)
END = date(2026, 10, 31)
KEY = ("005930", "KOSPI")
US_KEY = ("AAPL", "NASDAQ")


def estimate_lots(series, start, end):
    return build_lots(estimate_events(series), start, end)


def lots_from_trades(trades, start, end):
    _, recorded = subtract_records([], trades, [], lambda t: (t.ticker, t.market))
    return build_lots(recorded, start, end)


def _s(qty, avg, cur=None, **kw):
    return PosState(qty=qty, avg_price=avg, current_price=cur, **kw)


class TestResolvePeriod:
    def test_month(self):
        assert resolve_period("month", 2026, 2) == (date(2026, 2, 1), date(2026, 2, 28))

    def test_december(self):
        assert resolve_period("month", 2026, 12) == (date(2026, 12, 1), date(2026, 12, 31))

    def test_year(self):
        assert resolve_period("year", 2026, None) == (date(2026, 1, 1), date(2026, 12, 31))

    def test_month_requires_month(self):
        with pytest.raises(ValueError, match="month is required"):
            resolve_period("month", 2026, None)


class TestEstimateLots:
    def test_new_buy(self):
        series = [
            (date(2026, 9, 30), {}),
            (date(2026, 10, 2), {KEY: _s(10, 70_000, 71_000)}),
        ]
        lot = estimate_lots(series, START, END)[KEY]
        assert lot.bought_qty == 10
        assert lot.bought_cost == pytest.approx(700_000)
        assert lot.first_buy_date == date(2026, 10, 2)
        assert not lot.price_estimated

    def test_additional_buy_back_solves_unit_price(self):
        # 기존 10주@60,000 → 15주 평단 62,000 : 추가 5주 단가 = (15*62000 - 10*60000)/5 = 66,000
        series = [
            (date(2026, 9, 30), {KEY: _s(10, 60_000)}),
            (date(2026, 10, 5), {KEY: _s(15, 62_000, 66_500)}),
        ]
        lot = estimate_lots(series, START, END)[KEY]
        assert lot.bought_qty == 5
        assert lot.bought_cost == pytest.approx(330_000)

    def test_buy_outside_period_ignored(self):
        series = [
            (date(2026, 9, 1), {}),
            (date(2026, 9, 15), {KEY: _s(10, 70_000)}),
            (date(2026, 10, 2), {KEY: _s(10, 70_000)}),
        ]
        assert estimate_lots(series, START, END) == {}

    def test_partial_sell_reduces_pro_rata(self):
        # 기존 10주 + 이번달 10주 → 20주 중 10주 매도: 이번달분은 절반(5주) 차감
        series = [
            (date(2026, 9, 30), {KEY: _s(10, 50_000)}),
            (date(2026, 10, 2), {KEY: _s(20, 55_000, 60_000)}),
            (date(2026, 10, 20), {KEY: _s(10, 55_000, 70_000)}),
        ]
        lot = estimate_lots(series, START, END)[KEY]
        assert lot.bought_qty == 10
        assert lot.qty == pytest.approx(5)
        assert lot.partially_sold
        # 이번달 단가 60,000 → 5주를 70,000에 매도: +50,000
        assert lot.realized_pnl == pytest.approx(50_000)

    def test_full_sell_after_period(self):
        series = [
            (date(2026, 9, 30), {}),
            (date(2026, 10, 2), {KEY: _s(10, 70_000, 70_000)}),
            (date(2026, 11, 3), {}),
        ]
        lot = estimate_lots(series, START, END)[KEY]
        assert lot.qty == 0
        assert lot.partially_sold
        # 매도 단가는 직전 스냅샷 현재가(70,000)로 추정 → 실현손익 0
        assert lot.realized_pnl == pytest.approx(0)

    def test_abnormal_implied_price_falls_back(self):
        # 평단이 사용자가 수정해 크게 바뀐 경우 등: 역산 단가 음수 → 현재가 대체
        series = [
            (date(2026, 9, 30), {KEY: _s(10, 100_000)}),
            (date(2026, 10, 2), {KEY: _s(11, 50_000, 52_000)}),
        ]
        lot = estimate_lots(series, START, END)[KEY]
        assert lot.bought_cost == pytest.approx(52_000)
        assert lot.price_estimated

    def test_overseas_uses_usd_avg_and_buy_day_rate(self):
        # 원화 평단은 환율로 매일 재환산되므로 USD 평단으로 역산해야 한다
        series = [
            (date(2026, 9, 30), {US_KEY: _s(10, 200 * 1300, avg_price_usd=200, usd_rate=1300)}),
            (
                date(2026, 10, 2),
                {US_KEY: _s(20, 210 * 1400, 220 * 1400, avg_price_usd=210, usd_rate=1400)},
            ),
        ]
        lot = estimate_lots(series, START, END)[US_KEY]
        # 추가 10주 USD 단가 = (20*210 - 10*200)/10 = 220 → 220*1400
        assert lot.bought_cost == pytest.approx(10 * 220 * 1400)

    def test_empty_series(self):
        assert estimate_lots([], START, END) == {}


def _trade(side, qty, price, d, fee=0, ticker="005930", market="KOSPI", name="삼성전자", **kw):
    fields = {"id": uuid.uuid4(), "notes": None, "estimated_on": None, "estimated_qty": None, **kw}
    return SimpleNamespace(
        side=side, qty=qty, price_krw=price, fee=fee, trade_date=d, ticker=ticker, market=market, name=name, **fields
    )


class TestLotsFromTrades:
    def test_buys_and_sell(self):
        trades = [
            _trade("BUY", 10, 70_000, date(2026, 10, 2), fee=100),
            _trade("BUY", 10, 80_000, date(2026, 10, 10)),
            _trade("SELL", 5, 90_000, date(2026, 10, 20)),
        ]
        lot = lots_from_trades(trades, START, END)[KEY]
        assert lot.bought_qty == 20
        assert lot.bought_cost == pytest.approx(1_500_100)
        assert lot.qty == 15
        # 평균원가 75,005 → 5주 450,000 매도: 450,000 - 375,025
        assert lot.realized_pnl == pytest.approx(450_000 - 1_500_100 / 4)

    def test_buy_outside_period_ignored(self):
        trades = [_trade("BUY", 10, 70_000, date(2026, 9, 2))]
        assert lots_from_trades(trades, START, END) == {}


# ── get_period_purchases (DB mock) ──


def _result(rows=None, scalars=None):
    r = MagicMock()
    r.all.return_value = rows or []
    r.scalars.return_value.all.return_value = scalars or []
    return r


def _pos(snapshot_id, account_id, qty, avg, cur, ticker="005930", market="KOSPI", name="삼성전자"):
    return SimpleNamespace(
        snapshot_id=snapshot_id,
        account_id=account_id,
        ticker=ticker,
        market=market,
        name=name,
        qty=qty,
        avg_price=avg,
        avg_price_usd=None,
        current_price=cur,
        usd_rate=None,
    )


@pytest.fixture
def account():
    return SimpleNamespace(
        id=uuid.uuid4(),
        name="키움 일반",
        asset_type="STOCK_KIWOOM",
        trade_fee_pct_domestic=None,
        trade_fee_pct_overseas=None,
    )


async def test_get_period_purchases_estimated(account):
    base_id, s1_id = uuid.uuid4(), uuid.uuid4()
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _result(scalars=[account]),  # 계좌
            _result(rows=[(account.id, date(2026, 9, 30))]),  # 기준 스냅샷 날짜
            _result(rows=[(base_id, account.id, date(2026, 9, 30)), (s1_id, account.id, date(2026, 10, 7))]),
            _result(scalars=[_pos(s1_id, account.id, 10, 70_000, 77_000)]),  # 포지션
            _result(scalars=[]),  # 수기 기록
        ]
    )
    out = await get_period_purchases(db, uuid.uuid4(), START, END, date(2026, 10, 8))
    assert out["end"] == date(2026, 10, 8)
    assert out["tracking_started"] == []
    [item] = out["items"]
    assert item["source"] == SOURCE_ESTIMATED
    assert item["name"] == "삼성전자"
    assert item["bought_amount_krw"] == 700_000
    assert item["value_krw"] == 770_000
    assert item["return_pct"] == 10.0
    assert out["summary"]["total_pnl_krw"] == 70_000


async def test_get_period_purchases_manual_overrides_and_caps(account):
    s1_id = uuid.uuid4()
    trade = _trade("BUY", 10, 60_000, date(2026, 10, 3), account_id=account.id)
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _result(scalars=[account]),
            _result(rows=[]),  # 기준 스냅샷 없음 → 추적 시작
            _result(rows=[(s1_id, account.id, date(2026, 10, 7))]),
            _result(scalars=[_pos(s1_id, account.id, 4, 60_000, 66_000)]),
            _result(scalars=[trade]),
        ]
    )
    out = await get_period_purchases(db, uuid.uuid4(), START, END, date(2026, 10, 8))
    [item] = out["items"]
    assert item["source"] == SOURCE_MANUAL
    # 기록상 10주지만 현재 4주만 보유 → 4주로 상한
    assert item["held_qty"] == 4
    assert item["partially_sold"]
    assert item["return_pct"] == 10.0
    assert out["tracking_started"][0]["since"] == date(2026, 10, 7)


async def test_get_period_purchases_no_accounts():
    db = AsyncMock()
    db.execute = AsyncMock(return_value=_result(scalars=[]))
    out = await get_period_purchases(db, uuid.uuid4(), START, END, date(2026, 10, 8))
    assert out["items"] == []
    assert out["summary"]["return_pct"] is None


async def test_get_period_purchases_out_of_period_manual_keeps_estimate(account):
    """기간 밖 수기 기록(이후 매도·end 뒤 매수)만 있으면 추정 매수가 사라지면 안 된다."""
    base_id, s1_id = uuid.uuid4(), uuid.uuid4()
    later = [
        _trade("SELL", 5, 80_000, date(2026, 11, 5)),
        _trade("BUY", 3, 75_000, date(2026, 11, 6)),
    ]
    for t in later:
        t.account_id = account.id
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _result(scalars=[account]),
            _result(rows=[(account.id, date(2026, 9, 30))]),
            _result(rows=[(base_id, account.id, date(2026, 9, 30)), (s1_id, account.id, date(2026, 10, 7))]),
            _result(scalars=[_pos(s1_id, account.id, 10, 70_000, 77_000)]),
            _result(scalars=later),
        ]
    )
    out = await get_period_purchases(db, uuid.uuid4(), START, END, date(2026, 11, 10))
    [item] = out["items"]
    assert item["source"] == SOURCE_ESTIMATED
    assert item["bought_amount_krw"] == 700_000


class TestMergeState:
    def test_usd_avg_dropped_when_only_one_row_has_it(self):
        states: dict = {}
        a = _pos(None, None, 10, 1_300_000, None, ticker="AAPL", market="NASDAQ")
        a.avg_price_usd, a.usd_rate = 1000.0, 1300.0
        b = _pos(None, None, 10, 1_400_000, None, ticker="AAPL", market="NASDAQ")
        merge_state(states, US_KEY, _to_state(a))
        merge_state(states, US_KEY, _to_state(b))
        merged = states[US_KEY]
        assert merged.qty == 20
        assert merged.avg_price == 1_350_000
        # 10주분 USD 평단이 20주에 붙으면 역산이 틀어진다 → KRW 폴백
        assert merged.avg_price_usd is None

    def test_usd_avg_weighted_when_both_rows_have_it(self):
        states: dict = {}
        for qty, usd in ((10, 100.0), (30, 200.0)):
            p = _pos(None, None, qty, usd * 1300, None, ticker="AAPL", market="NASDAQ")
            p.avg_price_usd, p.usd_rate = usd, 1300.0
            merge_state(states, US_KEY, _to_state(p))
        assert states[US_KEY].avg_price_usd == pytest.approx(175.0)


@pytest.mark.parametrize(
    ("trade_market", "pos_market", "ticker"),
    [
        ("KOSDAQ", "KOSPI", "247540"),  # 브로커는 코스닥 종목도 "KOSPI"로 저장
        ("NYSE", "US", "SPY"),  # 토스 해외 센티널
    ],
)
async def test_get_period_purchases_manual_matches_position_market(account, trade_market, pos_market, ticker):
    """검색에서 온 market과 브로커 포지션 market이 달라도 같은 종목으로 매칭한다."""
    base_id, s1_id = uuid.uuid4(), uuid.uuid4()
    trade = _trade("BUY", 10, 60_000, date(2026, 10, 3), ticker=ticker, market=trade_market, name="종목")
    trade.account_id = account.id
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _result(scalars=[account]),
            _result(rows=[(account.id, date(2026, 9, 30))]),
            _result(rows=[(base_id, account.id, date(2026, 9, 30)), (s1_id, account.id, date(2026, 10, 7))]),
            _result(scalars=[_pos(s1_id, account.id, 10, 60_000, 66_000, ticker=ticker, market=pos_market)]),
            _result(scalars=[trade]),
        ]
    )
    out = await get_period_purchases(db, uuid.uuid4(), START, END, date(2026, 10, 8))
    # 추정·기록 이중 집계 없이 기록 1건, 현재 보유(10주)로 평가
    [item] = out["items"]
    assert item["source"] == SOURCE_MANUAL
    assert item["market"] == pos_market
    assert item["held_qty"] == 10
    assert item["return_pct"] == 10.0


# ── 거래 목록·추정 확정 (plans/233) ──

BASE_DAY, BUY_DAY, SELL_DAY = date(2026, 9, 30), date(2026, 10, 7), date(2026, 10, 9)
TODAY = date(2026, 10, 10)


def _db(account, records):
    """기존 10주@60,000 → 10/7 추가 10주@80,000 → 10/9 5주 매도(현재가 90,000)."""
    ids = [uuid.uuid4() for _ in range(3)]
    results = [
        _result(scalars=[account]),
        _result(rows=[]),
        _result(rows=[(i, account.id, d) for i, d in zip(ids, (BASE_DAY, BUY_DAY, SELL_DAY), strict=True)]),
        _result(
            scalars=[
                _pos(ids[0], account.id, 10, 60_000, 60_000),
                _pos(ids[1], account.id, 20, 70_000, 80_000),
                _pos(ids[2], account.id, 15, 70_000, 90_000),
            ]
        ),
        _result(scalars=records),
    ]
    db = AsyncMock()
    db.add = MagicMock()
    db.execute = AsyncMock(side_effect=results)
    return db


async def _confirm(account, records, *items):
    db = _db(account, records)
    db.execute.side_effect = [_result(), *list(db.execute.side_effect)]  # 사용자 행 잠금
    counts = await confirm_estimates(db, uuid.uuid4(), list(items), TODAY)
    db.commit.assert_awaited_once()
    saved = [c.args[0] for c in db.add.call_args_list]
    for r in saved:
        r.id = uuid.uuid4()
    return counts, saved


def _item(account, side, on, **kw):
    return EstimateConfirmItem(account_id=account.id, ticker="005930", market="KOSPI", side=side, estimated_on=on, **kw)


async def test_trades_and_sell_summary(account):
    out = await get_period_purchases(_db(account, []), uuid.uuid4(), START, END, TODAY)
    sell, buy = out["trades"]
    assert (sell["side"], sell["qty"], sell["price_krw"], sell["trade_id"]) == ("SELL", 5, 90_000, None)
    # 보유 전체 평단 70,000 기준
    assert sell["realized_pnl_krw"] == 100_000
    assert (buy["side"], buy["qty"], buy["price_krw"], buy["realized_pnl_krw"]) == ("BUY", 10, 80_000, None)
    assert out["sell_summary"] == {"sold_amount_krw": 450_000, "realized_pnl_krw": 100_000, "unknown_pnl_count": 0}
    # 시작 직전 여유분으로 읽은 스냅샷이 있으면 "추적 시작" 안내가 아니다
    assert out["tracking_started"] == []


async def test_confirming_keeps_totals_and_skips_second_time(account):
    before = await get_period_purchases(_db(account, []), uuid.uuid4(), START, END, TODAY)
    items = [_item(account, "BUY", BUY_DAY), _item(account, "SELL", SELL_DAY, fee=None)]
    counts, saved = await _confirm(account, [], *items)
    assert counts == (2, 0)
    assert [(r.side, float(r.qty), r.trade_date, r.estimated_on) for r in saved] == [
        ("BUY", 10, BUY_DAY, BUY_DAY),
        ("SELL", 5, SELL_DAY, SELL_DAY),
    ]
    after = await get_period_purchases(_db(account, saved), uuid.uuid4(), START, END, TODAY)
    assert after["summary"] == before["summary"]
    assert after["sell_summary"] == before["sell_summary"]
    assert {t["source"] for t in after["trades"]} == {SOURCE_MANUAL}
    assert after["items"][0]["source"] == SOURCE_MANUAL

    counts, saved_again = await _confirm(account, saved, *items)
    assert counts == (0, 2)
    assert saved_again == []


async def test_confirm_finds_estimate_after_market_label_changed(account):
    """화면을 연 뒤 시장 이름이 바뀌어도(국내 안에서 KOSPI·KOSDAQ) 같은 추정을 확정한다."""
    item = _item(account, "BUY", BUY_DAY).model_copy(update={"market": "KOSDAQ"})
    counts, saved = await _confirm(account, [], item)
    assert counts == (1, 0)
    assert saved[0].market == "KOSPI"


async def test_same_estimate_twice_in_one_request_saved_once(account):
    item = _item(account, "BUY", BUY_DAY)
    counts, saved = await _confirm(account, [], item, item)
    assert counts == (1, 1)
    assert len(saved) == 1


async def test_edited_confirmation_replaces_estimate(account):
    """날짜를 지난달로, 수량을 다르게 고쳐도 추정이 되살아나지 않는다. 매도 추정은 그대로 남는다."""
    edited = _item(account, "BUY", BUY_DAY, trade_date=date(2026, 9, 1), qty=8, price_krw=79_000, notes="실제")
    _, saved = await _confirm(account, [], edited)
    assert (saved[0].qty, saved[0].price_krw, saved[0].notes, saved[0].estimated_qty) == (8, 79_000, "실제", 10)
    out = await get_period_purchases(_db(account, saved), uuid.uuid4(), START, END, TODAY)
    assert [(t["side"], t["source"]) for t in out["trades"]] == [("SELL", SOURCE_ESTIMATED)]


async def test_unpriced_estimate_needs_price(account):
    def _unpriced():
        db = _db(account, [])
        results = list(db.execute.side_effect)
        for p in results[3].scalars.return_value.all.return_value:
            p.current_price = None
        db.execute.side_effect = [_result(), *results]
        return db

    assert await confirm_estimates(_unpriced(), uuid.uuid4(), [_item(account, "SELL", SELL_DAY)], TODAY) == (0, 1)
    priced = _item(account, "SELL", SELL_DAY, price_krw=91_000)
    assert await confirm_estimates(_unpriced(), uuid.uuid4(), [priced], TODAY) == (1, 0)


# ── 확정할 때 수수료 자동 계산 (plans/236) ──


# 프론트 `utils/__tests__/tradeFee.test.ts`와 같은 표 — 두 계산이 어긋나지 않게 함께 고친다
@pytest.mark.parametrize(
    ("qty", "price", "pct", "fee"),
    [
        (10, 80_000, 0.015, 120),
        (5, 90_000, 0.0140527, 63),
        (1, 10_000, 0.005, 1),  # 0.5원은 올린다
        (1, 9_000, 0.005, 0),
        (2.5, 280_000, 0.25, 1_750),
        (3, 70_000, 0, 0),
    ],
)
def test_calc_trade_fee(qty, price, pct, fee):
    assert calc_trade_fee(qty, price, pct) == fee


@pytest.mark.parametrize(
    ("extra", "fee"),
    [
        ({}, 450 + 900),  # 5주 × 90,000원 × (수수료 0.1% + 거래세 0.20%)
        ({"qty": 4, "price_krw": 100_000}, 400 + 800),
        ({"trade_date": date(2025, 6, 2)}, 450 + 675),
        ({"trade_date": date(2022, 6, 2)}, None),  # 거래세율을 모르면 수수료만 넣지 않는다
        ({"fee": 77}, 77),
        ({"fee": None}, None),
    ],
)
async def test_confirm_sell_fills_fee_from_account_rate(account, extra, fee):
    account.trade_fee_pct_domestic = 0.1
    account.trade_fee_pct_overseas = 5
    _, [saved] = await _confirm(account, [], _item(account, "SELL", SELL_DAY, **extra))
    assert saved.fee == fee


async def test_confirm_without_rate_fills_tax_only_and_buy_stays_empty(account):
    account.trade_fee_pct_overseas = 5
    _, [saved] = await _confirm(account, [], _item(account, "SELL", SELL_DAY))
    assert saved.fee == 900
    account.trade_fee_pct_domestic = 0.1
    _, [saved] = await _confirm(account, [], _item(account, "BUY", BUY_DAY))
    assert saved.fee is None


async def test_confirm_keeps_usd_price_only_with_edited_price(account):
    """고친 단가를 보내면 화면의 달러 단가를 남기고, 원화 단가만 보내면 달러 단가를 남기지 않는다(plans/266)."""
    _, [saved] = await _confirm(account, [], _item(account, "BUY", BUY_DAY, price_krw=294_000, price_usd=210))
    assert (saved.price_krw, saved.price_usd) == (294_000, 210)
    _, [saved] = await _confirm(account, [], _item(account, "BUY", BUY_DAY, price_krw=81_000))
    assert saved.price_usd is None
    # 국내 추정은 역산한 달러 단가가 없다
    _, [saved] = await _confirm(account, [], _item(account, "BUY", BUY_DAY))
    assert saved.price_usd is None


async def test_record_usd_price_shows_in_trades(account):
    record = _trade("BUY", 2, 280_000, BUY_DAY, ticker="AAPL", market="NASDAQ", name="Apple", price_usd=200)
    record.account_id = account.id
    out = await get_period_purchases(_db(account, [record]), uuid.uuid4(), START, END, TODAY)
    row = next(t for t in out["trades"] if t["trade_id"] == record.id)
    assert row["price_usd"] == 200


async def test_confirm_overseas_sell_uses_overseas_rate(account):
    """토스·메리츠 해외 보유분의 시장은 "US"다."""
    account.trade_fee_pct_domestic, account.trade_fee_pct_overseas = 5, 0.25
    db = _db(account, [])
    results = list(db.execute.side_effect)
    for p in results[3].scalars.return_value.all.return_value:
        p.market = "US"
    db.execute.side_effect = [_result(), *results]
    item = _item(account, "SELL", SELL_DAY).model_copy(update={"market": "US"})
    assert await confirm_estimates(db, uuid.uuid4(), [item], TODAY) == (1, 0)
    assert db.add.call_args.args[0].fee == 1_125


@pytest.mark.parametrize(("pct", "fee"), [(0.1, 450), (None, None)])
async def test_confirm_etf_sell_has_no_tax(account, pct, fee):
    account.trade_fee_pct_domestic = pct
    db = _db(account, [])
    results = list(db.execute.side_effect)
    for p in results[3].scalars.return_value.all.return_value:
        p.name = "KODEX 200"
    db.execute.side_effect = [_result(), *results]
    assert await confirm_estimates(db, uuid.uuid4(), [_item(account, "SELL", SELL_DAY)], TODAY) == (1, 0)
    assert db.add.call_args.args[0].fee == fee
