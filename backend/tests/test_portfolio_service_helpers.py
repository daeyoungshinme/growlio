"""portfolio_service.py 순수 헬퍼 함수 단위 테스트."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.portfolio.portfolio_service import (
    _build_position_details,
    _build_stock_allocation,
)

# ── _build_position_details ──────────────────────────────────────────────────


def _raw_pos(
    ticker="005930",
    name="삼성전자",
    market="KOSPI",
    qty=10,
    avg=70_000,
    cur=80_000,
    value_krw=None,
    currency="KRW",
    avg_usd=None,
):
    return SimpleNamespace(
        ticker=ticker,
        name=name,
        market=market,
        qty=qty,
        avg_price=avg,
        avg_price_usd=avg_usd,
        current_price=cur,
        value_krw=value_krw,
        currency=currency,
    )


def _stock_acc(asset_type="STOCK_KIS"):
    return SimpleNamespace(
        id=__import__("uuid").uuid4(),
        name="테스트계좌",
        asset_type=asset_type,
    )


class TestBuildPositionDetails:
    def test_non_stock_account_returns_empty(self, override_settings):
        acc = _stock_acc(asset_type="BANK_ACCOUNT")
        result = _build_position_details(acc, [_raw_pos()], None)
        assert result == []

    def test_empty_positions_returns_empty(self, override_settings):
        acc = _stock_acc()
        result = _build_position_details(acc, [], None)
        assert result == []

    def test_returns_correct_fields(self, override_settings):
        acc = _stock_acc()
        pos = _raw_pos(qty=10, avg=70_000, cur=80_000)
        result = _build_position_details(acc, [pos], None)
        assert len(result) == 1
        item = result[0]
        assert item["ticker"] == "005930"
        assert item["qty"] == pytest.approx(10.0)
        assert item["avg_price"] == pytest.approx(70_000.0)
        assert item["current_price"] == pytest.approx(80_000.0)
        assert item["value_krw"] == pytest.approx(800_000.0)
        assert item["invested_krw"] == pytest.approx(700_000.0)

    def test_includes_usd_avg_price_only_when_stored(self, override_settings):
        acc = _stock_acc()
        overseas = _raw_pos(ticker="AAPL", market="NASDAQ", avg=252_280, avg_usd=Decimal("180.2000"))
        result = _build_position_details(acc, [overseas, _raw_pos()], None)
        assert result[0]["avg_price_usd"] == pytest.approx(180.2)
        assert isinstance(result[0]["avg_price_usd"], float)  # 캐시에 JSON으로 저장된다
        assert result[0]["avg_price"] == pytest.approx(252_280.0)
        assert result[1]["avg_price_usd"] is None

    def test_uses_avg_price_when_no_current(self, override_settings):
        acc = _stock_acc()
        pos = _raw_pos(cur=None, avg=50_000, qty=5)
        result = _build_position_details(acc, [pos], None)
        assert result[0]["current_price"] == pytest.approx(50_000.0)

    def test_uses_value_krw_when_provided(self, override_settings):
        acc = _stock_acc()
        pos = _raw_pos(qty=10, avg=70_000, cur=80_000, value_krw=850_000)
        result = _build_position_details(acc, [pos], None)
        assert result[0]["value_krw"] == pytest.approx(850_000.0)

    def test_none_name_becomes_empty_string(self, override_settings):
        acc = _stock_acc()
        pos = _raw_pos(name=None)
        result = _build_position_details(acc, [pos], None)
        assert result[0]["name"] == ""

    def test_stock_other_account_included(self, override_settings):
        acc = _stock_acc(asset_type="STOCK_OTHER")
        pos = _raw_pos()
        result = _build_position_details(acc, [pos], None)
        assert len(result) == 1


# ── _build_stock_allocation ──────────────────────────────────────────────────


class TestBuildStockAllocation:
    def _make_pos(self, ticker, market="KOSPI", value_krw=1_000_000, name=None):
        return {"ticker": ticker, "name": name or ticker, "market": market, "value_krw": value_krw}

    def test_empty_positions_returns_empty(self, override_settings):
        result = _build_stock_allocation([], 0)
        assert result == []

    def test_single_position_returned_correctly(self, override_settings):
        positions = [self._make_pos("005930", value_krw=5_000_000)]
        result = _build_stock_allocation(positions, 5_000_000)
        assert len(result) == 1
        assert result[0]["ticker"] == "005930"
        assert result[0]["pct"] == pytest.approx(100.0)

    def test_merges_same_ticker_across_markets(self, override_settings):
        positions = [
            self._make_pos("AAPL", market="NASDAQ", value_krw=2_000_000),
            self._make_pos("AAPL", market="NASDAQ", value_krw=3_000_000),
        ]
        result = _build_stock_allocation(positions, 5_000_000)
        assert len(result) == 1
        assert result[0]["value_krw"] == pytest.approx(5_000_000)

    def test_more_than_10_generates_etc(self, override_settings):
        positions = [self._make_pos(f"T{i}", value_krw=1_000_000) for i in range(12)]
        total = 12_000_000
        result = _build_stock_allocation(positions, total)
        tickers = [r["ticker"] for r in result]
        assert "ETC" in tickers
        assert len(result) == 11  # top 10 + ETC
        assert result[-1]["market"] is None
        assert result[-1]["etc_count"] == 2

    def test_includes_market_for_listing_badge(self, override_settings):
        result = _build_stock_allocation([self._make_pos("AAPL", market="NASDAQ")], 1_000_000)
        assert result[0]["market"] == "NASDAQ"

    def test_zero_total_gives_zero_pct(self, override_settings):
        positions = [self._make_pos("AAPL", value_krw=1_000_000)]
        result = _build_stock_allocation(positions, 0)
        assert result[0]["pct"] == 0

    def test_sorted_by_value_desc(self, override_settings):
        positions = [
            self._make_pos("A", value_krw=1_000_000),
            self._make_pos("B", value_krw=5_000_000),
            self._make_pos("C", value_krw=3_000_000),
        ]
        result = _build_stock_allocation(positions, 9_000_000)
        assert result[0]["ticker"] == "B"
        assert result[1]["ticker"] == "C"
        assert result[2]["ticker"] == "A"
