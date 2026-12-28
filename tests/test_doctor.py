"""Tests for stonks_cli.doctor symbol checks involving bonds."""

from datetime import date
from unittest.mock import MagicMock, patch

from stonks_cli.bond_fetcher import BondQuote, BondSource
from stonks_cli.bonds import BondInfo
from stonks_cli.doctor import check_symbols
from stonks_cli.models import Position

BOND = Position(
    "UST5.0SEP31",
    15,
    100.47,
    bond=BondInfo(maturity=date(2031, 9, 30), coupon=5.0, cusip="91282CRN3"),
)


def _bond_fetcher(quotes: dict[str, BondQuote]) -> MagicMock:
    fetcher = MagicMock()
    fetcher.fetch_quotes.return_value = quotes
    return fetcher


def test_priced_bond_passes_without_yfinance(capsys):
    quote = BondQuote(
        price=99.75,
        prev_close=100.0,
        source=BondSource.FEDINVEST,
        as_of=date(2026, 10, 14),
    )
    fetcher = _bond_fetcher({"UST5.0SEP31": quote})
    with (
        patch("stonks_cli.bond_fetcher.BondPriceFetcher", return_value=fetcher),
        patch("stonks_cli.doctor.yahoo") as yahoo,
    ):
        assert check_symbols([BOND]) is True
    yahoo.last_price.assert_not_called()
    out = capsys.readouterr().out
    assert "UST5.0SEP31" in out
    assert "99.7500 (UST)" in out


def test_unpriced_bond_fails_with_hint(capsys):
    with patch(
        "stonks_cli.bond_fetcher.BondPriceFetcher", return_value=_bond_fetcher({})
    ):
        assert check_symbols([BOND]) is False
    assert "add a Treasury cusip or a manual price" in capsys.readouterr().out


def test_coin_priced_only_by_yahoo_passes(capsys):
    """Regression: doctor asked only CoinGecko, so it failed a coin the
    dashboard prices through its Yahoo fallback."""
    coin = Position("XYZ-USD", 1, 1.0, asset_type="crypto")
    crypto = MagicMock()
    crypto.fetch_prices_and_changes.return_value = ({}, {})
    fetcher = MagicMock()
    fetcher.fetch_prices.return_value = {"XYZ-USD": 2.5}
    fetcher.fetch_previous_closes.return_value = {}
    fetcher.fetch_quote_info.return_value = {}
    with (
        patch("stonks_cli.market.CryptoFetcher", return_value=crypto),
        patch("stonks_cli.fetcher.PriceFetcher", return_value=fetcher),
    ):
        assert check_symbols([coin]) is True
    assert "XYZ-USD" in capsys.readouterr().out
