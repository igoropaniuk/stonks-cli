"""Tests for stonks_cli.quote_sources."""

import logging
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from stonks_cli.bond_fetcher import BondQuote, BondSource
from stonks_cli.bonds import BondInfo
from stonks_cli.fetcher import QuoteInfo
from stonks_cli.market import build_market_snapshot
from stonks_cli.models import Portfolio, Position
from stonks_cli.quote import Quote
from stonks_cli.quote_sources import (
    BondQuotes,
    CoinGeckoQuotes,
    YahooQuotes,
    fetch_quotes,
)


class _Source:
    def __init__(self, name: str, quotes: dict[str, Quote]) -> None:
        self.name = name
        self.quotes = quotes
        self.asked: list[list[str]] = []

    def fetch_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        self.asked.append(list(symbols))
        return {s: q for s, q in self.quotes.items() if s in symbols}


class TestFetchQuotes:
    def test_later_sources_get_only_the_missing_symbols(self):
        first = _Source("first", {"A": Quote(price=1.0)})
        second = _Source("second", {"A": Quote(price=9.0), "B": Quote(price=2.0)})
        quotes = fetch_quotes(["A", "B"], [first, second])
        assert {s: q.price for s, q in quotes.items()} == {"A": 1.0, "B": 2.0}
        assert second.asked == [["B"]]

    def test_no_further_source_once_everything_is_priced(self):
        second = _Source("second", {})
        fetch_quotes(["A"], [_Source("first", {"A": Quote(price=1.0)}), second])
        assert second.asked == []

    @pytest.mark.parametrize("bad", [0.0, -3.0, float("nan"), float("inf")])
    def test_unusable_price_falls_through(self, bad):
        first = _Source("first", {"A": Quote(price=bad)})
        second = _Source("second", {"A": Quote(price=5.0)})
        assert fetch_quotes(["A"], [first, second])["A"].price == 5.0

    def test_unusable_previous_close_is_cleared(self):
        quotes = fetch_quotes(
            ["A"], [_Source("s", {"A": Quote(price=5.0, prev_close=0.0)})]
        )
        assert quotes["A"].prev_close is None

    def test_partial_quote_kept_when_no_source_prices_it(self):
        first = _Source("first", {"A": Quote(exchange="NMS")})
        quotes = fetch_quotes(["A"], [first, _Source("second", {})])
        assert quotes["A"] == Quote(exchange="NMS")

    def test_unrequested_symbols_are_dropped(self):
        source = MagicMock()
        source.fetch_quotes.return_value = {
            "A": Quote(price=1.0),
            "Z": Quote(price=2.0),
        }
        assert list(fetch_quotes(["A"], [source])) == ["A"]

    def test_fallback_is_logged(self, caplog):
        with caplog.at_level(logging.INFO, logger="stonks_cli.quote_sources"):
            fetch_quotes(["A"], [_Source("CoinGecko", {}), _Source("yfinance", {})])
        assert "No CoinGecko price for A; trying yfinance." in caplog.text


class TestYahooQuotes:
    def test_crypto_mode_uses_daily_prices_and_regular_session(self):
        fetcher = MagicMock()
        fetcher.fetch_prices.return_value = {"BTC-USD": 50000.0}
        fetcher.fetch_previous_closes.return_value = {"BTC-USD": 49000.0}
        fetcher.fetch_quote_info.return_value = {}
        quotes = YahooQuotes(fetcher, extended_hours=False).fetch_quotes(
            ["BTC-USD", "NOPE-USD"]
        )
        assert quotes == {"BTC-USD": Quote(price=50000.0, prev_close=49000.0)}
        fetcher.fetch_best_equity_prices.assert_not_called()
        fetcher.fetch_previous_closes.assert_called_once_with(["BTC-USD"])

    def test_pence_scaled_to_pounds(self):
        fetcher = MagicMock()
        fetcher.fetch_best_equity_prices.return_value = {"BP.L": (450.0, "regular")}
        fetcher.fetch_previous_closes.return_value = {"BP.L": 440.0}
        fetcher.fetch_quote_info.return_value = {"BP.L": QuoteInfo("LSE", "GBp")}
        quote = YahooQuotes(fetcher).fetch_quotes(["BP.L"])["BP.L"]
        assert (quote.price, quote.prev_close, quote.exchange) == (4.5, 4.4, "LSE")

    def test_nothing_requested_makes_no_calls(self):
        fetcher = MagicMock()
        assert YahooQuotes(fetcher).fetch_quotes([]) == {}
        assert fetcher.method_calls == []


class TestCoinGeckoQuotes:
    def test_passes_external_ids(self):
        fetcher = MagicMock()
        fetcher.fetch_prices_and_changes.return_value = ({"X-USD": 2.0}, {})
        quotes = CoinGeckoQuotes(fetcher, {"X-USD": "x-coin"}).fetch_quotes(["X-USD"])
        assert quotes == {"X-USD": Quote(price=2.0)}
        fetcher.fetch_prices_and_changes.assert_called_once_with(
            ["X-USD"], external_ids={"X-USD": "x-coin"}
        )


class TestBondQuotes:
    def test_keeps_the_bond_quote_type(self):
        bond = BondInfo(maturity=date(2031, 9, 30), coupon=5.0, price=99.5)
        quote = BondQuote(price=99.5, source=BondSource.MANUAL)
        fetcher = MagicMock()
        fetcher.fetch_quotes.return_value = {"UST": quote}
        quotes = fetch_quotes(["UST"], [BondQuotes(fetcher, {"UST": bond})])
        assert quotes["UST"] is quote

    @pytest.mark.parametrize("bad", [0.0, float("inf"), float("nan")])
    def test_unusable_price_drops_the_quote(self, bad):
        """Regression: a manual price of .inf left a BondQuote without a
        price, which the bond detail screen could not format."""
        bond = BondInfo(maturity=date(2031, 9, 30), coupon=5.0)
        fetcher = MagicMock()
        fetcher.fetch_quotes.return_value = {
            "UST": BondQuote(price=bad, source=BondSource.MANUAL)
        }
        quotes = fetch_quotes(["UST"], [BondQuotes(fetcher, {"UST": bond})])
        assert "UST" not in quotes


class TestZeroPricesInSnapshot:
    """Regression: a 0 price from CoinGecko or Yahoo was shown as the price,
    a 100% loss, instead of being treated as missing."""

    def _portfolio(self, *positions: Position) -> Portfolio:
        return Portfolio(positions=list(positions), name="t", base_currency="USD")

    def test_zero_coingecko_price_falls_back_to_yahoo(self):
        btc = Position(symbol="BTC-USD", quantity=1, avg_cost=1.0, asset_type="crypto")
        fetcher = MagicMock()
        fetcher.fetch_best_equity_prices.return_value = {}
        fetcher.fetch_prices.return_value = {"BTC-USD": 51000.0}
        fetcher.fetch_previous_closes.return_value = {}
        fetcher.fetch_quote_info.return_value = {}
        fetcher.fetch_forex_rates.return_value = {}
        crypto = MagicMock()
        crypto.fetch_prices_and_changes.return_value = ({"BTC-USD": 0.0}, {})
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        ):
            snap = build_market_snapshot([self._portfolio(btc)])
        assert snap.quote("BTC-USD").price == 51000.0

    def test_zero_yahoo_price_reads_as_missing(self):
        pos = Position(symbol="DEAD", quantity=1, avg_cost=1.0)
        fetcher = MagicMock()
        fetcher.fetch_best_equity_prices.return_value = {"DEAD": (0.0, "regular")}
        fetcher.fetch_previous_closes.return_value = {"DEAD": 4.0}
        fetcher.fetch_quote_info.return_value = {}
        fetcher.fetch_forex_rates.return_value = {}
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([self._portfolio(pos)])
        assert snap.quote("DEAD").price is None
        assert snap.quote("DEAD").change_pct() is None
