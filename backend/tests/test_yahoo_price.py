"""yahoo_price.py 단위 테스트 (yfinance mocked)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

# ── _to_yahoo_symbol (순수 함수) ──────────────────────────────


class TestToYahooSymbol:
    def test_kospi(self, override_settings):
        from app.services.market_data.yahoo_price import to_yf_symbol as _to_yahoo_symbol

        assert _to_yahoo_symbol("005930", "KOSPI") == "005930.KS"

    def test_krx(self, override_settings):
        from app.services.market_data.yahoo_price import to_yf_symbol as _to_yahoo_symbol

        assert _to_yahoo_symbol("069500", "KRX") == "069500.KS"

    def test_kosdaq(self, override_settings):
        from app.services.market_data.yahoo_price import to_yf_symbol as _to_yahoo_symbol

        assert _to_yahoo_symbol("035720", "KOSDAQ") == "035720.KQ"

    def test_nasdaq_unchanged(self, override_settings):
        from app.services.market_data.yahoo_price import to_yf_symbol as _to_yahoo_symbol

        assert _to_yahoo_symbol("AAPL", "NASDAQ") == "AAPL"

    def test_short_kospi_padded(self, override_settings):
        from app.services.market_data.yahoo_price import to_yf_symbol as _to_yahoo_symbol

        assert _to_yahoo_symbol("5930", "KOSPI") == "005930.KS"

    def test_case_insensitive(self, override_settings):
        from app.services.market_data.yahoo_price import to_yf_symbol as _to_yahoo_symbol

        assert _to_yahoo_symbol("005930", "kospi") == "005930.KS"

    def test_kosdaq_code_labeled_kospi_uses_kq(self, override_settings, monkeypatch):
        """브로커 잔고가 KOSDAQ 종목도 market="KOSPI"로 채우므로 상장 코드 집합으로 .KQ 교정."""
        from app.services.market_data import yahoo_price

        monkeypatch.setattr(yahoo_price, "_kosdaq_tickers", frozenset({"039560"}))
        assert yahoo_price.to_yf_symbol("039560", "KOSPI") == "039560.KQ"
        assert yahoo_price.to_yf_symbol("39560", "KRX") == "039560.KQ"
        assert yahoo_price.to_yf_symbol("005930", "KOSPI") == "005930.KS"


class TestRefreshKosdaqTickers:
    async def test_loads_listing(self, override_settings, monkeypatch):
        from app.services.market_data import yahoo_price

        monkeypatch.setattr(yahoo_price, "_kosdaq_tickers", frozenset())
        with patch.object(yahoo_price, "sync_fdr_kosdaq_tickers", return_value=frozenset({"039560"})):
            await yahoo_price.refresh_kosdaq_tickers()
        assert yahoo_price.to_yf_symbol("039560", "KOSPI") == "039560.KQ"

    async def test_keeps_previous_set_on_failure(self, override_settings, monkeypatch):
        from app.services.market_data import yahoo_price

        monkeypatch.setattr(yahoo_price, "_kosdaq_tickers", frozenset({"039560"}))
        with patch.object(yahoo_price, "sync_fdr_kosdaq_tickers", return_value=None):
            await yahoo_price.refresh_kosdaq_tickers()
        assert yahoo_price._kosdaq_tickers == frozenset({"039560"})

    async def test_retries_once_when_never_loaded(self, override_settings, monkeypatch):
        """기동 직후 첫 로드가 실패해 집합이 비어 있으면 1회 재시도한다."""
        from app.services.market_data import yahoo_price

        monkeypatch.setattr(yahoo_price, "_kosdaq_tickers", frozenset())
        with patch.object(
            yahoo_price, "sync_fdr_kosdaq_tickers", side_effect=[None, frozenset({"039560"})]
        ) as mock_fdr:
            await yahoo_price.refresh_kosdaq_tickers(retry_delay=0)
        assert mock_fdr.call_count == 2
        assert yahoo_price._kosdaq_tickers == frozenset({"039560"})

    async def test_no_retry_when_previous_set_exists(self, override_settings, monkeypatch):
        from app.services.market_data import yahoo_price

        monkeypatch.setattr(yahoo_price, "_kosdaq_tickers", frozenset({"039560"}))
        with patch.object(yahoo_price, "sync_fdr_kosdaq_tickers", return_value=None) as mock_fdr:
            await yahoo_price.refresh_kosdaq_tickers(retry_delay=0)
        assert mock_fdr.call_count == 1


class TestSyncFdrKosdaqTickers:
    def test_returns_zero_padded_codes(self):
        from app.services.market_data.price_sync_sources import sync_fdr_kosdaq_tickers

        fdr = MagicMock()
        fdr.StockListing.return_value = pd.DataFrame({"Code": ["039560", "196170"]})
        with patch.dict("sys.modules", {"FinanceDataReader": fdr}):
            assert sync_fdr_kosdaq_tickers() == frozenset({"039560", "196170"})

    def test_failure_returns_none(self):
        from app.services.market_data.price_sync_sources import sync_fdr_kosdaq_tickers

        fdr = MagicMock()
        fdr.StockListing.side_effect = RuntimeError("blocked")
        with patch.dict("sys.modules", {"FinanceDataReader": fdr}):
            assert sync_fdr_kosdaq_tickers() is None


# ── _sync_usdkrw (yfinance mocked) ───────────────────────────


class TestSyncUsdkrw:
    def test_returns_rate_from_yfinance(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_usdkrw

        hist_df = pd.DataFrame({"Close": [1320.0]})
        mock_ticker = MagicMock()
        mock_ticker.history.return_value = hist_df

        with patch("yfinance.Ticker", return_value=mock_ticker):
            result = _sync_usdkrw()

        assert result == 1320.0

    def test_returns_zero_on_empty_hist(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_usdkrw

        mock_ticker = MagicMock()
        mock_ticker.history.return_value = pd.DataFrame()

        with patch("yfinance.Ticker", return_value=mock_ticker):
            result = _sync_usdkrw()

        assert result == 0.0

    def test_returns_zero_on_exception(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_usdkrw

        mock_ticker = MagicMock()
        mock_ticker.history.side_effect = Exception("network error")

        with patch("yfinance.Ticker", return_value=mock_ticker):
            result = _sync_usdkrw()

        assert result == 0.0


# ── _sync_yahoo_batch (yfinance mocked) ──────────────────────


class TestSyncYahooBatch:
    def test_empty_items_returns_empty(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_yahoo_batch

        result = _sync_yahoo_batch([])
        assert result == {}

    def test_returns_prices_from_download(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_yahoo_batch

        close_df = pd.DataFrame({"AAPL": [180.0, 185.0]})
        download_data = MagicMock()
        download_data.get.return_value = close_df
        download_data.columns = pd.MultiIndex.from_tuples([("Close", "AAPL")])

        with patch("yfinance.download", return_value=download_data):
            result = _sync_yahoo_batch([("AAPL", "NASDAQ")])

        assert "AAPL" in result

    def test_returns_empty_on_exception(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_yahoo_batch

        with (
            patch("yfinance.download", side_effect=Exception("rate limit")),
            patch("time.sleep"),
        ):
            result = _sync_yahoo_batch([("AAPL", "NASDAQ")])

        assert result == {}

    def test_close_none_returns_empty_after_all_retries(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_yahoo_batch

        download_data = MagicMock()
        download_data.get.return_value = None  # close is None → triggers retry path

        with (
            patch("yfinance.download", return_value=download_data),
            patch("time.sleep"),  # suppress actual sleeps
        ):
            result = _sync_yahoo_batch([("AAPL", "NASDAQ")])

        assert result == {}

    def test_key_error_in_price_parse_skipped(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_yahoo_batch

        close_df = MagicMock(spec=pd.DataFrame)
        close_df.empty = False
        close_df.__getitem__ = MagicMock(side_effect=KeyError("AAPL"))

        download_data = MagicMock()
        download_data.get.return_value = close_df

        with patch("yfinance.download", return_value=download_data):
            result = _sync_yahoo_batch([("AAPL", "NASDAQ")])

        assert result == {}


# ── _cagr_from_prices (순수 함수) ─────────────────────────────


class TestCagrFromPrices:
    def test_returns_none_when_start_price_zero(self, override_settings):
        from datetime import date

        from app.services.market_data.yahoo_price import _cagr_from_prices

        result = _cagr_from_prices(0.0, 100.0, date(2015, 1, 1), date(2025, 1, 1))
        assert result is None

    def test_returns_none_when_actual_years_too_short(self, override_settings):
        from datetime import date

        from app.services.market_data.yahoo_price import _cagr_from_prices

        # 1일 차이 → ~1/365 years < 0.1
        result = _cagr_from_prices(100.0, 105.0, date(2025, 1, 1), date(2025, 1, 2))
        assert result is None

    def test_returns_dict_on_valid_range(self, override_settings):
        from datetime import date

        from app.services.market_data.yahoo_price import _cagr_from_prices

        result = _cagr_from_prices(100.0, 200.0, date(2015, 1, 1), date(2025, 1, 1))

        assert result is not None
        assert "cumulative_return_pct" in result
        assert "cagr_pct" in result
        assert "actual_years" in result
        assert result["cumulative_return_pct"] == 100.0

    def test_short_history_is_not_annualized(self, override_settings):
        """석 달 10%를 연 46%로 늘려 쓰지 않는다 — 누적만 준다(plans/218)."""
        from datetime import date

        from app.services.market_data.yahoo_price import _cagr_from_prices

        assert _cagr_from_prices(100.0, 110.0, date(2025, 1, 1), date(2025, 4, 1)) == {
            "cumulative_return_pct": 10.0,
            "cagr_pct": None,
            "actual_years": 0.2,
        }
        one_year = _cagr_from_prices(100.0, 110.0, date(2024, 1, 1), date(2025, 1, 1))
        assert one_year is not None
        assert one_year["cagr_pct"] == 9.98


# ── _pykrx_calc_return (pykrx mocked) ─────────────────────────


class TestPykrxCalcReturn:
    def test_returns_none_for_overseas_market(self, override_settings):
        from datetime import date

        from app.services.market_data.yahoo_price import _pykrx_calc_return

        result = _pykrx_calc_return("AAPL", "NASDAQ", date(2015, 1, 1), date(2025, 1, 1))
        assert result is None

    def test_returns_none_when_series_missing(self, override_settings):
        from datetime import date

        from app.services.market_data.yahoo_price import _pykrx_calc_return

        with patch("app.services.market_data.yahoo_price.sync_pykrx_close_series", return_value=None):
            result = _pykrx_calc_return("005930", "KOSPI", date(2015, 1, 1), date(2025, 1, 1))

        assert result is None

    def test_returns_dict_for_domestic_ticker(self, override_settings):
        from datetime import date

        from app.services.market_data.yahoo_price import _pykrx_calc_return

        dates = pd.date_range("2015-01-01", periods=300, freq="B")
        series = pd.Series([50000.0 + i * 10 for i in range(300)], index=dates)

        with patch("app.services.market_data.yahoo_price.sync_pykrx_close_series", return_value=series):
            result = _pykrx_calc_return("5930", "KOSPI", date(2015, 1, 1), date(2025, 1, 1))

        assert result is not None
        assert "cagr_pct" in result


# ── _sync_calc_returns_batch (yfinance mocked) ────────────────


class TestSyncCalcReturnsBatch:
    def test_empty_items_returns_empty(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_calc_returns_batch

        result = _sync_calc_returns_batch([])
        assert result == {}

    def test_returns_dict_on_valid_download(self, override_settings):
        from datetime import date

        from app.services.market_data.yahoo_price import _sync_calc_returns_batch

        dates = pd.date_range(end=date.today().isoformat(), periods=300, freq="B", tz="UTC")
        close_df = pd.DataFrame({"AAPL": [100.0 + i * 0.05 for i in range(300)], "USDKRW=X": 1300.0}, index=dates)
        download_data = MagicMock()
        download_data.get.return_value = close_df

        with patch("yfinance.download", return_value=download_data):
            result = _sync_calc_returns_batch([("AAPL", "NASDAQ")], years=10)

        assert ("AAPL", "NASDAQ") in result
        assert "cagr_pct" in result[("AAPL", "NASDAQ")]

    @staticmethod
    def _run(close_df, items):
        from app.services.market_data.yahoo_price import _sync_calc_returns_batch

        data = MagicMock()
        data.get.return_value = close_df
        with patch("yfinance.download", return_value=data) as download:
            return _sync_calc_returns_batch(items, years=1), download.call_args.args[0]

    def test_usd_symbol_return_includes_fx_change(self, override_settings):
        """달러로 제자리인 미국 종목은 환율이 10% 오른 만큼 오르고, 국내 종목은 환율과 무관하다(plans/217)."""
        dates = pd.to_datetime(["2025-01-02", "2026-01-02"])
        close = pd.DataFrame(
            {"SPY": [100.0, 100.0], "005930.KS": [50.0, 60.0], "USDKRW=X": [1300.0, 1430.0]}, index=dates
        )
        result, asked = self._run(close, [("SPY", "NYSE"), ("SPY", "US"), ("005930", "KOSPI")])
        assert asked == ["SPY", "005930.KS", "USDKRW=X"]
        assert result[("SPY", "NYSE")]["cumulative_return_pct"] == 10.0
        assert result[("SPY", "US")] == result[("SPY", "NYSE")]
        assert result[("005930", "KOSPI")]["cumulative_return_pct"] == 20.0

    def test_missing_fx_drops_usd_symbols_only(self, override_settings):
        dates = pd.to_datetime(["2025-01-02", "2026-01-02"])
        close = pd.DataFrame({"SPY": [100.0, 110.0], "005930.KS": [50.0, 60.0]}, index=dates)
        result, _ = self._run(close, [("SPY", "NYSE"), ("005930", "KOSPI")])
        assert set(result) == {("005930", "KOSPI")}

    def test_domestic_only_does_not_request_fx(self, override_settings):
        close = pd.DataFrame({"005930.KS": [50.0, 60.0]}, index=pd.to_datetime(["2025-01-02", "2026-01-02"]))
        _, asked = self._run(close, [("005930", "KOSPI")])
        assert asked == ["005930.KS"]

    def test_returns_empty_on_exception(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_calc_returns_batch

        with (
            patch("yfinance.download", side_effect=Exception("rate limit")),
            patch("time.sleep"),
        ):
            result = _sync_calc_returns_batch([("AAPL", "NASDAQ")])

        assert result == {}

    def test_close_none_returns_empty_after_all_retries(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_calc_returns_batch

        download_data = MagicMock()
        download_data.get.return_value = None

        with (
            patch("yfinance.download", return_value=download_data),
            patch("time.sleep"),
        ):
            result = _sync_calc_returns_batch([("AAPL", "NASDAQ")])

        assert result == {}

    def test_key_error_in_parse_skipped(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_calc_returns_batch

        close_df = MagicMock(spec=pd.DataFrame)
        close_df.empty = False
        close_df.__getitem__ = MagicMock(side_effect=KeyError("AAPL"))

        download_data = MagicMock()
        download_data.get.return_value = close_df

        with patch("yfinance.download", return_value=download_data):
            result = _sync_calc_returns_batch([("AAPL", "NASDAQ")])

        assert result == {}


# ── _sync_pykrx_returns_batch (pykrx mocked) ──────────────────


class TestSyncPykrxReturnsBatch:
    def test_empty_items_returns_empty(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_pykrx_returns_batch

        result = _sync_pykrx_returns_batch([])
        assert result == {}

    def test_skips_overseas_and_fills_domestic(self, override_settings):
        from app.services.market_data.yahoo_price import _sync_pykrx_returns_batch

        dates = pd.date_range("2015-01-01", periods=300, freq="B")
        series = pd.Series([50000.0 + i * 10 for i in range(300)], index=dates)

        with patch("app.services.market_data.yahoo_price.sync_pykrx_close_series", return_value=series):
            result = _sync_pykrx_returns_batch([("005930", "KOSPI"), ("AAPL", "NASDAQ")], years=10)

        assert ("005930", "KOSPI") in result
        assert ("AAPL", "NASDAQ") not in result


# ── 비동기 진입점: 서킷·세마포어 경유 (docs/plans/39 #7) ─────────────────────


class TestGuardedEntrypoints:
    @pytest.mark.asyncio
    async def test_circuit_open_skips_yahoo_and_returns_fallback(self):
        from app.services.market_data import yahoo_price

        with (
            patch.object(yahoo_price.yahoo_circuit, "is_available", return_value=False),
            patch.object(yahoo_price, "_sync_yahoo_batch") as sync_batch,
            patch.object(yahoo_price, "_sync_usdkrw") as sync_fx,
        ):
            assert await yahoo_price.fetch_usdkrw() == 0.0
            assert await yahoo_price.fetch_yahoo_batch([("AAPL", "NASDAQ")]) == {}
        sync_batch.assert_not_called()
        sync_fx.assert_not_called()

    @pytest.mark.asyncio
    async def test_records_success_and_failure(self):
        from app.services.market_data import yahoo_price

        with (
            patch.object(yahoo_price.yahoo_circuit, "record_success") as ok,
            patch.object(yahoo_price.yahoo_circuit, "record_failure") as fail,
            patch.object(yahoo_price, "_sync_yahoo_batch", side_effect=[{"AAPL": 180.0}, {}]),
        ):
            assert await yahoo_price.fetch_yahoo_batch([("AAPL", "NASDAQ")]) == {"AAPL": 180.0}
            assert await yahoo_price.fetch_yahoo_batch([("AAPL", "NASDAQ")]) == {}
        ok.assert_called_once()
        fail.assert_called_once()

    @pytest.mark.asyncio
    async def test_empty_batch_does_not_touch_circuit(self):
        from app.services.market_data import yahoo_price

        with patch.object(yahoo_price.yahoo_circuit, "record_failure") as fail:
            assert await yahoo_price.fetch_yahoo_batch([]) == {}
        fail.assert_not_called()
