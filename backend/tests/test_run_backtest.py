"""backtest_service.run_backtest 통합 테스트."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.schemas.backtest import BacktestRunRequest

_BT = "app.services.backtest.backtest_service"
# 환율을 고정하면 원화 환산 뒤에도 수익률이 달러 기준과 같다
_FX = {"USDKRW=X": [("2024-01-02", 1300.0)]}


def _exec_result(items):
    result = MagicMock()
    result.scalars.return_value.all.return_value = items
    result.all.return_value = [(row,) for row in items] if items else []
    return result


def _make_portfolio(port_id=None, name="포트폴리오", base_type="STOCK_ONLY", items=None):
    if items is None:
        items = [SimpleNamespace(ticker="AAPL", market="NASDAQ", weight=100.0, name="Apple")]
    return SimpleNamespace(id=port_id or uuid.uuid4(), name=name, base_type=base_type, items=items)


class TestRunBacktestEmptyPortfolio:
    @pytest.mark.asyncio
    async def test_empty_portfolios_returns_empty_result(self, mock_db, override_settings):
        """포트폴리오 없으면 빈 BacktestResult."""
        from app.services.backtest.backtest_service import run_backtest

        mock_db.execute = AsyncMock(return_value=_exec_result([]))

        req = BacktestRunRequest(
            portfolio_ids=[uuid.uuid4()],
            start_date=date(2023, 1, 1),
            end_date=date(2023, 12, 31),
            include_spy=False,
            include_real_portfolio=False,
        )

        with patch(f"{_BT}.run_yf_bounded", new=AsyncMock(return_value={})):
            result = await run_backtest(uuid.uuid4(), req, mock_db)

        # Empty portfolios → no series/metrics, but calendar dates still generated
        assert result.series == []
        assert result.metrics == []


class TestRunBacktestWithPortfolio:
    @pytest.mark.asyncio
    async def test_single_portfolio_no_price_data_uses_calendar_dates(self, mock_db, override_settings):
        """가격 데이터 없으면 달력 기반 날짜 사용 (주말 제외)."""
        from app.services.backtest.backtest_service import run_backtest

        port = _make_portfolio()
        exec_res = MagicMock()
        exec_res.scalars.return_value.all.return_value = [port]
        mock_db.execute = AsyncMock(return_value=exec_res)

        req = BacktestRunRequest(
            portfolio_ids=[port.id],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 10),
            include_spy=False,
            include_real_portfolio=False,
        )

        with patch(f"{_BT}.run_yf_bounded", new=AsyncMock(return_value={})):
            result = await run_backtest(uuid.uuid4(), req, mock_db)

        assert len(result.dates) > 0
        assert len(result.series) == 1
        assert result.series[0].name == port.name

    @pytest.mark.asyncio
    async def test_single_portfolio_with_price_data(self, mock_db, override_settings):
        """가격 데이터 있으면 날짜는 해당 가격 기준으로 설정."""
        from app.services.backtest.backtest_service import run_backtest

        port = _make_portfolio()
        exec_res = MagicMock()
        exec_res.scalars.return_value.all.return_value = [port]
        mock_db.execute = AsyncMock(return_value=exec_res)

        price_data = {
            "AAPL": [
                ("2024-01-02", 185.0),
                ("2024-01-03", 190.0),
                ("2024-01-04", 187.0),
            ]
        }

        req = BacktestRunRequest(
            portfolio_ids=[port.id],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 10),
            include_spy=False,
            include_real_portfolio=False,
        )

        with patch(f"{_BT}.run_yf_bounded", new=AsyncMock(return_value={**price_data, **_FX})):
            result = await run_backtest(uuid.uuid4(), req, mock_db)

        assert len(result.dates) == 3
        assert result.series[0].name == port.name

    @pytest.mark.asyncio
    async def test_include_spy_adds_spy_series(self, mock_db, override_settings):
        """include_spy=True이면 SPY 시리즈 포함."""
        from app.services.backtest.backtest_service import run_backtest

        port = _make_portfolio()
        exec_res = MagicMock()
        exec_res.scalars.return_value.all.return_value = [port]
        mock_db.execute = AsyncMock(return_value=exec_res)

        price_data = {
            "AAPL": [("2024-01-02", 185.0), ("2024-01-03", 190.0)],
            "SPY": [("2024-01-02", 475.0), ("2024-01-03", 480.0)],
        }

        req = BacktestRunRequest(
            portfolio_ids=[port.id],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 10),
            include_spy=True,
            include_real_portfolio=False,
        )

        with patch(f"{_BT}.run_yf_bounded", new=AsyncMock(return_value={**price_data, **_FX})):
            result = await run_backtest(uuid.uuid4(), req, mock_db)

        names = [s.name for s in result.series]
        assert "S&P 500" in names

    @pytest.mark.asyncio
    async def test_include_real_portfolio_with_holdings(self, mock_db, override_settings):
        """include_real_portfolio=True + 보유 포지션이 있으면 실제 포트폴리오 시리즈 추가."""
        from app.services.backtest.backtest_service import run_backtest

        port = _make_portfolio()
        portfolio_exec = MagicMock()
        portfolio_exec.scalars.return_value.all.return_value = [port]

        # _get_real_portfolio_holdings: snap_ids 쿼리 → [(snap_id,)]
        snap_id = uuid.uuid4()
        snap_exec = MagicMock()
        snap_exec.all.return_value = [(snap_id,)]

        pos = SimpleNamespace(
            ticker="AAPL",
            market="NASDAQ",
            value_krw=500_000,
            current_price=None,
            qty=5,
        )
        pos_exec = MagicMock()
        pos_exec.scalars.return_value.all.return_value = [pos]

        mock_db.execute = AsyncMock(
            side_effect=[
                portfolio_exec,  # portfolios
                snap_exec,  # snap_ids
                pos_exec,  # positions
            ]
        )

        price_data = {
            "AAPL": [("2024-01-02", 185.0), ("2024-01-03", 190.0)],
        }

        req = BacktestRunRequest(
            portfolio_ids=[port.id],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 10),
            include_spy=False,
            include_real_portfolio=True,
        )

        with patch(f"{_BT}.run_yf_bounded", new=AsyncMock(return_value={**price_data, **_FX})):
            result = await run_backtest(uuid.uuid4(), req, mock_db)

        names = [s.name for s in result.series]
        assert "현재 보유 비중 그대로" in names

    @pytest.mark.asyncio
    async def test_include_real_portfolio_no_holdings(self, mock_db, override_settings):
        """include_real_portfolio=True이지만 보유 포지션 없으면 실제 포트폴리오 없음."""
        from app.services.backtest.backtest_service import run_backtest

        port = _make_portfolio()
        portfolio_exec = MagicMock()
        portfolio_exec.scalars.return_value.all.return_value = [port]

        # No snap_ids
        snap_exec = MagicMock()
        snap_exec.all.return_value = []

        mock_db.execute = AsyncMock(
            side_effect=[
                portfolio_exec,
                snap_exec,  # snap_ids query returns empty
            ]
        )

        price_data = {
            "AAPL": [("2024-01-02", 185.0), ("2024-01-03", 190.0)],
        }

        req = BacktestRunRequest(
            portfolio_ids=[port.id],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 10),
            include_spy=False,
            include_real_portfolio=True,
        )

        with patch(f"{_BT}.run_yf_bounded", new=AsyncMock(return_value={**price_data, **_FX})):
            result = await run_backtest(uuid.uuid4(), req, mock_db)

        names = [s.name for s in result.series]
        assert "현재 보유 비중 그대로" not in names

    @pytest.mark.asyncio
    async def test_cash_ticker_skipped_in_symbols(self, mock_db, override_settings):
        """CASH 티커는 yfinance 조회에서 제외."""
        from app.services.backtest.backtest_service import run_backtest

        port = _make_portfolio(
            items=[
                SimpleNamespace(ticker="CASH", market="KRW", weight=50.0, name="현금"),
                SimpleNamespace(ticker="AAPL", market="NASDAQ", weight=50.0, name="Apple"),
            ]
        )
        exec_res = MagicMock()
        exec_res.scalars.return_value.all.return_value = [port]
        mock_db.execute = AsyncMock(return_value=exec_res)

        req = BacktestRunRequest(
            portfolio_ids=[port.id],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 5),
            include_spy=False,
            include_real_portfolio=False,
        )

        captured_symbols = []

        async def capture(fn, symbols, *args):
            captured_symbols.extend(symbols)
            return {}

        with patch(f"{_BT}.run_yf_bounded", new=capture):
            await run_backtest(uuid.uuid4(), req, mock_db)

        assert captured_symbols == ["AAPL", "USDKRW=X"]


class TestDataQualityNotes:
    """응답의 계산 품질 안내 — 가격 없음·근사·중간 상장(plans/212 C1·C2)."""

    def test_notes_dedupe_by_ticker(self):
        from app.services.backtest.backtest_service import _data_quality_notes

        holdings = [
            {"ticker": "AAPL", "market": "NASDAQ"},
            {"ticker": "AAPL", "market": "NASDAQ"},
            {"ticker": "MSFT", "market": "NASDAQ"},
            {"ticker": "005930", "market": "KOSPI"},
            {"ticker": "NEW", "market": "NASDAQ"},
        ]
        price_data = {
            "AAPL": [("2024-01-02", 1.0), ("2024-06-03", 1.0)],
            "005930.KS": [("2024-01-02", 1.0)],
            "NEW": [("2024-03-04", 1.0)],
        }
        dates = ["2024-01-02", "2024-06-03"]
        with patch(
            "app.services.backtest.backtest_service._to_yf_symbol",
            side_effect=lambda t, m: f"{t}.KS" if m == "KOSPI" else t,
        ):
            notes = _data_quality_notes(holdings, price_data, dates, {"005930.KS"})
        assert notes["missing_symbols"] == ["MSFT"]
        assert notes["approximated_symbols"] == ["005930"]
        assert [(n.symbol, n.first_date) for n in notes["late_listed"]] == [("NEW", "2024-03-04")]

    @pytest.mark.asyncio
    async def test_run_backtest_reports_missing_symbol(self, mock_db, override_settings):
        from app.services.backtest.backtest_service import run_backtest

        port = _make_portfolio(
            items=[
                SimpleNamespace(ticker="AAPL", market="NASDAQ", weight=50.0, name="Apple"),
                SimpleNamespace(ticker="MSFT", market="NASDAQ", weight=50.0, name="Microsoft"),
            ]
        )
        mock_db.execute = AsyncMock(return_value=_exec_result([port]))
        req = BacktestRunRequest(
            portfolio_ids=[port.id],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 10),
            include_spy=False,
            include_real_portfolio=False,
        )
        price_data = {"AAPL": [("2024-01-02", 185.0), ("2024-01-03", 190.0)]}
        with patch(f"{_BT}.run_yf_bounded", new=AsyncMock(return_value={**price_data, **_FX})):
            result = await run_backtest(uuid.uuid4(), req, mock_db)

        assert result.missing_symbols == ["MSFT"]
        assert result.late_listed == []


class TestRealHoldingsIncludeInTotal:
    @pytest.mark.asyncio
    async def test_query_excludes_out_of_total_accounts(self, mock_db):
        """합산 제외 계좌는 '현재 보유 비중 그대로'에서 빠진다(plans/212 C3)."""
        from app.services.backtest.backtest_service import _get_real_portfolio_holdings

        snap_exec = MagicMock()
        snap_exec.all.return_value = []
        mock_db.execute = AsyncMock(return_value=snap_exec)

        assert await _get_real_portfolio_holdings(uuid.uuid4(), mock_db) is None
        stmt = mock_db.execute.await_args.args[0]
        assert "include_in_total" in str(stmt)


def _days(n: int) -> list[str]:
    start = date(2024, 1, 1)
    return [(start + timedelta(days=i)).isoformat() for i in range(n)]


async def _run(mock_db, items, price_data, *, include_spy=False):
    from app.services.backtest.backtest_service import run_backtest

    port = _make_portfolio(items=items)
    mock_db.execute = AsyncMock(return_value=_exec_result([port]))
    req = BacktestRunRequest(
        portfolio_ids=[port.id],
        start_date=date(2024, 1, 1),
        end_date=date(2024, 12, 31),
        include_spy=include_spy,
        include_real_portfolio=False,
    )
    with patch(f"{_BT}.run_yf_bounded", new=AsyncMock(return_value=price_data)):
        return await run_backtest(uuid.uuid4(), req, mock_db)


def _item(ticker, market, weight, name=None):
    return SimpleNamespace(ticker=ticker, market=market, weight=weight, name=name or ticker)


class TestKrwBasisAndCash:
    """plans/215 B1~B3 — 원화 기준, 현금 몫 유지, 날짜 축."""

    @pytest.mark.asyncio
    async def test_cash_target_softens_drawdown(self, mock_db, override_settings):
        d = _days(3)
        prices = {"SPY": [(d[0], 100.0), (d[1], 60.0), (d[2], 80.0)], "USDKRW=X": [(d[0], 1300.0)]}
        stock = await _run(mock_db, [_item("SPY", "NYSE", 100.0)], dict(prices))
        mixed = await _run(mock_db, [_item("SPY", "NYSE", 40.0), _item("CASH", "KRW", 60.0)], dict(prices))
        assert stock.metrics[0].mdd_pct == 40.0
        assert mixed.metrics[0].mdd_pct == 16.0
        assert mixed.series[0].values == [100.0, 84.0, 92.0]

    @pytest.mark.asyncio
    async def test_real_estate_is_excluded_and_reported(self, mock_db, override_settings):
        d = _days(2)
        prices = {"SPY": [(d[0], 100.0), (d[1], 110.0)], "USDKRW=X": [(d[0], 1300.0)]}
        result = await _run(
            mock_db, [_item("SPY", "NYSE", 50.0), _item("REAL_ESTATE", "KR_PROPERTY", 50.0, "부동산")], prices
        )
        assert result.metrics[0].total_return_pct == 10.0
        assert result.excluded_items == ["부동산"]

    @pytest.mark.asyncio
    async def test_fx_move_shows_up_in_usd_holdings_only(self, mock_db, override_settings):
        d = _days(2)
        prices = {
            "SPY": [(d[0], 100.0), (d[1], 100.0)],
            "005930.KS": [(d[0], 70_000.0), (d[1], 70_000.0)],
            "USDKRW=X": [(d[0], 1000.0), (d[1], 1100.0)],
        }
        usd = await _run(mock_db, [_item("SPY", "NYSE", 100.0)], dict(prices), include_spy=True)
        krw = await _run(mock_db, [_item("005930", "KOSPI", 100.0)], dict(prices))
        assert [m.total_return_pct for m in usd.metrics] == [10.0, 10.0]  # 포트폴리오와 S&P 500 비교선
        assert krw.metrics[0].total_return_pct == 0.0

    @pytest.mark.asyncio
    async def test_missing_fx_is_an_error_not_a_mixed_result(self, mock_db, override_settings):
        from app.exceptions import ServiceUnavailableError

        d = _days(2)
        with pytest.raises(ServiceUnavailableError, match="환율"):
            await _run(mock_db, [_item("SPY", "NYSE", 100.0)], {"SPY": [(d[0], 100.0), (d[1], 110.0)]})

    @pytest.mark.asyncio
    async def test_domestic_only_needs_no_fx(self, mock_db, override_settings):
        d = _days(2)
        prices = {"005930.KS": [(d[0], 100.0), (d[1], 110.0)]}
        result = await _run(mock_db, [_item("005930", "KOSPI", 100.0)], prices)
        assert result.metrics[0].total_return_pct == 10.0

    @pytest.mark.asyncio
    async def test_newly_listed_first_holding_keeps_full_period(self, mock_db, override_settings):
        d = _days(100)
        prices = {
            "NEW": [(x, 10.0) for x in d[80:]],
            "OLD": [(x, 10.0) for x in d],
            "USDKRW=X": [(x, 1300.0) for x in d],
        }
        result = await _run(mock_db, [_item("NEW", "NASDAQ", 50.0), _item("OLD", "NASDAQ", 50.0)], prices)
        assert len(result.dates) == 100

    @pytest.mark.asyncio
    async def test_period_before_fx_history_is_clipped_for_all(self, mock_db, override_settings):
        """달러 종목만 자르면 그 종목이 늦게 상장한 것처럼 현금으로 계산된다."""
        d = _days(60)
        prices = {
            "SPY": [(x, 100.0 + i) for i, x in enumerate(d)],
            "005930.KS": [(x, 100.0) for x in d],
            "USDKRW=X": [(x, 1300.0) for x in d[30:]],
        }
        result = await _run(mock_db, [_item("SPY", "NYSE", 50.0), _item("005930", "KOSPI", 50.0)], prices)
        assert result.dates[0] == d[30]
        assert result.fx_start_date == d[30]
        assert result.late_listed == []


class TestRealPortfolioCash:
    """목표에 현금이 있으면 현재 보유에도 예수금을 넣어 같은 기준으로 비교한다(plans/216 D2)."""

    @staticmethod
    def _db(mock_db, total_amount):
        snap_exec = MagicMock()
        snap_exec.all.return_value = [(uuid.uuid4(),)]
        pos = SimpleNamespace(ticker="AAPL", market="NASDAQ", value_krw=600_000, current_price=None, qty=5)
        pos_exec = MagicMock()
        pos_exec.scalars.return_value.all.return_value = [pos]
        mock_db.execute = AsyncMock(side_effect=[snap_exec, pos_exec])
        mock_db.scalar = AsyncMock(return_value=total_amount)
        return mock_db

    @pytest.mark.asyncio
    async def test_cash_is_added_only_when_requested(self, mock_db):
        from app.services.backtest.backtest_service import _get_real_portfolio_holdings

        stock_only = await _get_real_portfolio_holdings(uuid.uuid4(), self._db(mock_db, 1_000_000))
        assert stock_only == [{"ticker": "AAPL", "market": "NASDAQ", "weight": 100.0}]

        with_cash = await _get_real_portfolio_holdings(uuid.uuid4(), self._db(mock_db, 1_000_000), include_cash=True)
        assert with_cash == [
            {"ticker": "AAPL", "market": "NASDAQ", "weight": 60.0},
            {"ticker": "CASH", "market": "KRW", "weight": 40.0},
        ]

    @pytest.mark.asyncio
    async def test_negative_deposit_is_not_added(self, mock_db):
        from app.services.backtest.backtest_service import _get_real_portfolio_holdings

        holdings = await _get_real_portfolio_holdings(uuid.uuid4(), self._db(mock_db, 500_000), include_cash=True)
        assert holdings == [{"ticker": "AAPL", "market": "NASDAQ", "weight": 100.0}]

    def test_cash_row_is_simulated_as_cash_not_a_symbol(self):
        from app.services.backtest.backtest_service import _all_investable_holdings, _simulate

        items = [
            {"ticker": "AAPL", "market": "NASDAQ", "weight": 60.0},
            {"ticker": "CASH", "market": "KRW", "weight": 40.0},
        ]
        series, _ = _simulate("x", items, {"AAPL": [("d1", 100.0), ("d2", 50.0)]}, ["d1", "d2"])
        assert series.values == [100.0, 70.0]
        assert [h["ticker"] for h in _all_investable_holdings([], items)] == ["AAPL"]
