"""Tests for stonks_cli.models."""

from datetime import date

import pytest

from stonks_cli.bonds import BondInfo, clean_value
from stonks_cli.models import (
    CashPosition,
    Portfolio,
    Position,
    WatchlistItem,
    combined_portfolio_total,
    portfolio_total,
    portfolio_totals,
)
from stonks_cli.quote import Quote, daily_change_abs, daily_change_pct
from tests.helpers import snapshot_from_maps


def _quotes(
    prices: dict[str, float],
    prev_closes: dict[str, float] | None = None,
    sessions: dict[str, str] | None = None,
) -> dict[str, Quote]:
    return snapshot_from_maps(
        prices=prices, prev_closes=prev_closes, sessions=sessions
    ).quotes


class TestCashPosition:
    def test_valid_creation(self):
        cash = CashPosition(currency="usd", amount=1000.0)
        assert cash.currency == "USD"
        assert cash.amount == 1000.0

    def test_currency_uppercase(self):
        assert CashPosition(currency="eur", amount=500.0).currency == "EUR"

    def test_empty_currency_raises(self):
        with pytest.raises(ValueError, match="Currency cannot be empty"):
            CashPosition(currency="", amount=100.0)

    def test_negative_amount_raises(self):
        with pytest.raises(ValueError, match="Amount must be positive"):
            CashPosition(currency="USD", amount=-1.0)

    def test_zero_amount_raises(self):
        with pytest.raises(ValueError, match="Amount must be positive"):
            CashPosition(currency="USD", amount=0.0)


class TestPosition:
    def test_valid_creation(self):
        pos = Position(symbol="AAPL", quantity=100, avg_cost=150.0, currency="USD")
        assert pos.symbol == "AAPL"
        assert pos.quantity == 100
        assert pos.avg_cost == 150.0
        assert pos.currency == "USD"

    def test_symbol_uppercase(self):
        pos = Position(symbol="aapl", quantity=100, avg_cost=150.0)
        assert pos.symbol == "AAPL"

    def test_empty_symbol_raises(self):
        with pytest.raises(ValueError, match="Symbol cannot be empty"):
            Position(symbol="", quantity=100, avg_cost=150.0)

    def test_negative_quantity_raises(self):
        with pytest.raises(ValueError, match="Quantity must be positive"):
            Position(symbol="AAPL", quantity=-1, avg_cost=150.0)

    def test_zero_quantity_raises(self):
        with pytest.raises(ValueError, match="Quantity must be positive"):
            Position(symbol="AAPL", quantity=0, avg_cost=150.0)

    def test_negative_avg_cost_raises(self):
        with pytest.raises(ValueError, match="Average cost must be positive"):
            Position(symbol="AAPL", quantity=100, avg_cost=-1.0)

    def test_zero_avg_cost_raises(self):
        with pytest.raises(ValueError, match="Average cost must be positive"):
            Position(symbol="AAPL", quantity=100, avg_cost=0.0)

    def test_market_value(self):
        pos = Position(symbol="AAPL", quantity=100, avg_cost=150.0)
        assert pos.market_value(160.0) == 16000.0

    def test_unrealized_pnl_profit(self):
        pos = Position(symbol="AAPL", quantity=100, avg_cost=150.0)
        assert pos.unrealized_pnl(160.0) == 1000.0

    def test_unrealized_pnl_loss(self):
        pos = Position(symbol="AAPL", quantity=100, avg_cost=150.0)
        assert pos.unrealized_pnl(140.0) == -1000.0

    def test_asset_type_default_none(self):
        pos = Position(symbol="AAPL", quantity=10, avg_cost=150.0)
        assert pos.asset_type is None

    def test_asset_type_crypto(self):
        pos = Position(
            symbol="BTC-USD", quantity=0.25, avg_cost=50000.0, asset_type="crypto"
        )
        assert pos.asset_type == "crypto"

    def test_asset_type_lowercased(self):
        pos = Position(
            symbol="BTC-USD", quantity=1, avg_cost=100.0, asset_type="CRYPTO"
        )
        assert pos.asset_type == "crypto"

    def test_fractional_quantity(self):
        pos = Position(symbol="BTC-USD", quantity=0.25, avg_cost=50000.0)
        assert pos.quantity == 0.25
        assert pos.market_value(60000.0) == pytest.approx(15000.0)


class TestPositionCurrency:
    def test_currency_is_upper_cased_and_stripped(self):
        pos = Position(symbol="ASML.AS", quantity=1, avg_cost=1.0, currency=" eur ")
        assert pos.currency == "EUR"

    def test_update_upper_cases_currency(self):
        pos = Position(symbol="ASML.AS", quantity=1, avg_cost=1.0)
        pos.update("ASML.AS", 1, 1.0, "gbp")
        assert pos.currency == "GBP"

    @pytest.mark.parametrize("bad", ["", "   "])
    def test_empty_currency_raises(self, bad):
        with pytest.raises(ValueError, match="Currency cannot be empty"):
            Position(symbol="ASML.AS", quantity=1, avg_cost=1.0, currency=bad)

    def test_lowercase_currency_still_converts_in_total(self):
        # Forex rates are keyed by upper-case code; a lowercase YAML value
        # used to miss the lookup and blank the whole total.
        pos = Position(symbol="ASML.AS", quantity=2, avg_cost=1.0, currency="eur")
        total = portfolio_total(
            Portfolio(positions=[pos]),
            _quotes({"ASML.AS": 100.0}),
            {"USD": 1.0, "EUR": 1.1},
        )
        assert total == pytest.approx(220.0)


class TestWatchlistItem:
    def test_valid_creation(self):
        item = WatchlistItem(symbol="TSLA")
        assert item.symbol == "TSLA"

    def test_symbol_uppercase(self):
        item = WatchlistItem(symbol="tsla")
        assert item.symbol == "TSLA"

    def test_empty_symbol_raises(self):
        with pytest.raises(ValueError, match="Symbol cannot be empty"):
            WatchlistItem(symbol="")

    def test_asset_type_default_none(self):
        assert WatchlistItem(symbol="TSLA").asset_type is None

    def test_asset_type_crypto(self):
        item = WatchlistItem(symbol="BTC-USD", asset_type="crypto")
        assert item.asset_type == "crypto"

    def test_asset_type_lowercased(self):
        item = WatchlistItem(symbol="BTC-USD", asset_type="CRYPTO")
        assert item.asset_type == "crypto"


class TestPortfolio:
    @pytest.fixture
    def sample_positions(self):
        return [
            Position(symbol="AAPL", quantity=100, avg_cost=150.0),
            Position(symbol="GOOGL", quantity=50, avg_cost=2800.0),
        ]

    def test_valid_creation(self, sample_positions):
        portfolio = Portfolio(positions=sample_positions)
        assert len(portfolio.positions) == 2

    def test_empty_portfolio(self):
        assert Portfolio().positions == []

    def test_default_base_currency_is_usd(self):
        assert Portfolio().base_currency == "USD"

    def test_base_currency_normalised_to_uppercase(self):
        assert Portfolio(base_currency="eur").base_currency == "EUR"

    def test_default_name_is_none(self):
        assert Portfolio().name is None

    def test_name_preserved(self):
        assert Portfolio(name="Work").name == "Work"

    def test_duplicate_symbols_raises(self):
        positions = [
            Position(symbol="AAPL", quantity=100, avg_cost=150.0),
            Position(symbol="AAPL", quantity=50, avg_cost=160.0),
        ]
        with pytest.raises(ValueError, match="Duplicate symbols in portfolio"):
            Portfolio(positions=positions)

    def test_get_position_existing(self, sample_positions):
        pos = Portfolio(positions=sample_positions).get_position("AAPL")
        assert pos is not None
        assert pos.symbol == "AAPL"

    def test_get_position_case_insensitive(self, sample_positions):
        pos = Portfolio(positions=sample_positions).get_position("aapl")
        assert pos is not None
        assert pos.symbol == "AAPL"

    def test_get_position_missing(self, sample_positions):
        assert Portfolio(positions=sample_positions).get_position("MSFT") is None

    # --- add_position ---

    def test_add_new_position(self):
        p = Portfolio()
        p.add_position("AAPL", 100, 150.0)
        pos = p.get_position("AAPL")
        assert pos is not None
        assert pos.quantity == 100
        assert pos.avg_cost == 150.0

    def test_add_position_normalises_symbol(self):
        p = Portfolio()
        p.add_position("aapl", 10, 100.0)
        assert p.get_position("AAPL") is not None

    def test_add_position_averages_cost(self):
        p = Portfolio()
        p.add_position("AAPL", 100, 100.0)
        p.add_position("AAPL", 100, 200.0)
        pos = p.get_position("AAPL")
        assert pos is not None
        assert pos.quantity == 200
        assert pos.avg_cost == pytest.approx(150.0)

    # --- remove_position ---

    def test_remove_full_position(self):
        p = Portfolio()
        p.add_position("AAPL", 100, 150.0)
        p.remove_position("AAPL", 100)
        assert p.get_position("AAPL") is None

    def test_remove_partial_position(self):
        p = Portfolio()
        p.add_position("AAPL", 100, 150.0)
        p.remove_position("AAPL", 40)
        pos = p.get_position("AAPL")
        assert pos is not None
        assert pos.quantity == 60

    def test_remove_missing_symbol_raises(self):
        p = Portfolio()
        with pytest.raises(ValueError, match="not found"):
            p.remove_position("MSFT", 10)

    def test_remove_excess_quantity_raises(self):
        p = Portfolio()
        p.add_position("AAPL", 50, 150.0)
        with pytest.raises(ValueError, match="only 50 held"):
            p.remove_position("AAPL", 100)

    # --- cash ---

    def test_add_cash_new_currency(self):
        p = Portfolio()
        p.add_cash("USD", 1000.0)
        cash = p.get_cash("USD")
        assert cash is not None
        assert cash.amount == 1000.0

    def test_add_cash_accumulates(self):
        p = Portfolio()
        p.add_cash("EUR", 500.0)
        p.add_cash("EUR", 300.0)
        assert p.get_cash("EUR").amount == pytest.approx(800.0)

    def test_add_cash_normalises_currency(self):
        p = Portfolio()
        p.add_cash("eur", 100.0)
        assert p.get_cash("EUR") is not None

    def test_add_cash_with_padding_tops_up_existing_currency(self):
        p = Portfolio()
        p.add_cash("USD", 100.0)
        p.add_cash(" usd ", 10.0)
        assert [(c.currency, c.amount) for c in p.cash] == [("USD", 110.0)]
        p.remove_cash(" USD ", 110.0)
        assert p.cash == []

    def test_get_cash_missing_returns_none(self):
        assert Portfolio().get_cash("USD") is None

    def test_remove_cash_full(self):
        p = Portfolio()
        p.add_cash("USD", 1000.0)
        p.remove_cash("USD", 1000.0)
        assert p.get_cash("USD") is None

    def test_remove_cash_partial(self):
        p = Portfolio()
        p.add_cash("USD", 1000.0)
        p.remove_cash("USD", 400.0)
        assert p.get_cash("USD").amount == pytest.approx(600.0)

    def test_remove_cash_missing_raises(self):
        p = Portfolio()
        with pytest.raises(ValueError, match="No USD cash position"):
            p.remove_cash("USD", 100.0)

    def test_remove_cash_excess_raises(self):
        p = Portfolio()
        p.add_cash("USD", 500.0)
        with pytest.raises(ValueError, match="only 500.00 held"):
            p.remove_cash("USD", 1000.0)

    def test_duplicate_cash_currencies_raises(self):
        with pytest.raises(ValueError, match="Duplicate currencies"):
            Portfolio(cash=[CashPosition("USD", 100.0), CashPosition("USD", 200.0)])

    # --- watchlist ---

    def test_watchlist_default_empty(self):
        assert Portfolio().watchlist == []

    def test_watchlist_preserved(self):
        items = [WatchlistItem("TSLA"), WatchlistItem("NVDA")]
        p = Portfolio(watchlist=items)
        assert len(p.watchlist) == 2
        assert p.watchlist[0].symbol == "TSLA"

    def test_duplicate_watchlist_raises(self):
        items = [WatchlistItem("TSLA"), WatchlistItem("TSLA")]
        with pytest.raises(ValueError, match="Duplicate symbols in watchlist"):
            Portfolio(watchlist=items)

    def test_get_watch_is_case_insensitive(self):
        p = Portfolio(watchlist=[WatchlistItem("TSLA")])
        assert p.get_watch("tsla") is p.watchlist[0]
        assert p.get_watch("NVDA") is None

    def test_add_watch_appends_normalised_item(self):
        p = Portfolio()
        item = p.add_watch("btc-usd", asset_type="CRYPTO", external_id="bitcoin")
        assert p.watchlist == [item]
        assert item.symbol == "BTC-USD"
        assert item.asset_type == "crypto"
        assert item.external_id == "bitcoin"

    def test_add_watch_duplicate_raises(self):
        p = Portfolio(watchlist=[WatchlistItem("TSLA")])
        with pytest.raises(ValueError, match="already in the watchlist"):
            p.add_watch("tsla")
        assert len(p.watchlist) == 1

    def test_padded_symbols_find_existing_entries(self):
        p = Portfolio(watchlist=[WatchlistItem("AAPL")])
        with pytest.raises(ValueError, match="'AAPL' is already in the watchlist"):
            p.add_watch(" AAPL ")
        assert p.get_watch(" aapl ") is p.watchlist[0]
        p.add_position("MSFT", 1, 10.0)
        p.add_position(" msft ", 1, 20.0)
        assert [(x.symbol, x.quantity) for x in p.positions] == [("MSFT", 2)]
        assert p.get_position(" MSFT ") is p.positions[0]
        p.remove_position(" msft ", 2)
        p.remove_watch(" aapl ")
        assert p.positions == [] and p.watchlist == []

    def test_add_watch_empty_symbol_raises(self):
        with pytest.raises(ValueError, match="Symbol cannot be empty"):
            Portfolio().add_watch("")

    def test_remove_watch_deletes_item(self):
        p = Portfolio(watchlist=[WatchlistItem("TSLA"), WatchlistItem("NVDA")])
        p.remove_watch("tsla")
        assert [w.symbol for w in p.watchlist] == ["NVDA"]

    def test_remove_watch_missing_raises(self):
        with pytest.raises(ValueError, match="not in the watchlist"):
            Portfolio().remove_watch("TSLA")

    # --- settings ---

    def test_set_base_currency_normalises(self):
        p = Portfolio()
        p.set_base_currency(" eur ")
        assert p.base_currency == "EUR"

    @pytest.mark.parametrize("bad", ["", "EU", "EURO", "E1R", "US D"])
    def test_set_base_currency_rejects_invalid(self, bad):
        p = Portfolio()
        with pytest.raises(ValueError, match="Invalid currency code"):
            p.set_base_currency(bad)
        assert p.base_currency == "USD"

    def test_set_name_strips_and_clears(self):
        p = Portfolio()
        p.set_name("  Work  ")
        assert p.name == "Work"
        p.set_name("   ")
        assert p.name is None
        p.set_name("Personal")
        p.set_name(None)
        assert p.name is None


class TestDailyChangePct:
    def test_positive_change(self):
        assert daily_change_pct(110.0, 100.0, "regular") == pytest.approx(10.0)

    def test_negative_change(self):
        assert daily_change_pct(90.0, 100.0, "regular") == pytest.approx(-10.0)

    def test_none_when_prev_is_none(self):
        assert daily_change_pct(110.0, None, "regular") is None

    def test_none_when_prev_is_zero(self):
        assert daily_change_pct(110.0, 0.0, "regular") is None

    def test_none_when_session_closed(self):
        assert daily_change_pct(110.0, 100.0, "closed") is None

    def test_non_closed_sessions_compute(self):
        assert daily_change_pct(110.0, 100.0, "pre") == pytest.approx(10.0)
        assert daily_change_pct(110.0, 100.0, "post") == pytest.approx(10.0)


class TestPortfolioTotal:
    def test_positions_and_cash(self):
        p = Portfolio(
            positions=[Position("AAPL", 10, 150.0)],
            cash=[CashPosition("USD", 500.0)],
        )
        prices = {"AAPL": 200.0}
        rates = {"USD": 1.0}
        assert portfolio_total(p, _quotes(prices), rates) == pytest.approx(2500.0)

    def test_none_when_price_missing(self):
        p = Portfolio(positions=[Position("AAPL", 10, 150.0)])
        assert portfolio_total(p, _quotes({}), {"USD": 1.0}) is None

    def test_none_when_position_rate_missing(self):
        p = Portfolio(positions=[Position("AAPL", 10, 150.0, currency="EUR")])
        assert portfolio_total(p, _quotes({"AAPL": 200.0}), {}) is None

    def test_none_when_cash_rate_missing(self):
        p = Portfolio(cash=[CashPosition("EUR", 1000.0)])
        assert portfolio_total(p, _quotes({}), {}) is None

    def test_empty_portfolio(self):
        assert portfolio_total(Portfolio(), _quotes({}), {}) == pytest.approx(0.0)

    def test_forex_conversion(self):
        p = Portfolio(
            positions=[Position("VOW3", 5, 100.0, currency="EUR")],
        )
        prices = {"VOW3": 120.0}
        rates = {"EUR": 1.1}  # EUR -> USD
        assert portfolio_total(p, _quotes(prices), rates) == pytest.approx(
            5 * 120.0 * 1.1
        )


class TestDailyChangeAbs:
    def test_regular_session(self):
        assert daily_change_abs(110.0, 100.0, "regular") == pytest.approx(10.0)

    def test_none_when_price_missing(self):
        assert daily_change_abs(None, 100.0, "regular") is None
        assert daily_change_abs(110.0, None, "regular") is None

    def test_none_when_closed_or_stale(self):
        assert daily_change_abs(110.0, 100.0, "closed") is None
        assert daily_change_abs(110.0, 100.0, "stale") is None


class TestPortfolioTotals:
    def test_sums_positions_and_cash(self):
        p = Portfolio(
            positions=[Position("AAPL", 10, 150.0), Position("NVDA", 5, 100.0)],
            cash=[CashPosition("USD", 500.0)],
        )
        prices = {"AAPL": 200.0, "NVDA": 90.0}
        prev = {"AAPL": 190.0, "NVDA": 92.0}
        t = portfolio_totals(p, _quotes(prices, prev), {"USD": 1.0})
        assert t.cost == pytest.approx(1500.0 + 500.0 + 500.0)
        assert t.position_cost == pytest.approx(1500.0 + 500.0)
        assert t.daily_chg == pytest.approx(10 * 10.0 + 5 * -2.0)
        assert t.mkt_value == pytest.approx(2000.0 + 450.0 + 500.0)
        assert t.pnl == pytest.approx(500.0 - 50.0)
        assert t.mkt_value - t.cost == pytest.approx(t.pnl)

    def test_converts_to_base_currency(self):
        p = Portfolio(positions=[Position("ASML", 10, 700.0, currency="EUR")])
        t = portfolio_totals(p, _quotes({"ASML": 800.0}, {"ASML": 780.0}), {"EUR": 1.1})
        assert t.cost == pytest.approx(7000.0 * 1.1)
        assert t.position_cost == pytest.approx(7000.0 * 1.1)
        assert t.daily_chg == pytest.approx(200.0 * 1.1)
        assert t.mkt_value == pytest.approx(8000.0 * 1.1)
        assert t.pnl == pytest.approx(1000.0 * 1.1)

    def test_closed_session_contributes_no_daily_change(self):
        p = Portfolio(
            positions=[Position("AAPL", 10, 150.0), Position("SAP.DE", 1, 100.0)],
        )
        prices = {"AAPL": 200.0, "SAP.DE": 120.0}
        prev = {"AAPL": 190.0, "SAP.DE": 110.0}
        sessions = {"SAP.DE": "closed"}
        t = portfolio_totals(p, _quotes(prices, prev, sessions), {"USD": 1.0})
        assert t.daily_chg == pytest.approx(100.0)

    def test_daily_change_none_when_no_position_has_one(self):
        p = Portfolio(positions=[Position("AAPL", 10, 150.0)])
        t = portfolio_totals(p, _quotes({"AAPL": 200.0}), {"USD": 1.0})
        assert t.daily_chg is None
        assert t.pnl == pytest.approx(500.0)

    def test_missing_price_keeps_cost_only(self):
        p = Portfolio(positions=[Position("AAPL", 10, 150.0)])
        t = portfolio_totals(p, _quotes({}), {"USD": 1.0})
        assert t.cost == pytest.approx(1500.0)
        assert t.daily_chg is None
        assert t.mkt_value is None
        assert t.pnl is None

    def test_missing_rate_makes_everything_none(self):
        p = Portfolio(positions=[Position("ASML", 10, 700.0, currency="EUR")])
        t = portfolio_totals(p, _quotes({"ASML": 800.0}, {"ASML": 780.0}), {})
        assert (t.cost, t.daily_chg, t.mkt_value, t.pnl) == (None, None, None, None)
        assert t.position_cost is None

    def test_missing_cash_rate_clears_cost(self):
        p = Portfolio(
            positions=[Position("AAPL", 10, 150.0)],
            cash=[CashPosition("EUR", 100.0)],
        )
        t = portfolio_totals(p, _quotes({"AAPL": 200.0}), {"USD": 1.0})
        assert t.cost is None
        assert t.pnl == pytest.approx(500.0)

    def test_watchlist_is_excluded(self):
        p = Portfolio(watchlist=[WatchlistItem("TSLA")])
        t = portfolio_totals(p, _quotes({"TSLA": 250.0}, {"TSLA": 240.0}), {})
        assert t.cost == pytest.approx(0.0)
        assert t.daily_chg is None
        assert t.mkt_value == pytest.approx(0.0)


class TestCombinedPortfolioTotal:
    def test_empty_list_returns_none_usd(self):
        total, base = combined_portfolio_total([], _quotes({}), {})
        assert total is None
        assert base == "USD"

    def test_sums_across_portfolios_same_base(self):
        p1 = Portfolio(
            positions=[Position("AAPL", 10, 150.0)],
            cash=[CashPosition("USD", 500.0)],
            base_currency="USD",
        )
        p2 = Portfolio(
            positions=[Position("NVDA", 5, 100.0)],
            base_currency="USD",
        )
        prices = {"AAPL": 200.0, "NVDA": 120.0}
        forex = {"USD": {"USD": 1.0}}
        total, base = combined_portfolio_total([p1, p2], _quotes(prices), forex)
        # p1: 10*200 + 500 = 2500; p2: 5*120 = 600; combined = 3100
        assert total == pytest.approx(3100.0)
        assert base == "USD"

    def test_uses_first_portfolio_base_currency(self):
        # p1 base = EUR, p2 base = USD -- the aggregate is reported in EUR.
        p1 = Portfolio(
            positions=[Position("VOW3", 1, 100.0, currency="EUR")],
            base_currency="EUR",
        )
        p2 = Portfolio(
            positions=[Position("AAPL", 1, 100.0, currency="USD")],
            base_currency="USD",
        )
        prices = {"VOW3": 200.0, "AAPL": 200.0}
        # rates keyed by aggregate base ("EUR") -> {pos_currency: multiplier}
        forex = {"EUR": {"EUR": 1.0, "USD": 0.9}}
        total, base = combined_portfolio_total([p1, p2], _quotes(prices), forex)
        # p1 in EUR: 1*200*1.0 = 200; p2 USD->EUR: 1*200*0.9 = 180; total 380
        assert total == pytest.approx(380.0)
        assert base == "EUR"

    def test_returns_none_when_any_portfolio_incomplete(self):
        p1 = Portfolio(positions=[Position("AAPL", 10, 150.0)])
        p2 = Portfolio(positions=[Position("MISSING", 1, 50.0)])
        prices = {"AAPL": 200.0}  # MISSING has no price
        forex = {"USD": {"USD": 1.0}}
        total, base = combined_portfolio_total([p1, p2], _quotes(prices), forex)
        assert total is None
        assert base == "USD"

    def test_returns_none_when_base_rates_absent(self):
        # forex_rates has no entry for the first portfolio's base -> the
        # nested rates dict is empty, so any non-empty portfolio fails.
        p1 = Portfolio(positions=[Position("AAPL", 10, 150.0)])
        total, base = combined_portfolio_total([p1], _quotes({"AAPL": 200.0}), {})
        assert total is None
        assert base == "USD"

    def test_single_portfolio_matches_portfolio_total(self):
        p = Portfolio(
            positions=[Position("AAPL", 10, 150.0)],
            cash=[CashPosition("USD", 500.0)],
        )
        prices = {"AAPL": 200.0}
        forex = {"USD": {"USD": 1.0}}
        combined, _ = combined_portfolio_total([p], _quotes(prices), forex)
        assert combined == pytest.approx(
            portfolio_total(p, _quotes(prices), {"USD": 1.0})
        )


# ---------------------------------------------------------------------------
# Bond positions
# ---------------------------------------------------------------------------


UST_2031 = BondInfo(maturity=date(2031, 9, 30), coupon=5.0)


class TestBondPosition:
    bond = UST_2031

    def test_cost_basis_uses_clean_price(self):
        pos = self._pos()
        assert pos.cost_basis() == pytest.approx(clean_value(self.bond, 15, 100.47))

    def test_value_change_scales_by_face_value(self):
        pos = self._pos()
        assert pos.value_change(0.5) == pytest.approx(clean_value(self.bond, 15, 0.5))

    def _pos(self, **kwargs):
        args = {"symbol": "UST5.0SEP31", "quantity": 15, "avg_cost": 100.47}
        return Position(**{**args, **kwargs, "bond": self.bond})

    def test_asset_type_forced_to_bond(self):
        assert self._pos(asset_type="equity").asset_type == "bond"
        assert self._pos().is_bond

    def test_plain_position_is_not_bond(self):
        assert not Position(symbol="TLT", quantity=1, avg_cost=90.0).is_bond

    def test_market_value_includes_accrued_interest(self):
        pos = self._pos()
        value = pos.market_value(100.47, as_of=date(2026, 10, 15))
        # 15 x 1000 x 100.47% + 15 x 25 x 15/182 accrued
        assert value == pytest.approx(15070.5 + 15 * 25 * 15 / 182)

    def test_market_value_on_coupon_date_has_no_accrual(self):
        pos = self._pos()
        assert pos.market_value(99.75, as_of=date(2026, 9, 30)) == pytest.approx(
            14962.5
        )

    def test_unrealized_pnl_on_clean_price(self):
        assert self._pos().unrealized_pnl(99.75) == pytest.approx(-108.0)

    def test_update_sets_and_clears_bond(self):
        pos = self._pos()
        pos.update("UST5.0SEP31", 10, 100.0, "USD", "bond", None, bond=None)
        assert pos.bond is None
        assert pos.market_value(100.0) == pytest.approx(1000.0)
        pos.update("UST5.0SEP31", 10, 100.0, "USD", None, None, bond=self.bond)
        assert pos.is_bond and pos.asset_type == "bond"

    def test_portfolio_total_uses_bond_value(self):
        pos = self._pos()
        total = portfolio_total(
            Portfolio(positions=[pos]), _quotes({pos.symbol: 100.0}), {"USD": 1.0}
        )
        assert total == pytest.approx(pos.market_value(100.0))


class TestSharedValidation:
    def test_failed_update_leaves_position_unchanged(self):
        pos = Position(symbol="AAPL", quantity=1, avg_cost=10.0)
        with pytest.raises(ValueError, match="Quantity must be positive"):
            pos.update("MSFT", 0, 20.0, "EUR")
        assert (pos.symbol, pos.quantity, pos.currency) == ("AAPL", 1, "USD")

    @pytest.mark.parametrize("symbol", ["", "  "])
    def test_blank_symbol_rejected(self, symbol):
        with pytest.raises(ValueError, match="Symbol cannot be empty"):
            WatchlistItem(symbol=symbol)

    def test_codes_are_stripped_and_uppercased(self):
        cash = CashPosition(currency=" eur ", amount=5.0)
        assert cash.currency == "EUR"

    @pytest.mark.parametrize(("raw", "expected"), [(" Crypto ", "crypto"), ("", None)])
    def test_asset_type_normalised(self, raw, expected):
        assert Position("X", 1, 1.0, asset_type=raw).asset_type == expected

    def test_portfolio_label(self):
        assert Portfolio(name="Main").label(0) == "Main"
        assert Portfolio().label(2) == "Portfolio 3"


class TestToBase:
    def test_converts_with_rate(self):
        from stonks_cli.models import to_base

        assert to_base(10.0, "EUR", {"EUR": 1.1}) == pytest.approx(11.0)

    def test_missing_rate_or_amount_is_none(self):
        from stonks_cli.models import to_base

        assert to_base(10.0, "GBP", {"EUR": 1.1}) is None
        assert to_base(None, "EUR", {"EUR": 1.1}) is None

    def test_base_values(self):
        pos = Position("ASML.AS", 2, 600.0, currency="EUR")
        assert pos.base_value(700.0, {"EUR": 1.1}) == pytest.approx(1540.0)
        assert pos.base_value(None, {"EUR": 1.1}) is None
        assert CashPosition("EUR", 100.0).base_value({"EUR": 1.1}) == pytest.approx(
            110.0
        )
