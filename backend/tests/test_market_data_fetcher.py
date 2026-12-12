"""market_data_fetcher 단위 테스트."""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch


class TestFetchYfCloseSeries:
    def test_returns_series_for_symbols(self):
        """정상 다운로드 시 종목별 종가 Series를 반환한다."""
        import pandas as pd

        mock_df = pd.DataFrame({"AAPL": [100.0, 102.0, 104.0]})

        with patch("yfinance.download", return_value=mock_df):
            from app.services.market_data.market_data_fetcher import fetch_yf_close_series

            result = fetch_yf_close_series(["AAPL"], date(2024, 1, 1), date(2024, 1, 31))

        assert "AAPL" in result
        assert len(result["AAPL"]) == 3

    def test_empty_symbols_returns_empty(self):
        from app.services.market_data.market_data_fetcher import fetch_yf_close_series

        result = fetch_yf_close_series([], date(2024, 1, 1), date(2024, 1, 31))
        assert result == {}

    def test_download_exception_returns_empty(self):
        with patch("yfinance.download", side_effect=RuntimeError("timeout")):
            from app.services.market_data.market_data_fetcher import fetch_yf_close_series

            result = fetch_yf_close_series(["AAPL"], date(2024, 1, 1), date(2024, 1, 31))

        assert result == {}

    def test_domestic_symbol_falls_back_to_pykrx_when_yahoo_fails(self):
        """Yahoo가 실패해도 국내(.KS) 심볼은 pykrx 종가 Series로 보완된다."""
        import pandas as pd

        pykrx_df = pd.DataFrame({"종가": [70000.0, 71000.0, 69000.0]})

        with (
            patch("yfinance.download", side_effect=Exception("401 Unauthorized")),
            patch("pykrx.stock.get_market_ohlcv_by_date", return_value=pykrx_df),
        ):
            from app.services.market_data.market_data_fetcher import fetch_yf_close_series

            result = fetch_yf_close_series(["005930.KS"], date(2024, 1, 1), date(2024, 1, 31))

        assert "005930.KS" in result
        assert len(result["005930.KS"]) == 3

    def test_yf_download_called_with_threads_false(self):
        """`fetch_yf_daily_returns`와 동일한 이유로 threads=False가 유지돼야 한다."""
        import pandas as pd

        mock_df = pd.DataFrame({"AAPL": [100.0, 102.0, 104.0]})

        with patch("yfinance.download", return_value=mock_df) as mock_download:
            from app.services.market_data.market_data_fetcher import fetch_yf_close_series

            fetch_yf_close_series(["AAPL"], date(2024, 1, 1), date(2024, 1, 31))

        assert mock_download.call_args.kwargs["threads"] is False

    def test_circuit_open_still_tries_pykrx_for_domestic(self):
        """yahoo_circuit이 OPEN이어도 국내 심볼은 pykrx 경로로 조회된다."""
        import pandas as pd

        from app.services.market_data.market_data_fetcher import fetch_yf_close_series

        pykrx_df = pd.DataFrame({"종가": [70000.0, 71000.0, 69000.0]})
        with (
            patch("app.services.market_data.market_data_fetcher.yahoo_circuit") as mock_circuit,
            patch("pykrx.stock.get_market_ohlcv_by_date", return_value=pykrx_df),
        ):
            mock_circuit.is_available.return_value = False
            result = fetch_yf_close_series(["005930.KS"], date(2026, 1, 1), date(2026, 1, 31))

        assert "005930.KS" in result


class TestFetchYfInfo:
    def test_returns_info_for_symbols(self):
        """정상 조회 시 종목별 info dict를 반환한다."""
        mock_ticker = MagicMock()
        mock_ticker.info = {"trailingPE": 28.5, "marketCap": 3_000_000_000_000}

        with patch("yfinance.Ticker", return_value=mock_ticker):
            from app.services.market_data.market_data_fetcher import fetch_yf_info

            result = fetch_yf_info(["AAPL"])

        assert "AAPL" in result
        assert result["AAPL"].get("trailingPE") == 28.5

    def test_exception_per_ticker_returns_empty_dict(self):
        """개별 종목 조회 실패 시 빈 dict로 폴백한다."""
        mock_ticker = MagicMock()
        mock_ticker.info = None
        type(mock_ticker).info = property(lambda self: (_ for _ in ()).throw(Exception("fail")))

        with patch("yfinance.Ticker", return_value=mock_ticker):
            from app.services.market_data.market_data_fetcher import fetch_yf_info

            result = fetch_yf_info(["AAPL"])

        assert result.get("AAPL") == {}
