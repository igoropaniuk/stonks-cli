"""Tests for stonks_cli.yahoo.TickerData."""

from unittest.mock import MagicMock, PropertyMock, patch

import pandas as pd
import pytest

from stonks_cli import yahoo


def _ticker(currency: str) -> MagicMock:
    t = MagicMock()
    t.info = {"currency": currency, "bid": 450.0, "marketCap": 9e10, "trailingPE": 7.0}
    t.history.return_value = pd.DataFrame(
        {"Open": [440.0], "Close": [450.0], "Volume": [1000.0]}
    )
    t.history_metadata = {"currency": currency}
    t.analyst_price_targets = {"mean": 500.0, "current": 450.0}
    return t


class TestMinorUnits:
    """Regression: the chart and the detail screen showed LSE prices in
    pence while the dashboard showed pounds."""

    def test_pence_prices_come_back_in_pounds(self):
        with patch("stonks_cli.yahoo.yf.Ticker", return_value=_ticker("GBp")):
            data = yahoo.TickerData("BP.L")
            hist = data.history(period="1mo")
            assert hist["Close"].iloc[0] == pytest.approx(4.5)
            assert hist["Open"].iloc[0] == pytest.approx(4.4)
            assert hist["Volume"].iloc[0] == 1000.0  # not a price
            assert data.info["bid"] == pytest.approx(4.5)
            assert data.info["marketCap"] == 9e10  # not per share
            assert data.info["trailingPE"] == 7.0
            assert data.analyst_price_targets["mean"] == pytest.approx(5.0)

    def test_major_unit_untouched(self):
        with patch("stonks_cli.yahoo.yf.Ticker", return_value=_ticker("USD")):
            data = yahoo.TickerData("AAPL")
            assert data.history(period="1mo")["Close"].iloc[0] == 450.0
            assert data.info["bid"] == 450.0

    def test_info_fetched_once(self):
        t = _ticker("GBp")
        with patch("stonks_cli.yahoo.yf.Ticker", return_value=t):
            data = yahoo.TickerData("BP.L")
            assert data.info is data.info


class TestHistoryCurrency:
    """Regression: candles that arrived were lost when the separate
    Ticker.info request, made only to learn the currency, failed."""

    def test_candles_survive_a_failing_info_request(self):
        t = _ticker("GBp")
        info = PropertyMock(side_effect=RuntimeError("Too Many Requests"))
        type(t).info = info
        with patch("stonks_cli.yahoo.yf.Ticker", return_value=t):
            hist = yahoo.TickerData("BP.L").history(period="1mo")
        assert hist["Close"].iloc[0] == pytest.approx(4.5)
        info.assert_not_called()

    def test_no_currency_in_metadata_leaves_prices_as_they_are(self):
        t = _ticker("GBp")
        t.history_metadata = {}
        with patch("stonks_cli.yahoo.yf.Ticker", return_value=t):
            hist = yahoo.TickerData("BP.L").history(period="1mo")
        assert hist["Close"].iloc[0] == 450.0
