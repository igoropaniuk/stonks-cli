"""Tests for stonks_cli.holdings."""

from datetime import date

from stonks_cli.bonds import BondInfo
from stonks_cli.holdings import AssetClass, asset_class, classify, classify_portfolios
from stonks_cli.models import Portfolio, Position, WatchlistItem

BOND = BondInfo(maturity=date(2031, 9, 30), coupon=5.0, price=99.0)


class TestAssetClass:
    def test_bond_terms_win(self):
        assert asset_class(Position("UST", 1, 99.0, bond=BOND)) is AssetClass.BOND

    def test_tag_decides_crypto(self):
        assert (
            asset_class(WatchlistItem("LINK", asset_type="crypto")) is AssetClass.CRYPTO
        )
        assert (
            asset_class(WatchlistItem("BTC-USD", asset_type="etf")) is AssetClass.EQUITY
        )

    def test_untagged_pair_is_crypto_but_share_class_is_not(self):
        assert asset_class(WatchlistItem("BTC-USD")) is AssetClass.CRYPTO
        assert asset_class(WatchlistItem("BRK-B")) is AssetClass.EQUITY


class TestClassify:
    def test_first_occurrence_wins(self):
        first = Portfolio(positions=[Position("ABC-USD", 1, 1.0, asset_type="crypto")])
        second = Portfolio(watchlist=[WatchlistItem("ABC-USD", asset_type="etf")])
        held = classify_portfolios([first, second])
        assert (held.crypto, held.equities) == (["ABC-USD"], [])

    def test_sorts_and_keeps_ids(self):
        held = classify(
            [
                Position("AAPL", 1, 1.0),
                Position("UST", 1, 99.0, bond=BOND),
                WatchlistItem("ETH-USD", external_id="ethereum"),
            ]
        )
        assert held.equities == ["AAPL"]
        assert held.crypto == ["ETH-USD"]
        assert list(held.bonds) == ["UST"]
        assert held.external_ids == {"ETH-USD": "ethereum"}
        assert held.priced_by_market == ["AAPL", "ETH-USD"]

    def test_bond_terms_win_over_an_earlier_watchlist_entry(self):
        watcher = Portfolio(watchlist=[WatchlistItem("UST", external_id="x")])
        holder = Portfolio(positions=[Position("UST", 1, 99.0, bond=BOND)])
        for order in ([watcher, holder], [holder, watcher]):
            held = classify_portfolios(order)
            assert (held.bonds, held.equities) == ({"UST": BOND}, [])
