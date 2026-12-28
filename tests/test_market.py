"""Tests for stonks_cli.market.build_market_snapshot."""

from datetime import date
from unittest.mock import MagicMock, patch

import httpx
import pytest

from stonks_cli.bond_fetcher import BondQuote, BondSource
from stonks_cli.bonds import BondInfo
from stonks_cli.fetcher import QuoteInfo
from stonks_cli.market import MarketSnapshot, build_market_snapshot
from stonks_cli.models import CashPosition, Portfolio, Position, WatchlistItem
from stonks_cli.quote import NO_QUOTE, Quote
from tests.helpers import snapshot_from_maps

# ---------------------------------------------------------------------------
# Quote and MarketSnapshot
# ---------------------------------------------------------------------------


class TestQuote:
    def test_daily_change(self):
        q = Quote(price=110.0, prev_close=100.0)
        assert q.change_abs() == pytest.approx(10.0)
        assert q.change_pct() == pytest.approx(10.0)

    def test_no_change_without_price_or_previous_close(self):
        assert Quote(prev_close=100.0).change_pct() is None
        assert Quote(prev_close=100.0).change_abs() is None
        assert Quote(price=110.0).change_abs() is None

    @pytest.mark.parametrize("session", ["closed", "stale"])
    def test_no_change_when_market_closed_or_stale(self, session):
        q = Quote(price=110.0, prev_close=100.0, session=session)
        assert q.change_abs() is None
        assert q.change_pct() is None


class TestMarketSnapshot:
    def test_from_maps_merges_fields_per_symbol(self):
        snap = snapshot_from_maps(
            prices={"AAPL": 175.0},
            sessions={"AAPL": "post"},
            prev_closes={"AAPL": 172.0, "MSFT": 300.0},
            exchange_codes={"MSFT": "NMS"},
        )
        assert snap.quote("AAPL") == Quote(
            price=175.0, prev_close=172.0, session="post"
        )
        assert snap.quote("MSFT") == Quote(prev_close=300.0, exchange="NMS")

    def test_unknown_symbol_gets_empty_quote(self):
        assert MarketSnapshot().quote("NOPE") is NO_QUOTE

    def test_rates_for_missing_base_are_empty(self):
        snap = MarketSnapshot(forex_rates={"USD": {"EUR": 1.1}})
        assert snap.rates("USD") == {"EUR": 1.1}
        assert snap.rates("GBP") == {}

    def test_has_prices_ignores_quotes_without_a_price(self):
        assert not snapshot_from_maps(exchange_codes={"X": "NMS"}).has_prices
        assert snapshot_from_maps(prices={"X": 1.0}).has_prices


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_portfolio(
    positions: list[Position] | None = None,
    watchlist: list[WatchlistItem] | None = None,
    cash: list[CashPosition] | None = None,
    base_currency: str = "USD",
) -> Portfolio:
    return Portfolio(
        positions=positions or [],
        watchlist=watchlist or [],
        cash=cash or [],
        base_currency=base_currency,
        name="test",
    )


def _make_fetcher_mock(
    best_equity_prices: dict | None = None,
    prices: dict | None = None,
    exchange_names: dict | None = None,
    prev_closes: dict | None = None,
    forex_rates: dict | None = None,
    quote_currencies: dict | None = None,
) -> MagicMock:
    m = MagicMock()
    m.fetch_best_equity_prices.return_value = best_equity_prices or {}
    m.fetch_prices.return_value = prices or {}
    m.fetch_exchange_names.return_value = exchange_names or {}
    codes = exchange_names or {}
    currencies = quote_currencies or {}
    m.fetch_quote_info.return_value = {
        sym: QuoteInfo(codes.get(sym), currencies.get(sym, "USD"))
        for sym in set(codes) | set(currencies)
    }
    m.fetch_previous_closes.return_value = prev_closes or {}
    m.fetch_forex_rates.return_value = forex_rates or {}
    return m


def _make_crypto_mock(
    prices: dict | None = None,
    prev_closes: dict | None = None,
) -> MagicMock:
    m = MagicMock()
    m.fetch_prices_and_changes.return_value = (prices or {}, prev_closes or {})
    return m


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestBuildMarketSnapshot:
    def test_equity_all_found_in_extended(self) -> None:
        pos = Position(symbol="AAPL", quantity=10, avg_cost=150.0)
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock(
            best_equity_prices={"AAPL": (175.0, "regular")},
            exchange_names={"AAPL": "NMS"},
            prev_closes={"AAPL": 172.0},
        )
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("AAPL").price == 175.0
        assert snap.quote("AAPL").session == "regular"
        assert snap.quote("AAPL").exchange == "NMS"
        assert snap.quote("AAPL").prev_close == 172.0
        fetcher.fetch_best_equity_prices.assert_called_once_with(["AAPL"])

    def test_equity_batch_fallback(self) -> None:
        pos = Position(symbol="MSFT", quantity=5, avg_cost=300.0)
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock(
            best_equity_prices={"MSFT": (310.0, "regular")},
            exchange_names={"MSFT": "NMS"},
        )
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("MSFT").price == 310.0
        assert snap.quote("MSFT").session == "regular"

    def test_equity_single_fallback(self) -> None:
        pos = Position(symbol="TSLA", quantity=2, avg_cost=200.0)
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock(
            best_equity_prices={"TSLA": (250.0, "post")},
        )
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("TSLA").price == 250.0
        assert snap.quote("TSLA").session == "post"

    def test_equity_single_fallback_none(self) -> None:
        pos = Position(symbol="DEAD", quantity=1, avg_cost=1.0)
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock(best_equity_prices={})
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("DEAD").price is None

    def test_crypto_coingecko_success(self) -> None:
        pos = Position(
            symbol="BTC-USD", quantity=0.5, avg_cost=30000.0, asset_type="crypto"
        )
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock()
        crypto = _make_crypto_mock(
            prices={"BTC-USD": 50000.0}, prev_closes={"BTC-USD": 48000.0}
        )
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        ):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("BTC-USD").price == 50000.0
        assert snap.quote("BTC-USD").prev_close == 48000.0
        assert snap.quote("BTC-USD").session == "regular"

    def test_crypto_http_status_error_fallback(self) -> None:
        pos = Position(
            symbol="ETH-USD", quantity=1.0, avg_cost=2000.0, asset_type="crypto"
        )
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock(
            prices={"ETH-USD": 2100.0},
            prev_closes={"ETH-USD": 2050.0},
        )
        crypto = MagicMock()
        crypto.fetch_prices_and_changes.side_effect = httpx.HTTPStatusError(
            "429", request=MagicMock(), response=MagicMock()
        )
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        ):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("ETH-USD").price == 2100.0
        fetcher.fetch_prices.assert_called_with(["ETH-USD"])

    def test_crypto_request_error_fallback(self) -> None:
        pos = Position(
            symbol="SOL-USD", quantity=10.0, avg_cost=100.0, asset_type="crypto"
        )
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock(prices={"SOL-USD": 120.0})
        crypto = MagicMock()
        crypto.fetch_prices_and_changes.side_effect = httpx.RequestError("timeout")
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        ):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("SOL-USD").price == 120.0

    def test_crypto_unexpected_exception_logged(self) -> None:
        pos = Position(
            symbol="XRP-USD", quantity=100.0, avg_cost=0.5, asset_type="crypto"
        )
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock()
        crypto = MagicMock()
        crypto.fetch_prices_and_changes.side_effect = RuntimeError("boom")
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        ):
            snap = build_market_snapshot([portfolio])

        # The error is logged and yfinance is still tried for the symbol.
        fetcher.fetch_prices.assert_called_with(["XRP-USD"])
        assert snap.quote("XRP-USD").price is None  # yfinance mock had nothing either

    def test_external_ids_passed_to_crypto_fetcher(self) -> None:
        pos = Position(
            symbol="BTC-USD",
            quantity=1.0,
            avg_cost=30000.0,
            asset_type="crypto",
            external_id="bitcoin",
        )
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock()
        crypto = _make_crypto_mock(prices={"BTC-USD": 50000.0})
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        ):
            build_market_snapshot([portfolio])

        crypto.fetch_prices_and_changes.assert_called_once_with(
            ["BTC-USD"], external_ids={"BTC-USD": "bitcoin"}
        )

    def test_forex_rates_collected(self) -> None:
        pos = Position(symbol="LVMH.PA", quantity=2, avg_cost=700.0, currency="EUR")
        cash = CashPosition(currency="EUR", amount=1000.0)
        portfolio = _make_portfolio(positions=[pos], cash=[cash], base_currency="USD")
        fetcher = _make_fetcher_mock(
            best_equity_prices={"LVMH.PA": (750.0, "regular")},
            forex_rates={"EUR": 1.08},
        )
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([portfolio])

        fetcher.fetch_forex_rates.assert_called_once()
        assert "USD" in snap.forex_rates

    def test_watchlist_symbols_included(self) -> None:
        item = WatchlistItem(symbol="NVDA")
        portfolio = _make_portfolio(watchlist=[item])
        fetcher = _make_fetcher_mock(best_equity_prices={"NVDA": (900.0, "regular")})
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("NVDA").price == 900.0

    def test_empty_portfolio(self) -> None:
        portfolio = _make_portfolio()
        fetcher = _make_fetcher_mock()
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([portfolio])

        assert snap.quotes == {}


# ---------------------------------------------------------------------------
# Bonds
# ---------------------------------------------------------------------------


class TestBondsInSnapshot:
    def _bond_position(self):
        return Position(
            symbol="UST5.0SEP31",
            quantity=15,
            avg_cost=100.47,
            bond=BondInfo(maturity=date(2031, 9, 30), coupon=5.0, cusip="91282CRN3"),
        )

    def test_bonds_bypass_yfinance(self):
        bond = self._bond_position()
        stock = Position(symbol="AAPL", quantity=1, avg_cost=100.0)
        portfolio = _make_portfolio(positions=[bond, stock])
        fetcher = _make_fetcher_mock(best_equity_prices={"AAPL": (175.0, "regular")})
        bond_fetcher = MagicMock()
        quote = BondQuote(
            price=99.75,
            prev_close=100.0,
            source=BondSource.FEDINVEST,
            as_of=date(2026, 10, 14),
        )
        bond_fetcher.fetch_quotes.return_value = {"UST5.0SEP31": quote}
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.BondPriceFetcher", return_value=bond_fetcher),
        ):
            snap = build_market_snapshot([portfolio])

        fetcher.fetch_best_equity_prices.assert_called_once_with(["AAPL"])
        fetcher.fetch_quote_info.assert_called_once_with(["AAPL"])
        bond_fetcher.fetch_quotes.assert_called_once_with({"UST5.0SEP31": bond.bond})
        # Stored as fetched: the price lives in one place.
        assert snap.quote("UST5.0SEP31") is quote
        assert quote.session == "regular"

    def test_watched_symbol_in_an_earlier_portfolio_stays_a_bond(self):
        bond = self._bond_position()
        watcher = _make_portfolio(watchlist=[WatchlistItem("UST5.0SEP31")])
        holder = _make_portfolio(positions=[bond])
        fetcher = _make_fetcher_mock(
            best_equity_prices={"UST5.0SEP31": (25.0, "regular")}
        )
        bond_fetcher = MagicMock()
        quote = BondQuote(price=99.5, prev_close=None, source=BondSource.MANUAL)
        bond_fetcher.fetch_quotes.return_value = {"UST5.0SEP31": quote}
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.BondPriceFetcher", return_value=bond_fetcher),
        ):
            snap = build_market_snapshot([watcher, holder])
        fetcher.fetch_best_equity_prices.assert_not_called()
        assert snap.quote("UST5.0SEP31") is quote

    def test_unpriced_bond_has_no_quote(self):
        portfolio = _make_portfolio(positions=[self._bond_position()])
        bond_fetcher = MagicMock()
        bond_fetcher.fetch_quotes.return_value = {}
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=_make_fetcher_mock()),
            patch("stonks_cli.market.BondPriceFetcher", return_value=bond_fetcher),
        ):
            snap = build_market_snapshot([portfolio])
        assert snap.quote("UST5.0SEP31") is NO_QUOTE

    def test_no_bonds_skips_bond_fetcher(self):
        portfolio = _make_portfolio(
            positions=[
                Position(symbol="TLT", quantity=1, avg_cost=90.0, asset_type="bond")
            ]
        )
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=_make_fetcher_mock()),
            patch("stonks_cli.market.BondPriceFetcher") as bond_cls,
        ):
            build_market_snapshot([portfolio])
        bond_cls.assert_not_called()


class TestMinorUnitQuotes:
    def test_pence_quotes_are_converted_to_pounds(self) -> None:
        bp = Position(symbol="BP.L", quantity=100, avg_cost=5.0, currency="GBP")
        aapl = Position(symbol="AAPL", quantity=1, avg_cost=100.0)
        portfolio = _make_portfolio(positions=[bp, aapl], base_currency="GBP")
        fetcher = _make_fetcher_mock(
            best_equity_prices={"BP.L": (625.7, "regular"), "AAPL": (200.0, "regular")},
            prev_closes={"BP.L": 620.0, "AAPL": 198.0},
            exchange_names={"BP.L": "LSE", "AAPL": "NMS"},
            quote_currencies={"BP.L": "GBp", "AAPL": "USD"},
            forex_rates={"GBP": 1.0, "USD": 0.8},
        )
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("BP.L").price == pytest.approx(6.257)
        assert snap.quote("BP.L").prev_close == pytest.approx(6.20)
        assert snap.quote("BP.L").exchange == "LSE"
        # Other quotes untouched.
        assert snap.quote("AAPL").price == 200.0
        assert snap.quote("AAPL").prev_close == 198.0
        # 100 shares x 6.257 GBP, not x 625.7.
        assert bp.market_value(snap.quote("BP.L").price) == pytest.approx(625.7)

    @pytest.mark.parametrize("currency", ["GBX", "ZAc", "ILA"])
    def test_other_minor_units(self, currency: str) -> None:
        pos = Position(symbol="X.Y", quantity=1, avg_cost=1.0)
        fetcher = _make_fetcher_mock(
            best_equity_prices={"X.Y": (1000.0, "regular")},
            quote_currencies={"X.Y": currency},
        )
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([_make_portfolio(positions=[pos])])
        assert snap.quote("X.Y").price == pytest.approx(10.0)

    def test_real_pound_quote_is_not_scaled(self) -> None:
        pos = Position(symbol="X.L", quantity=1, avg_cost=1.0, currency="GBP")
        fetcher = _make_fetcher_mock(
            best_equity_prices={"X.L": (12.5, "regular")},
            quote_currencies={"X.L": "GBP"},
        )
        with patch("stonks_cli.market.PriceFetcher", return_value=fetcher):
            snap = build_market_snapshot([_make_portfolio(positions=[pos])])
        assert snap.quote("X.L").price == 12.5


class TestCryptoPerSymbolFallback:
    """CryptoFetcher swallows most errors and returns an empty or partial
    result, so the fallback must key off missing symbols, not exceptions."""

    def test_empty_coingecko_result_falls_back_to_yfinance(self) -> None:
        pos = Position(
            symbol="BTC-USD", quantity=1.0, avg_cost=30000.0, asset_type="crypto"
        )
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock(
            prices={"BTC-USD": 51000.0}, prev_closes={"BTC-USD": 50000.0}
        )
        crypto = _make_crypto_mock(prices={}, prev_closes={})  # rate-limited
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        ):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("BTC-USD").price == 51000.0
        assert snap.quote("BTC-USD").prev_close == 50000.0
        assert snap.quote("BTC-USD").session == "regular"
        fetcher.fetch_prices.assert_called_once_with(["BTC-USD"])
        fetcher.fetch_previous_closes.assert_any_call(["BTC-USD"])

    def test_only_missing_symbols_go_to_yfinance(self) -> None:
        btc = Position(symbol="BTC-USD", quantity=1, avg_cost=1.0, asset_type="crypto")
        eth = Position(symbol="ETH-USD", quantity=1, avg_cost=1.0, asset_type="crypto")
        portfolio = _make_portfolio(positions=[btc, eth])
        fetcher = _make_fetcher_mock(prices={"ETH-USD": 2100.0})
        crypto = _make_crypto_mock(
            prices={"BTC-USD": 50000.0}, prev_closes={"BTC-USD": 49000.0}
        )
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        ):
            snap = build_market_snapshot([portfolio])

        assert snap.quote("BTC-USD").price == 50000.0
        assert snap.quote("ETH-USD").price == 2100.0
        assert snap.quote("BTC-USD").prev_close == 49000.0
        fetcher.fetch_prices.assert_called_once_with(["ETH-USD"])

    def test_nothing_fetched_when_coingecko_has_everything(self) -> None:
        pos = Position(symbol="BTC-USD", quantity=1, avg_cost=1.0, asset_type="crypto")
        portfolio = _make_portfolio(positions=[pos])
        fetcher = _make_fetcher_mock()
        crypto = _make_crypto_mock(prices={"BTC-USD": 50000.0})
        with (
            patch("stonks_cli.market.PriceFetcher", return_value=fetcher),
            patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        ):
            build_market_snapshot([portfolio])
        fetcher.fetch_prices.assert_not_called()
