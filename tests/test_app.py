"""Tests for the Textual portfolio TUI."""

from unittest.mock import MagicMock, patch

import pytest
from textual.app import App
from textual.binding import Binding
from textual.css.query import NoMatches, TooManyMatches
from textual.widgets import Button, DataTable, Input, Label, Static

from stonks_cli import app_actions
from stonks_cli.app import PortfolioApp
from stonks_cli.forms import (
    CashFormScreen,
    ConfirmScreen,
    EquityFormScreen,
    TypeSelectScreen,
    WatchFormScreen,
)
from stonks_cli.market import MarketSnapshot
from stonks_cli.models import CashPosition, Portfolio, Position, WatchlistItem
from stonks_cli.news_fetcher import NewsItem
from stonks_cli.portfolio_table import TABLE_COLUMNS, pick_columns, visible_columns
from stonks_cli.quote import Quote
from stonks_cli.widgets import FooterWithTotal, PortfolioTableWidget

# Capture before autouse fixture in conftest.py replaces it with a lambda
_REAL_REFRESH_PRICES = PortfolioApp.__dict__["_refresh_prices"]
_REAL_REFRESH_NEWS = PortfolioApp.__dict__["_refresh_news"]

USD_RATES = {"USD": {"USD": 1.0}}

# The dashboard opens with the compact columns.
_COLS = pick_columns(TABLE_COLUMNS, visible_columns(wide=False))
_COL_LAST = _COLS.index("Last Price")
_COL_CHG = _COLS.index("Daily Chg")
_COL_CHG_PCT = _COLS.index("Daily Chg %")
_COL_MKT = _COLS.index("Mkt Value")
_COL_PNL = _COLS.index("Unrealized P&L")
_COL_COST = _COLS.index("Avg Cost")


def _total_cell(table: DataTable, col: int) -> str:
    """Return the text of *col* in the TOTAL row (always the last row)."""
    last = table.row_count - 1
    assert str(table.get_cell_at((last, 0))) == "TOTAL"
    return str(table.get_cell_at((last, col)))


@pytest.fixture
def portfolio() -> Portfolio:
    return Portfolio(
        positions=[
            Position(symbol="AAPL", quantity=100, avg_cost=150.0),
            Position(symbol="NVDA", quantity=200, avg_cost=112.0),
        ]
    )


@pytest.mark.asyncio
async def test_table_row_count(portfolio: Portfolio) -> None:
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert table.row_count == 3  # 2 positions + TOTAL


@pytest.mark.asyncio
async def test_symbols_appear_in_table(portfolio: Portfolio) -> None:
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert str(table.get_cell_at((0, 0))) == "AAPL"
        assert str(table.get_cell_at((1, 0))) == "NVDA"


@pytest.mark.asyncio
async def test_profit_pnl_is_green(portfolio: Portfolio) -> None:
    """P&L cell must carry green style when position is in profit."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}  # AAPL profit, NVDA loss
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        pnl_cell = table.get_cell_at((0, _COL_PNL))  # AAPL row
        assert "green" in pnl_cell.style


@pytest.mark.asyncio
async def test_loss_pnl_is_red(portfolio: Portfolio) -> None:
    """P&L cell must carry red style when position is at a loss."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}  # NVDA at a loss (cost 112)
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        pnl_cell = table.get_cell_at((1, _COL_PNL))  # NVDA row
        assert "red" in pnl_cell.style


@pytest.mark.asyncio
async def test_missing_price_shows_na(portfolio: Portfolio) -> None:
    """When a symbol has no price, all computed cells show N/A."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert str(table.get_cell_at((0, _COL_LAST))) == "N/A"
        assert str(table.get_cell_at((0, _COL_MKT))) == "N/A"
        assert str(table.get_cell_at((0, _COL_PNL))) == "N/A"


@pytest.mark.asyncio
async def test_apply_snapshot_updates_table(portfolio: Portfolio) -> None:
    """Calling _apply_snapshot() with new data re-renders the table."""
    app = PortfolioApp(
        portfolios=[portfolio],
        prices={"AAPL": 160.0, "NVDA": 90.0},
        forex_rates=USD_RATES,
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        app._apply_snapshot(
            MarketSnapshot.from_maps(
                prices={"AAPL": 200.0, "NVDA": 50.0}, forex_rates=USD_RATES
            )
        )
        await pilot.pause()
        table = app.query_one(DataTable)
        assert str(table.get_cell_at((0, _COL_LAST))) == "200.00"


@pytest.mark.asyncio
async def test_default_refresh_interval(portfolio: Portfolio) -> None:
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.refresh_interval == 60.0


@pytest.mark.asyncio
async def test_custom_refresh_interval(portfolio: Portfolio) -> None:
    app = PortfolioApp(
        portfolios=[portfolio], prices={}, forex_rates=USD_RATES, refresh_interval=30.0
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.refresh_interval == 30.0


@pytest.mark.asyncio
async def test_total_usd_single_currency(portfolio: Portfolio) -> None:
    """Total reflects sum of all position market values (all USD)."""
    # AAPL: 100 * 160 = 16 000, NVDA: 200 * 90 = 18 000  ->  total = 34 000
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        mkt = _total_cell(app.query_one(DataTable), _COL_MKT)
        assert "34,000.00" in mkt


@pytest.mark.asyncio
async def test_total_converts_foreign_currency() -> None:
    """Market value of a EUR position is converted to USD in the total."""
    portfolio = Portfolio(
        positions=[
            Position(symbol="ASML", quantity=10, avg_cost=700.0, currency="EUR"),
        ]
    )
    # ASML last price = 800 EUR, EUR/USD = 1.1  ->  total = 10 * 800 * 1.1 = 8 800
    prices = {"ASML": 800.0}
    forex_rates = {"USD": {"USD": 1.0, "EUR": 1.1}}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=forex_rates)

    async with app.run_test() as pilot:
        await pilot.pause()
        mkt = _total_cell(app.query_one(DataTable), _COL_MKT)
        assert "8,800.00" in mkt


@pytest.mark.asyncio
async def test_total_row_shows_cost_daily_change_and_pnl(
    portfolio: Portfolio,
) -> None:
    """TOTAL row sums daily change, market value and P&L."""
    # AAPL 100 @ 150 -> 160 (prev 155); NVDA 200 @ 112 -> 90 (prev 91)
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    prev_closes = {"AAPL": 155.0, "NVDA": 91.0}
    app = PortfolioApp(
        portfolios=[portfolio],
        prices=prices,
        prev_closes=prev_closes,
        forex_rates=USD_RATES,
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert _total_cell(table, 1) == "USD"
        assert _total_cell(table, _COL_COST) == "--"  # no sum under Avg Cost
        assert _total_cell(table, _COL_CHG) == "+300.00"  # 500 - 200
        assert _total_cell(table, _COL_MKT) == "34,000.00"
        assert _total_cell(table, _COL_PNL) == "-3,400.00"
        assert _total_cell(table, 2) == "--"  # Qty
        assert _total_cell(table, _COL_LAST) == "--"
        assert _total_cell(table, _COL_CHG_PCT) == "+0.89%"  # 300 / 33,700


@pytest.mark.asyncio
async def test_total_row_has_no_row_meta(portfolio: Portfolio) -> None:
    """Item actions ignore the TOTAL row: it has no RowMeta."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        widget = app.query_one(PortfolioTableWidget)
        table = widget.query_one(DataTable)
        table.move_cursor(row=table.row_count - 1)
        await pilot.pause()
        assert widget.get_row_meta() is None


@pytest.mark.asyncio
async def test_status_bar_shows_obtaining_when_no_prices(portfolio: Portfolio) -> None:
    """Status bar shows 'Obtaining market data...' before any prices are loaded."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        status = app.query_one("#status", Static)
        assert "Obtaining market data" in str(status.content)


@pytest.mark.asyncio
async def test_status_bar_clears_after_prices_loaded(portfolio: Portfolio) -> None:
    """Status bar is empty once prices have been loaded."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        status = app.query_one("#status", Static)
        assert str(status.content).strip() == ""


@pytest.mark.asyncio
async def test_total_shows_dash_when_any_price_missing(
    portfolio: Portfolio,
) -> None:
    """Total shows -- when any equity position has no price yet."""
    prices = {"AAPL": 160.0}  # NVDA price is missing
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        mkt = _total_cell(app.query_one(DataTable), _COL_MKT)
        assert mkt == "--"


@pytest.mark.asyncio
async def test_total_shows_dash_when_equity_forex_rate_missing() -> None:
    """Total shows -- when the forex rate for an equity currency is missing."""
    portfolio = Portfolio(
        positions=[
            Position(symbol="ASML.AS", quantity=10, avg_cost=700.0, currency="EUR")
        ],
        base_currency="USD",
    )
    # EUR rate is absent from forex_rates
    forex_rates: dict[str, dict[str, float]] = {"USD": {"USD": 1.0}}
    prices = {"ASML.AS": 800.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=forex_rates)

    async with app.run_test() as pilot:
        await pilot.pause()
        mkt = _total_cell(app.query_one(DataTable), _COL_MKT)
        assert mkt == "--"


@pytest.mark.asyncio
async def test_pre_market_badge_shown(portfolio: Portfolio) -> None:
    """Price cell for a 'pre' session symbol contains 'PRE'."""
    prices = {"AAPL": 158.0, "NVDA": 90.0}
    sessions = {"AAPL": "pre"}
    app = PortfolioApp(
        portfolios=[portfolio], prices=prices, forex_rates=USD_RATES, sessions=sessions
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        price_cell = table.get_cell_at((0, _COL_LAST))
        assert "PRE" in str(price_cell)


@pytest.mark.asyncio
async def test_after_hours_badge_shown(portfolio: Portfolio) -> None:
    """Price cell for a 'post' session symbol contains 'AH'."""
    prices = {"AAPL": 162.0, "NVDA": 90.0}
    sessions = {"AAPL": "post"}
    app = PortfolioApp(
        portfolios=[portfolio], prices=prices, forex_rates=USD_RATES, sessions=sessions
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        price_cell = table.get_cell_at((0, _COL_LAST))
        assert "AH" in str(price_cell)


@pytest.mark.asyncio
async def test_regular_session_no_badge(portfolio: Portfolio) -> None:
    """Price cell for 'regular' session is a plain number with no badge."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    sessions = {"AAPL": "regular"}
    app = PortfolioApp(
        portfolios=[portfolio], prices=prices, forex_rates=USD_RATES, sessions=sessions
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        price_cell = str(table.get_cell_at((0, _COL_LAST)))
        assert price_cell == "160.00"
        assert "PRE" not in price_cell
        assert "AH" not in price_cell


@pytest.mark.asyncio
async def test_multiple_portfolios_separate_tables() -> None:
    """Two portfolios render in separate tables."""
    p1 = Portfolio(
        name="Work",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    p2 = Portfolio(
        name="Personal",
        positions=[Position(symbol="NVDA", quantity=5, avg_cost=800.0)],
    )
    prices = {"AAPL": 160.0, "NVDA": 850.0}
    app = PortfolioApp(portfolios=[p1, p2], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        t0 = app.query_one("#table-0", DataTable)
        t1 = app.query_one("#table-1", DataTable)
        assert t0.row_count == 2  # position + TOTAL
        assert t1.row_count == 2
        assert str(t0.get_cell_at((0, 0))) == "AAPL"
        assert str(t1.get_cell_at((0, 0))) == "NVDA"


@pytest.mark.asyncio
async def test_closed_session_badge_shown(portfolio: Portfolio) -> None:
    """Price cell for a 'closed' session symbol contains 'CLS'."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    sessions = {"AAPL": "closed"}
    app = PortfolioApp(
        portfolios=[portfolio], prices=prices, forex_rates=USD_RATES, sessions=sessions
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        price_cell = table.get_cell_at((0, _COL_LAST))
        assert "CLS" in str(price_cell)


@pytest.mark.asyncio
async def test_cash_position_with_known_rate_shown() -> None:
    """Cash row with a known forex rate renders amount and market value."""
    portfolio = Portfolio(
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
        cash=[CashPosition(currency="EUR", amount=5000.0)],
        base_currency="USD",
    )
    prices = {"AAPL": 160.0}
    forex_rates = {"USD": {"USD": 1.0, "EUR": 1.1}}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=forex_rates)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        # Cash row follows the equity row (row index 1)
        assert str(table.get_cell_at((1, 0))) == "EUR"
        assert str(table.get_cell_at((1, 1))) == "Cash"
        # Market value = 5000 * 1.1 = 5500
        assert "5,500.00" in str(table.get_cell_at((1, _COL_MKT)))


@pytest.mark.asyncio
async def test_cash_position_without_rate_shows_na() -> None:
    """Cash row with no forex rate shows N/A for price and market value."""
    portfolio = Portfolio(
        positions=[],
        cash=[CashPosition(currency="JPY", amount=100000.0)],
        base_currency="USD",
    )
    forex_rates: dict[str, dict[str, float]] = {"USD": {"USD": 1.0}}
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=forex_rates)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert str(table.get_cell_at((0, 0))) == "JPY"
        assert str(table.get_cell_at((0, _COL_LAST))) == "N/A"
        assert str(table.get_cell_at((0, _COL_MKT))) == "N/A"


@pytest.mark.asyncio
async def test_apply_snapshot_sets_all_fields(portfolio: Portfolio) -> None:
    """_apply_snapshot stores the full snapshot and triggers re-render."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        app._apply_snapshot(
            MarketSnapshot.from_maps(
                prices={"AAPL": 170.0},
                forex_rates=USD_RATES,
                sessions={"AAPL": "pre"},
                exchange_codes={"AAPL": "NMS"},
            )
        )
        await pilot.pause()
        assert app._snap.quote("AAPL").session == "pre"
        assert app._snap.quote("AAPL").exchange == "NMS"
        table = app.query_one(DataTable)
        assert "PRE" in str(table.get_cell_at((0, _COL_LAST)))


@pytest.mark.asyncio
async def test_apply_snapshot_replaces_snap_atomically(
    portfolio: Portfolio,
) -> None:
    """_apply_snapshot replaces the entire stored snapshot."""
    app = PortfolioApp(
        portfolios=[portfolio],
        prices={},
        forex_rates=USD_RATES,
        sessions={"AAPL": "post"},
    )
    app._snap.quotes["AAPL"] = Quote(session="post", exchange="NMS")

    async with app.run_test() as pilot:
        await pilot.pause()
        new_snap = MarketSnapshot.from_maps(
            prices={"AAPL": 160.0}, forex_rates=USD_RATES, sessions={"AAPL": "post"}
        )
        app._apply_snapshot(new_snap)
        await pilot.pause()
        assert app._snap is new_snap


@pytest.mark.asyncio
async def test_refresh_prices_applies_snapshot(portfolio: Portfolio) -> None:
    """_refresh_prices forwards the MarketSnapshot returned by build_market_snapshot."""
    snap = MarketSnapshot.from_maps(
        prices={"AAPL": 160.0, "NVDA": 90.0},
        sessions={"AAPL": "regular", "NVDA": "regular"},
        exchange_codes={"AAPL": "NMS", "NVDA": "NMS"},
        forex_rates={"USD": {"USD": 1.0}},
        prev_closes={"AAPL": 155.0, "NVDA": 85.0},
    )

    with patch("stonks_cli.app.build_market_snapshot", return_value=snap) as mock_bms:
        app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.call_from_thread = lambda fn, *a, **kw: fn(*a, **kw)
            _REAL_REFRESH_PRICES.__wrapped__(app)
            await pilot.pause()

    mock_bms.assert_called_once_with([portfolio])
    assert app._snap is snap


@pytest.mark.asyncio
async def test_populate_tables_no_matches_is_silent(portfolio: Portfolio) -> None:
    """_populate_tables swallows NoMatches from the status widget gracefully."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "query_one", side_effect=NoMatches):
            # Must not raise
            app._populate_tables()


@pytest.mark.asyncio
async def test_populate_single_no_matches_returns_early(portfolio: Portfolio) -> None:
    """_populate_single returns without error when widgets are gone."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "query_one", side_effect=NoMatches):
            app._populate_single()  # must not raise


@pytest.mark.asyncio
async def test_refresh_prices_missing_symbol_absent_from_prices(
    portfolio: Portfolio,
) -> None:
    """A symbol absent from the snapshot is absent from app.prices after refresh."""
    snap = MarketSnapshot.from_maps(
        prices={"AAPL": 160.0},  # NVDA missing
        sessions={"AAPL": "regular"},
        exchange_codes={},
        forex_rates={"USD": {"USD": 1.0}},
        prev_closes={},
    )

    with patch("stonks_cli.app.build_market_snapshot", return_value=snap):
        app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.call_from_thread = lambda fn, *a, **kw: fn(*a, **kw)
            _REAL_REFRESH_PRICES.__wrapped__(app)
            await pilot.pause()

    assert app._snap.quote("NVDA").price is None


@pytest.mark.asyncio
async def test_refresh_prices_exception_shown_in_error_bar(
    portfolio: Portfolio,
) -> None:
    """An exception in build_market_snapshot is surfaced via the #error bar."""
    with patch(
        "stonks_cli.app.build_market_snapshot", side_effect=RuntimeError("network down")
    ):
        app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.call_from_thread = lambda fn, *a, **kw: fn(*a, **kw)
            _REAL_REFRESH_PRICES.__wrapped__(app)
            await pilot.pause()

            err = app.query_one("#error", Static)
            assert err.has_class("visible")
            assert "network down" in str(err.render())


@pytest.mark.asyncio
async def test_refresh_prices_clears_error_bar_on_success(
    portfolio: Portfolio,
) -> None:
    """A successful refresh clears a previously shown error."""
    snap = MarketSnapshot.from_maps(
        prices={"AAPL": 160.0, "NVDA": 90.0},
        sessions={},
        exchange_codes={},
        forex_rates={"USD": {"USD": 1.0}},
        prev_closes={},
    )

    with patch(
        "stonks_cli.app.build_market_snapshot", side_effect=RuntimeError("network down")
    ):
        app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.call_from_thread = lambda fn, *a, **kw: fn(*a, **kw)
            _REAL_REFRESH_PRICES.__wrapped__(app)
            await pilot.pause()

            # Confirm error is shown, then run a successful refresh
            assert app.query_one("#error", Static).has_class("visible")

            with patch("stonks_cli.app.build_market_snapshot", return_value=snap):
                _REAL_REFRESH_PRICES.__wrapped__(app)
                await pilot.pause()

            assert not app.query_one("#error", Static).has_class("visible")


@pytest.mark.asyncio
async def test_refresh_prices_ignores_shutdown_race(portfolio: Portfolio) -> None:
    """Shutdown-time call_from_thread failures are treated as a harmless race."""
    snap = MarketSnapshot.from_maps(
        prices={"AAPL": 160.0},
        sessions={"AAPL": "regular"},
        exchange_codes={},
        forex_rates={"USD": {"USD": 1.0}},
        prev_closes={},
    )

    with patch("stonks_cli.app.build_market_snapshot", return_value=snap):
        app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)
        async with app.run_test() as pilot:
            await pilot.pause()

            def _raise_not_running(fn, *a, **kw):
                raise RuntimeError("App is not running")

            app.call_from_thread = _raise_not_running

            # Must not raise even though the UI loop is already considered gone.
            _REAL_REFRESH_PRICES.__wrapped__(app)
            await pilot.pause()

    assert not app._snap.has_prices


@pytest.mark.asyncio
async def test_sort_by_column_header(portfolio: Portfolio) -> None:
    """Clicking a column header sorts the table by that column."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        # Default order: AAPL, NVDA
        assert str(table.get_cell_at((0, 0))) == "AAPL"
        assert str(table.get_cell_at((2, 0))) == "TOTAL"

        col_keys = list(table.columns.keys())
        col0_key = col_keys[0]
        col0_label = table.columns[col0_key].label

        # Sort by Instrument column (index 0) -- ascending
        table.post_message(
            DataTable.HeaderSelected(table, col0_key, 0, label=col0_label)
        )
        await pilot.pause()
        assert str(table.get_cell_at((0, 0))) == "AAPL"
        assert str(table.get_cell_at((1, 0))) == "NVDA"

        # Click same column again -- reverse to descending
        table.post_message(
            DataTable.HeaderSelected(table, col0_key, 0, label=col0_label)
        )
        await pilot.pause()
        assert str(table.get_cell_at((0, 0))) == "NVDA"
        assert str(table.get_cell_at((1, 0))) == "AAPL"
        # The TOTAL row stays pinned to the bottom in either direction.
        assert str(table.get_cell_at((2, 0))) == "TOTAL"


@pytest.mark.asyncio
async def test_sort_by_different_column(portfolio: Portfolio) -> None:
    """Switching sort to a different column resets direction to ascending."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        col_keys = list(table.columns.keys())

        # Sort by Mkt Value column (index 5) -- ascending
        # AAPL: 100*160=16000, NVDA: 200*90=18000
        mkt_key = col_keys[_COL_MKT]
        table.post_message(
            DataTable.HeaderSelected(
                table, mkt_key, _COL_MKT, label=table.columns[mkt_key].label
            )
        )
        await pilot.pause()
        assert str(table.get_cell_at((0, 0))) == "AAPL"  # 16000 < 18000

        # Now switch to Instrument column (index 0) -- should reset to ascending
        col0_key = col_keys[0]
        table.post_message(
            DataTable.HeaderSelected(
                table, col0_key, 0, label=table.columns[col0_key].label
            )
        )
        await pilot.pause()
        assert str(table.get_cell_at((0, 0))) == "AAPL"


def _labels(table: DataTable) -> list[str]:
    return [str(col.label) for col in table.ordered_columns]


@pytest.mark.asyncio
async def test_c_toggles_the_wide_columns(portfolio: Portfolio) -> None:
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert _labels(table) == list(_COLS)

        await pilot.press("c")
        await pilot.pause()
        assert _labels(table) == list(TABLE_COLUMNS)
        aapl = [str(c) for c in table.get_row_at(0)]
        total = [str(c) for c in table.get_row_at(2)]
        # AAPL: 16 000 of 34 000
        assert aapl[-3:] == ["+1,000.00", "+6.67%", "47.06%"]
        assert total[TABLE_COLUMNS.index("Base Value")] == "34,000.00"
        assert total[TABLE_COLUMNS.index("Mkt Value")] == "--"

        await pilot.press("c")
        await pilot.pause()
        assert _labels(table) == list(_COLS)
        assert _total_cell(table, _COLS.index("Mkt Value")) == "34,000.00"


@pytest.mark.asyncio
async def test_sort_survives_the_column_toggle(portfolio: Portfolio) -> None:
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        widget = app.query_one(PortfolioTableWidget)

        def click(index: int) -> None:
            key = list(table.columns.keys())[index]
            table.post_message(
                DataTable.HeaderSelected(
                    table, key, index, label=table.columns[key].label
                )
            )

        # Unrealized P&L ascending: NVDA (-4 400) before AAPL (+1 000).
        click(_COL_PNL)
        await pilot.pause()
        assert str(table.get_cell_at((0, 0))) == "NVDA"

        await pilot.press("c")
        await pilot.pause()
        assert widget.wide
        assert str(table.get_cell_at((0, 0))) == "NVDA"

        # In the wide view a header index maps to its own column: Weight
        # ascending puts AAPL (47%) first.
        click(TABLE_COLUMNS.index("Weight"))
        await pilot.pause()
        assert str(table.get_cell_at((0, 0))) == "AAPL"

        # Back to compact: the Weight sort is dropped with its column.
        await pilot.press("c")
        await pilot.pause()
        assert not widget.wide
        assert str(table.get_cell_at((0, 0))) == "AAPL"


@pytest.mark.asyncio
async def test_column_toggle_keeps_the_selected_row(portfolio: Portfolio) -> None:
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        widget = app.query_one(PortfolioTableWidget)

        def selected() -> str:
            meta = widget.get_row_meta()
            assert meta is not None
            return meta.symbol

        table.move_cursor(row=1)
        await pilot.press("c")
        await pilot.pause()
        assert selected() == "NVDA"

        # Weight descending puts NVDA (53%) first, and the cursor follows.
        weight = TABLE_COLUMNS.index("Weight")
        key = list(table.columns.keys())[weight]
        for _ in range(2):
            table.post_message(
                DataTable.HeaderSelected(
                    table, key, weight, label=table.columns[key].label
                )
            )
            await pilot.pause()
        assert table.cursor_row == 0
        assert selected() == "NVDA"

        # Hiding Weight drops the sort, which moves NVDA back to row 1.
        await pilot.press("c")
        await pilot.pause()
        assert table.cursor_row == 1
        assert selected() == "NVDA"


@pytest.mark.asyncio
async def test_wide_columns_fit_their_amounts() -> None:
    big = Portfolio(
        positions=[
            Position(symbol="BIG", quantity=100_000, avg_cost=100.0),
            Position(symbol="AAPL", quantity=1, avg_cost=150.0),
        ]
    )
    prices = {"BIG": 111.1104, "AAPL": 160.0}
    app = PortfolioApp(portfolios=[big], prices=prices, forex_rates=USD_RATES)

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("c")
        await pilot.pause()
        table = app.query_one(DataTable)
        base = TABLE_COLUMNS.index("Base Value")
        assert str(table.get_cell_at((0, base))) == "11,111,040.00"
        # No column is narrower than its widest cell, so nothing is cut;
        # the table scrolls horizontally instead.
        for i, col in enumerate(table.ordered_columns):
            cells = [str(table.get_cell_at((r, i))) for r in range(table.row_count)]
            assert col.width >= max(len(c) for c in [str(col.label), *cells])
        assert table.virtual_size.width > table.size.width


@pytest.mark.asyncio
async def test_stacked_portfolios_keep_their_columns_aligned() -> None:
    small = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=150.0)])
    big = Portfolio(
        positions=[Position(symbol="BIG", quantity=100_000, avg_cost=100.0)]
    )
    prices = {"BIG": 111.1104, "AAPL": 160.0}
    app = PortfolioApp(portfolios=[small, big], prices=prices, forex_rates=USD_RATES)

    async with app.run_test(size=(120, 40)) as pilot:
        for _ in range(2):
            await pilot.pause()
            tables = list(app.query(DataTable))
            widths = [[col.width for col in t.ordered_columns] for t in tables]
            assert widths[0] == widths[1]
            await pilot.press("c")


@pytest.mark.asyncio
async def test_populate_for_no_matches_returns_early() -> None:
    """_populate_for returns without error when widgets are gone."""
    p1 = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    p2 = Portfolio(positions=[Position(symbol="NVDA", quantity=1, avg_cost=100.0)])
    app = PortfolioApp(
        portfolios=[p1, p2],
        prices={"AAPL": 100.0, "NVDA": 100.0},
        forex_rates=USD_RATES,
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "query_one", side_effect=NoMatches):
            app._populate_for(0, p1)  # must not raise


# ------------------------------------------------------------------
# Helper method tests
# ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pname_with_named_portfolio() -> None:
    """_pname returns the portfolio name when set."""
    p = Portfolio(
        name="Work", positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)]
    )
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=USD_RATES)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._pname(0) == "Work"


@pytest.mark.asyncio
async def test_pname_unnamed_portfolio() -> None:
    """_pname returns 'Portfolio N' when name is empty."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=USD_RATES)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._pname(0) == "Portfolio 1"


@pytest.mark.asyncio
async def test_table_to_portfolio_index_single() -> None:
    """Single portfolio always returns index 0."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    app = PortfolioApp(portfolios=[p], prices={"AAPL": 100.0}, forex_rates=USD_RATES)
    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert app._table_to_portfolio_index(table) == 0


@pytest.mark.asyncio
async def test_table_to_portfolio_index_multi() -> None:
    """Multi-portfolio maps table id to correct index."""
    p1 = Portfolio(
        name="A", positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)]
    )
    p2 = Portfolio(
        name="B", positions=[Position(symbol="NVDA", quantity=1, avg_cost=100.0)]
    )
    app = PortfolioApp(
        portfolios=[p1, p2],
        prices={"AAPL": 100.0, "NVDA": 100.0},
        forex_rates=USD_RATES,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        t1 = app.query_one("#table-1", DataTable)
        assert app._table_to_portfolio_index(t1) == 1


@pytest.mark.asyncio
async def test_get_active_table_and_index_returns_focused(portfolio: Portfolio) -> None:
    """Returns the focused DataTable and its index."""
    prices = {"AAPL": 100.0, "NVDA": 100.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)
    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()
        result = app._get_active_table_and_index()
        assert result is not None
        assert result[0] is table
        assert result[1] == 0


@pytest.mark.asyncio
async def test_get_active_table_and_index_fallback(portfolio: Portfolio) -> None:
    """Falls back to the single DataTable when nothing is focused."""
    prices = {"AAPL": 100.0, "NVDA": 100.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)
    async with app.run_test() as pilot:
        await pilot.pause()
        # Clear focus so focused is None (not a DataTable)
        app.set_focus(None)
        await pilot.pause()
        result = app._get_active_table_and_index()
        assert result is not None
        assert result[1] == 0


@pytest.mark.asyncio
async def test_save_calls_store() -> None:
    """_save delegates to the PortfolioStore."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    mock_store = MagicMock()
    app = PortfolioApp(
        portfolios=[p], prices={}, forex_rates=USD_RATES, stores=[mock_store]
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._save(0)
        mock_store.save.assert_called_once_with(p)


@pytest.mark.asyncio
async def test_save_conflict_reloads_and_keeps_external_edit(tmp_path) -> None:
    """If the file changed on disk since it was loaded (e.g. a CLI edit while
    the TUI is open), saving must not clobber it: the portfolio is reloaded,
    the in-memory edit dropped, and the user told to repeat it."""
    from stonks_cli.storage import PortfolioStore

    store = PortfolioStore(path=tmp_path / "p.yaml")
    store.save(Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=1.0)]))
    loaded = store.load()
    app = PortfolioApp(
        portfolios=[loaded], prices={}, forex_rates=USD_RATES, stores=[store]
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        # CLI adds cash while the TUI holds the old copy.
        PortfolioStore(path=store.path).save(
            Portfolio(
                positions=[Position(symbol="AAPL", quantity=1, avg_cost=1.0)],
                cash=[CashPosition(currency="EUR", amount=5.0)],
            )
        )
        # TUI edit on the stale copy.
        app.portfolios[0].add_position("NVDA", 1, 1.0)
        app._save_and_refresh(0)
        await pilot.pause()

        err = app.query_one("#error", Static)
        assert err.has_class("visible")
        assert "reloaded" in str(err.render())
        # In-memory state now mirrors the disk, which kept the CLI's edit.
        assert app.portfolios[0].get_cash("EUR") is not None
        assert app.portfolios[0].get_position("NVDA") is None
    on_disk = PortfolioStore(path=store.path).load()
    assert on_disk.get_cash("EUR") is not None
    assert on_disk.get_position("NVDA") is None


@pytest.mark.asyncio
async def test_save_no_store_does_not_raise() -> None:
    """_save with no stores is a no-op."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=USD_RATES)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._save(0)  # must not raise


@pytest.mark.asyncio
@pytest.mark.parametrize("read_only", [False, True])
async def test_read_only_disables_the_edit_keys(
    portfolio: Portfolio, read_only: bool
) -> None:
    app = PortfolioApp(
        portfolios=[portfolio],
        prices={"AAPL": 160.0, "NVDA": 90.0},
        forex_rates=USD_RATES,
        read_only=read_only,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        # The bindings the footer draws.  Reading the footer's own widgets
        # raced its first redraw and found none on slower CI runners.
        footer = {b.binding.action for b in app.screen.active_bindings.values()}
        for key, action in (("a", "add"), ("e", "edit"), ("r", "remove")):
            assert (action in footer) is not read_only
            await pilot.press(key)
            await pilot.pause()
            # A form or confirmation opens only when editing is allowed.
            assert (len(app.screen_stack) > 1) is not read_only
            if len(app.screen_stack) > 1:
                app.pop_screen()
                await pilot.pause()
        # Viewing still works.
        assert {"financials", "chart", "toggle_news", "toggle_columns"} <= footer


@pytest.mark.asyncio
async def test_read_only_save_leaves_the_file_alone() -> None:
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    mock_store = MagicMock()
    app = PortfolioApp(
        portfolios=[p],
        prices={},
        forex_rates=USD_RATES,
        stores=[mock_store],
        read_only=True,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._save(0) is False
        await pilot.pause()
        mock_store.save.assert_not_called()
        assert "Read-only" in str(app.query_one("#error", Static).render())


@pytest.mark.asyncio
async def test_read_only_callbacks_leave_the_portfolio_alone(
    portfolio: Portfolio,
) -> None:
    """A path past the disabled keys changes neither the file nor the view."""
    from stonks_cli.portfolio_table import RowKind

    store = MagicMock()
    app = PortfolioApp(
        portfolios=[portfolio],
        prices={"AAPL": 160.0, "NVDA": 90.0},
        forex_rates=USD_RATES,
        stores=[store],
        read_only=True,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        add = MagicMock()
        aapl = portfolio.get_position("AAPL")
        assert aapl is not None
        with (
            patch.object(app_actions, "remove_selected_item") as remove,
            patch.object(app_actions, "edit_position") as edit_position,
            patch.object(app_actions, "edit_cash") as edit_cash,
            patch.object(app_actions, "edit_watch") as edit_watch,
        ):
            app._handle_remove_confirmation(
                portfolio, 0, RowKind.POSITION, "AAPL", True
            )
            app._handle_add(0, add, MagicMock())
            app._handle_edit_position(portfolio, 0, aapl, MagicMock())
            app._handle_edit_cash(portfolio, 0, MagicMock(), MagicMock())
            app._handle_edit_watch(portfolio, 0, MagicMock(), MagicMock())
        await pilot.pause()

        for mutation in (remove, add, edit_position, edit_cash, edit_watch):
            mutation.assert_not_called()
        store.save.assert_not_called()
        assert app.query_one(DataTable).row_count == 3  # AAPL, NVDA, TOTAL
        assert "Read-only" in str(app.query_one("#error", Static).render())


@pytest.mark.asyncio
async def test_read_only_empty_portfolio_hint() -> None:
    app = PortfolioApp(
        portfolios=[Portfolio()], prices={}, forex_rates=USD_RATES, read_only=True
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        assert str(app.query_one("#status", Static).render()) == "No positions yet."


# ------------------------------------------------------------------
# Modal screen tests
# ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_type_select_screen_equity() -> None:
    """TypeSelectScreen dismisses with 'equity' when equity button is pressed."""
    result = None

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: str | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(TypeSelectScreen(portfolio_name="Test"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        btn = app.screen.query_one("#equity", Button)
        btn.press()
        await pilot.pause()
    assert result == "equity"


@pytest.mark.asyncio
async def test_type_select_screen_cash() -> None:
    """TypeSelectScreen dismisses with 'cash' when cash button is pressed."""
    result = None

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: str | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(TypeSelectScreen(portfolio_name="Test"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        btn = app.screen.query_one("#cash", Button)
        btn.press()
        await pilot.pause()
    assert result == "cash"


@pytest.mark.asyncio
async def test_type_select_screen_cancel() -> None:
    """TypeSelectScreen dismisses with None when cancel is pressed."""
    result = "sentinel"

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: str | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(TypeSelectScreen(portfolio_name="Test"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        btn = app.screen.query_one("#cancel", Button)
        btn.press()
        await pilot.pause()
    assert result is None


@pytest.mark.asyncio
async def test_type_select_screen_escape() -> None:
    """TypeSelectScreen dismisses with None on escape."""
    result = "sentinel"

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: str | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(TypeSelectScreen(), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
    assert result is None


@pytest.mark.asyncio
async def test_equity_form_submit() -> None:
    """EquityFormScreen returns dict with validated fields on submit."""
    result = None

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: dict | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(
                EquityFormScreen(
                    title="Add", symbol="AAPL", qty="10", avg_cost="150.00"
                ),
                on_dismiss,
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
    assert result == {
        "symbol": "AAPL",
        "qty": 10.0,
        "avg_cost": 150.0,
        "currency": "USD",
        "asset_type": None,
        "external_id": None,
    }


@pytest.mark.asyncio
async def test_equity_form_cancel() -> None:
    """EquityFormScreen returns None on cancel."""
    result = "sentinel"

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: dict | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(EquityFormScreen(title="Add"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#cancel", Button).press()
        await pilot.pause()
    assert result is None


@pytest.mark.asyncio
async def test_equity_form_validation_empty_symbol() -> None:
    """EquityFormScreen shows error when symbol is empty."""

    class TestApp(App):
        def on_mount(self) -> None:
            self.push_screen(
                EquityFormScreen(title="Add", symbol="", qty="10", avg_cost="100"),
                lambda _: self.exit(),
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
        err = app.screen.query_one("#error", Label)
        assert "Symbol" in str(err.content)


@pytest.mark.asyncio
async def test_equity_form_validation_bad_qty() -> None:
    """EquityFormScreen shows error for non-integer quantity."""

    class TestApp(App):
        def on_mount(self) -> None:
            self.push_screen(
                EquityFormScreen(title="Add", symbol="AAPL", qty="abc", avg_cost="100"),
                lambda _: self.exit(),
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
        err = app.screen.query_one("#error", Label)
        assert "Quantity" in str(err.content)


@pytest.mark.asyncio
async def test_equity_form_validation_bad_avg_cost() -> None:
    """EquityFormScreen shows error for non-numeric avg cost."""

    class TestApp(App):
        def on_mount(self) -> None:
            self.push_screen(
                EquityFormScreen(title="Add", symbol="AAPL", qty="10", avg_cost="xyz"),
                lambda _: self.exit(),
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
        err = app.screen.query_one("#error", Label)
        assert "cost" in str(err.content).lower()


@pytest.mark.asyncio
async def test_equity_form_escape() -> None:
    """EquityFormScreen returns None on escape."""
    result = "sentinel"

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: dict | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(EquityFormScreen(title="Add"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
    assert result is None


@pytest.mark.asyncio
async def test_cash_form_submit() -> None:
    """CashFormScreen returns dict with validated fields on submit."""
    result = None

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: dict | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(
                CashFormScreen(title="Add", currency="EUR", amount="5000"),
                on_dismiss,
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
    assert result == {"currency": "EUR", "amount": 5000.0}


@pytest.mark.asyncio
async def test_cash_form_cancel() -> None:
    """CashFormScreen returns None on cancel."""
    result = "sentinel"

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: dict | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(CashFormScreen(title="Add"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#cancel", Button).press()
        await pilot.pause()
    assert result is None


@pytest.mark.asyncio
async def test_cash_form_validation_empty_currency() -> None:
    """CashFormScreen shows error when currency is empty."""

    class TestApp(App):
        def on_mount(self) -> None:
            self.push_screen(
                CashFormScreen(title="Add", currency="", amount="100"),
                lambda _: self.exit(),
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
        err = app.screen.query_one("#error", Label)
        assert "Currency" in str(err.content)


@pytest.mark.asyncio
async def test_cash_form_validation_bad_amount() -> None:
    """CashFormScreen shows error for non-numeric amount."""

    class TestApp(App):
        def on_mount(self) -> None:
            self.push_screen(
                CashFormScreen(title="Add", currency="USD", amount="abc"),
                lambda _: self.exit(),
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
        err = app.screen.query_one("#error", Label)
        assert "Amount" in str(err.content)


@pytest.mark.asyncio
async def test_cash_form_escape() -> None:
    """CashFormScreen returns None on escape."""
    result = "sentinel"

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: dict | None) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(CashFormScreen(title="Add"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
    assert result is None


@pytest.mark.asyncio
async def test_confirm_screen_yes() -> None:
    """ConfirmScreen returns True when Remove is pressed."""
    result = None

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: bool) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(ConfirmScreen("Delete?"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#yes", Button).press()
        await pilot.pause()
    assert result is True


@pytest.mark.asyncio
async def test_confirm_screen_no() -> None:
    """ConfirmScreen returns False when Cancel is pressed."""
    result = None

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: bool) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(ConfirmScreen("Delete?"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#no", Button).press()
        await pilot.pause()
    assert result is False


@pytest.mark.asyncio
async def test_confirm_screen_escape() -> None:
    """ConfirmScreen returns False on escape."""
    result = None

    class TestApp(App):
        def on_mount(self) -> None:
            def on_dismiss(value: bool) -> None:
                nonlocal result
                result = value
                self.exit()

            self.push_screen(ConfirmScreen("Delete?"), on_dismiss)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
    assert result is False


# ------------------------------------------------------------------
# Action integration tests (add / edit / remove)
# ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_action_add_equity_new_position() -> None:
    """Pressing 'a' -> equity -> filling form adds a new position."""
    p = Portfolio(
        name="Test",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    mock_store = MagicMock()
    app = PortfolioApp(
        portfolios=[p], prices=prices, forex_rates=USD_RATES, stores=[mock_store]
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        # Trigger add action
        await pilot.press("a")
        await pilot.pause()

        # Type selector visible -- press equity
        app.screen.query_one("#equity", Button).press()
        await pilot.pause()

        # Fill the equity form
        symbol_input = app.screen.query_one("#symbol", Input)
        symbol_input.value = "NVDA"
        app.screen.query_one("#qty", Input).value = "5"
        app.screen.query_one("#avg_cost", Input).value = "800.00"
        app.screen.query_one("#currency", Input).value = "USD"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

    assert p.get_position("NVDA") is not None
    assert p.get_position("NVDA").quantity == 5
    mock_store.save.assert_called()


@pytest.mark.asyncio
async def test_action_add_equity_existing_position_weighted_avg() -> None:
    """Adding shares to an existing position computes weighted avg cost."""
    p = Portfolio(
        name="Test",
        positions=[
            Position(symbol="AAPL", quantity=10, avg_cost=100.0, currency="EUR")
        ],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        app.screen.query_one("#equity", Button).press()
        await pilot.pause()

        app.screen.query_one("#symbol", Input).value = "AAPL"
        app.screen.query_one("#qty", Input).value = "10"
        app.screen.query_one("#avg_cost", Input).value = "200.00"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

    pos = p.get_position("AAPL")
    assert pos is not None
    assert pos.quantity == 20
    assert pos.avg_cost == pytest.approx(150.0)
    # Currency must NOT be overwritten to USD
    assert pos.currency == "EUR"


@pytest.mark.asyncio
async def test_action_add_cash() -> None:
    """Pressing 'a' -> cash -> filling form adds a cash position."""
    p = Portfolio(
        name="Test", positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)]
    )
    prices = {"AAPL": 100.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        app.screen.query_one("#cash", Button).press()
        await pilot.pause()

        app.screen.query_one("#currency", Input).value = "EUR"
        app.screen.query_one("#amount", Input).value = "5000"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

    assert p.get_cash("EUR") is not None
    assert p.get_cash("EUR").amount == pytest.approx(5000.0)


@pytest.mark.asyncio
async def test_action_edit_equity() -> None:
    """Pressing 'e' on an equity row opens pre-filled form and applies changes."""
    p = Portfolio(
        name="Test",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        # Form should be pre-filled; update qty
        app.screen.query_one("#qty", Input).value = "20"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

    assert p.positions[0].quantity == 20


@pytest.mark.asyncio
async def test_action_edit_cash() -> None:
    """Pressing 'e' on a cash row opens pre-filled form and applies changes."""
    p = Portfolio(
        name="Test",
        positions=[],
        cash=[CashPosition(currency="EUR", amount=1000.0)],
    )
    forex_rates = {"USD": {"USD": 1.0, "EUR": 1.1}}
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=forex_rates)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        app.screen.query_one("#amount", Input).value = "2000"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

    assert p.get_cash("EUR") is not None
    assert p.get_cash("EUR").amount == pytest.approx(2000.0)


@pytest.mark.asyncio
async def test_action_remove_equity() -> None:
    """Pressing 'r' then confirming removes the equity position."""
    p = Portfolio(
        name="Test",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    mock_store = MagicMock()
    app = PortfolioApp(
        portfolios=[p], prices=prices, forex_rates=USD_RATES, stores=[mock_store]
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("r")
        await pilot.pause()

        # Confirm removal
        app.screen.query_one("#yes", Button).press()
        await pilot.pause()

    assert len(p.positions) == 0
    mock_store.save.assert_called()


@pytest.mark.asyncio
async def test_action_remove_cancel() -> None:
    """Pressing 'r' then cancelling preserves the position."""
    p = Portfolio(
        name="Test",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("r")
        await pilot.pause()

        # Cancel removal
        app.screen.query_one("#no", Button).press()
        await pilot.pause()

    assert len(p.positions) == 1


@pytest.mark.asyncio
async def test_action_remove_cash() -> None:
    """Pressing 'r' on a cash row and confirming removes it."""
    p = Portfolio(
        name="Test",
        positions=[],
        cash=[CashPosition(currency="EUR", amount=1000.0)],
    )
    forex_rates = {"USD": {"USD": 1.0, "EUR": 1.1}}
    mock_store = MagicMock()
    app = PortfolioApp(
        portfolios=[p], prices={}, forex_rates=forex_rates, stores=[mock_store]
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("r")
        await pilot.pause()

        app.screen.query_one("#yes", Button).press()
        await pilot.pause()

    assert len(p.cash) == 0
    mock_store.save.assert_called()


@pytest.mark.asyncio
async def test_bindings_include_tab() -> None:
    """Tab binding is declared with show=True so it appears in the footer."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=USD_RATES)
    tab_binding = None
    for b in app.BINDINGS:
        if isinstance(b, Binding) and b.key == "tab":
            tab_binding = b
            break
    assert tab_binding is not None
    assert tab_binding.show is True


@pytest.mark.asyncio
async def test_equity_form_validation_zero_qty() -> None:
    """EquityFormScreen rejects qty <= 0."""

    class TestApp(App):
        def on_mount(self) -> None:
            self.push_screen(
                EquityFormScreen(title="Add", symbol="AAPL", qty="0", avg_cost="100"),
                lambda _: None,
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
        err = app.screen.query_one("#error", Label)
        assert "Quantity" in str(err.content)


@pytest.mark.asyncio
async def test_equity_form_validation_zero_avg_cost() -> None:
    """EquityFormScreen rejects avg_cost <= 0."""

    class TestApp(App):
        def on_mount(self) -> None:
            self.push_screen(
                EquityFormScreen(title="Add", symbol="AAPL", qty="10", avg_cost="0"),
                lambda _: None,
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
        err = app.screen.query_one("#error", Label)
        assert "cost" in str(err.content).lower()


@pytest.mark.asyncio
async def test_cash_form_validation_zero_amount() -> None:
    """CashFormScreen rejects amount <= 0."""

    class TestApp(App):
        def on_mount(self) -> None:
            self.push_screen(
                CashFormScreen(title="Add", currency="USD", amount="0"),
                lambda _: None,
            )

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()
        err = app.screen.query_one("#error", Label)
        assert "Amount" in str(err.content)


@pytest.mark.asyncio
async def test_get_active_table_returns_none_when_no_tables() -> None:
    """_get_active_table_and_index returns None when all widgets are gone."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "query_one", side_effect=NoMatches):
            with patch.object(
                type(app), "focused", new_callable=lambda: property(lambda self: None)
            ):
                assert app._get_active_table_and_index() is None


@pytest.mark.asyncio
async def test_action_add_cancel_type_select() -> None:
    """Pressing 'a' then cancelling the type selector does nothing."""
    p = Portfolio(
        name="Test",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()

        # Cancel the type selector
        app.screen.query_one("#cancel", Button).press()
        await pilot.pause()

    # Portfolio unchanged
    assert len(p.positions) == 1
    assert p.get_position("AAPL") is not None


@pytest.mark.asyncio
async def test_action_add_equity_cancel_form() -> None:
    """Pressing 'a' -> equity -> cancel does nothing."""
    p = Portfolio(
        name="Test",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        app.screen.query_one("#equity", Button).press()
        await pilot.pause()

        # Cancel the form
        app.screen.query_one("#cancel", Button).press()
        await pilot.pause()

    assert len(p.positions) == 1


@pytest.mark.asyncio
async def test_action_add_cash_cancel_form() -> None:
    """Pressing 'a' -> cash -> cancel does nothing."""
    p = Portfolio(
        name="Test",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        app.screen.query_one("#cash", Button).press()
        await pilot.pause()

        # Cancel the form
        app.screen.query_one("#cancel", Button).press()
        await pilot.pause()

    assert len(p.cash) == 0


@pytest.mark.asyncio
async def test_action_edit_equity_cancel() -> None:
    """Pressing 'e' then cancelling preserves the position."""
    p = Portfolio(
        name="Test",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        app.screen.query_one("#cancel", Button).press()
        await pilot.pause()

    assert p.positions[0].quantity == 10


@pytest.mark.asyncio
async def test_action_edit_cash_cancel() -> None:
    """Pressing 'e' on cash row then cancelling preserves the cash position."""
    p = Portfolio(
        name="Test",
        positions=[],
        cash=[CashPosition(currency="EUR", amount=1000.0)],
    )
    forex_rates = {"USD": {"USD": 1.0, "EUR": 1.1}}
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=forex_rates)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        app.screen.query_one("#cancel", Button).press()
        await pilot.pause()

    assert p.cash[0].amount == pytest.approx(1000.0)


@pytest.mark.asyncio
async def test_action_edit_equity_rename_symbol() -> None:
    """Editing a position to a new unused symbol renames it."""
    p = Portfolio(
        name="Test",
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        app.screen.query_one("#symbol", Input).value = "MSFT"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

    assert p.positions[0].symbol == "MSFT"
    assert p.get_position("AAPL") is None


@pytest.mark.asyncio
async def test_action_edit_equity_rename_to_existing_blocked() -> None:
    """Editing a position symbol to one that already exists is a no-op."""
    p = Portfolio(
        name="Test",
        positions=[
            Position(symbol="AAPL", quantity=10, avg_cost=150.0),
            Position(symbol="NVDA", quantity=5, avg_cost=800.0),
        ],
    )
    prices = {"AAPL": 160.0, "NVDA": 850.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        # Try to rename AAPL -> NVDA (already exists)
        app.screen.query_one("#symbol", Input).value = "NVDA"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

        # AAPL should still exist unchanged
        assert p.positions[0].symbol == "AAPL"
        assert p.positions[0].quantity == 10
        assert len(p.positions) == 2
        # Error bar should be visible with an informative message
        err = app.query_one("#error", Static)
        assert err.has_class("visible")
        assert "NVDA" in str(err.render())


@pytest.mark.asyncio
async def test_action_edit_cash_currency_conflict_blocked() -> None:
    """Editing cash to an existing currency shows an error; both positions stay."""
    p = Portfolio(
        name="Test",
        positions=[],
        cash=[
            CashPosition(currency="EUR", amount=1000.0),
            CashPosition(currency="USD", amount=500.0),
        ],
    )
    forex_rates = {"USD": {"USD": 1.0, "EUR": 1.1}}
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=forex_rates)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        # Cursor should be on EUR (first row)
        await pilot.press("e")
        await pilot.pause()

        # Attempt to change currency from EUR to USD (which already exists)
        app.screen.query_one("#currency", Input).value = "USD"
        app.screen.query_one("#amount", Input).value = "1000"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

        # Both positions must remain unchanged
        eur = p.get_cash("EUR")
        assert eur is not None
        assert eur.amount == pytest.approx(1000.0)
        usd = p.get_cash("USD")
        assert usd is not None
        assert usd.amount == pytest.approx(500.0)
        # Error bar must be visible with an informative message
        err = app.query_one("#error", Static)
        assert err.has_class("visible")
        assert "USD" in str(err.render())


# ---------------------------------------------------------------------------
# Watchlist
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_watchlist_rows_appear_in_table() -> None:
    """Watchlist items appear as rows in the table."""
    portfolio = Portfolio(
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
        watchlist=[WatchlistItem("TSLA"), WatchlistItem("NVDA")],
    )
    prices = {"AAPL": 160.0, "TSLA": 250.0, "NVDA": 130.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        # 1 equity + 2 watchlist + TOTAL = 4 rows
        assert table.row_count == 4


@pytest.mark.asyncio
async def test_watchlist_rows_have_dim_style() -> None:
    """Watchlist rows render with dim style."""
    portfolio = Portfolio(
        watchlist=[WatchlistItem("TSLA")],
    )
    prices = {"TSLA": 250.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        symbol_cell = table.get_cell_at((0, 0))
        assert "dim" in symbol_cell.style


@pytest.mark.asyncio
async def test_watchlist_rows_show_dashes_for_qty_and_cost() -> None:
    """Watchlist rows show '--' for Qty and Avg Cost columns."""
    portfolio = Portfolio(
        watchlist=[WatchlistItem("TSLA")],
    )
    prices = {"TSLA": 250.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert str(table.get_cell_at((0, 2))) == "--"  # Qty
        assert str(table.get_cell_at((0, 3))) == "--"  # Avg Cost
        assert str(table.get_cell_at((0, _COL_MKT))) == "--"  # Mkt Value
        assert str(table.get_cell_at((0, _COL_PNL))) == "--"  # P&L


@pytest.mark.asyncio
async def test_watchlist_excluded_from_total() -> None:
    """Watchlist items are not included in the portfolio total."""
    portfolio = Portfolio(
        positions=[Position(symbol="AAPL", quantity=100, avg_cost=150.0)],
        watchlist=[WatchlistItem("TSLA")],
    )
    # AAPL: 100 * 160 = 16000
    prices = {"AAPL": 160.0, "TSLA": 250.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        mkt = _total_cell(app.query_one(DataTable), _COL_MKT)
        # Total should be 16,000 (AAPL only), not including TSLA
        assert "16,000.00" in mkt


@pytest.mark.asyncio
async def test_add_watch_item_via_hotkey() -> None:
    """Pressing 'a' then selecting Watch adds a watchlist item."""
    p = Portfolio(
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()

        # Click "Watch" button in type selector
        app.screen.query_one("#watch", Button).press()
        await pilot.pause()

        # Fill in the symbol
        app.screen.query_one("#symbol", Input).value = "TSLA"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

    assert len(p.watchlist) == 1
    assert p.watchlist[0].symbol == "TSLA"


@pytest.mark.asyncio
async def test_edit_watch_item_via_hotkey() -> None:
    """Pressing 'e' on a watchlist row opens the watch form with one input."""
    p = Portfolio(
        watchlist=[WatchlistItem("TSLA")],
    )
    prices = {"TSLA": 250.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        # Should be a WatchFormScreen with only a symbol input
        screen = app.screen
        assert isinstance(screen, WatchFormScreen)
        screen.query_one("#symbol", Input).value = "NVDA"
        screen.query_one("#ok", Button).press()
        await pilot.pause()

    assert len(p.watchlist) == 1
    assert p.watchlist[0].symbol == "NVDA"


@pytest.mark.asyncio
async def test_remove_watch_item_via_hotkey() -> None:
    """Pressing 'r' on a watchlist row removes it after confirmation."""
    p = Portfolio(
        watchlist=[WatchlistItem("TSLA")],
    )
    prices = {"TSLA": 250.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("r")
        await pilot.pause()

        # Confirm removal
        app.screen.query_one("#yes", Button).press()
        await pilot.pause()

    assert len(p.watchlist) == 0


@pytest.mark.asyncio
async def test_type_selector_shows_watch_option() -> None:
    """The type selector includes a Watch button."""
    p = Portfolio(
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()

        buttons = [b.id for b in app.screen.query(Button)]
        assert "watch" in buttons


# ---------------------------------------------------------------------------
# Error bar
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_error_bar_hidden_on_startup() -> None:
    """The #error widget starts hidden."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)])
    app = PortfolioApp(portfolios=[p], prices={"AAPL": 160.0}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        err = app.query_one("#error", Static)
        assert not err.has_class("visible")


@pytest.mark.asyncio
async def test_error_bar_shown_on_duplicate_watchlist_add() -> None:
    """Adding a duplicate watchlist symbol shows an error in the #error bar."""
    p = Portfolio(watchlist=[WatchlistItem("TSLA")])
    app = PortfolioApp(portfolios=[p], prices={"TSLA": 250.0}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        app.screen.query_one("#watch", Button).press()
        await pilot.pause()

        # Submit the same symbol again
        app.screen.query_one("#symbol", Input).value = "TSLA"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

        assert len(p.watchlist) == 1
        err = app.query_one("#error", Static)
        assert err.has_class("visible")
        assert "TSLA" in str(err.render())


@pytest.mark.asyncio
async def test_error_bar_shown_on_duplicate_watchlist_edit() -> None:
    """Renaming a watchlist item to an existing symbol shows an error."""
    p = Portfolio(watchlist=[WatchlistItem("TSLA"), WatchlistItem("META")])
    app = PortfolioApp(
        portfolios=[p],
        prices={"TSLA": 250.0, "META": 500.0},
        forex_rates=USD_RATES,
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        app.screen.query_one("#symbol", Input).value = "META"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

        assert p.watchlist[0].symbol == "TSLA"
        err = app.query_one("#error", Static)
        assert err.has_class("visible")
        assert "META" in str(err.render())


@pytest.mark.asyncio
async def test_error_bar_cleared_on_successful_edit() -> None:
    """A successful edit clears a previously shown error."""
    p = Portfolio(
        positions=[
            Position(symbol="AAPL", quantity=10, avg_cost=150.0),
            Position(symbol="NVDA", quantity=5, avg_cost=800.0),
        ]
    )
    prices = {"AAPL": 160.0, "NVDA": 850.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        # First edit: trigger an error (rename AAPL -> NVDA)
        await pilot.press("e")
        await pilot.pause()
        app.screen.query_one("#symbol", Input).value = "NVDA"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

        err = app.query_one("#error", Static)
        assert err.has_class("visible")

        # Second edit: valid rename clears the error
        await pilot.press("e")
        await pilot.pause()
        app.screen.query_one("#symbol", Input).value = "MSFT"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

        err = app.query_one("#error", Static)
        assert not err.has_class("visible")


# ---------------------------------------------------------------------------
# Daily Change
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_closed_session_shows_cls_and_no_daily_chg() -> None:
    """Tickers with session 'closed' show CLS suffix and '--' daily change."""
    portfolio = Portfolio(
        positions=[Position(symbol="UI", quantity=5, avg_cost=500.0)],
    )
    prices = {"UI": 760.0}
    prev_closes = {"UI": 760.0}
    app = PortfolioApp(
        portfolios=[portfolio],
        prices=prices,
        forex_rates=USD_RATES,
        prev_closes=prev_closes,
        sessions={"UI": "closed"},
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        price_cell = str(table.get_cell_at((0, _COLS.index("Last Price"))))
        assert "CLS" in price_cell
        assert "760.00" in price_cell
        assert str(table.get_cell_at((0, _COL_CHG))) == "--"
        assert str(table.get_cell_at((0, _COL_CHG_PCT))) == "--"


@pytest.mark.asyncio
async def test_daily_chg_zero_is_green(portfolio: Portfolio) -> None:
    """Daily change cell is green and shows +0.00% for an unchanged price."""
    prices = {"AAPL": 150.0, "NVDA": 90.0}
    prev_closes = {"AAPL": 150.0, "NVDA": 85.0}
    app = PortfolioApp(
        portfolios=[portfolio],
        prices=prices,
        forex_rates=USD_RATES,
        prev_closes=prev_closes,
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        chg_cell = table.get_cell_at((0, _COL_CHG_PCT))
        assert "green" in chg_cell.style
        assert str(chg_cell) == "+0.00%"


@pytest.mark.asyncio
async def test_daily_chg_positive_shown_green(portfolio: Portfolio) -> None:
    """Daily change cell is green for a positive percentage."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    prev_closes = {"AAPL": 150.0, "NVDA": 85.0}
    app = PortfolioApp(
        portfolios=[portfolio],
        prices=prices,
        forex_rates=USD_RATES,
        prev_closes=prev_closes,
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        chg_cell = table.get_cell_at((0, _COL_CHG_PCT))
        assert "green" in chg_cell.style
        assert "+" in str(chg_cell)
        assert "%" in str(chg_cell)


@pytest.mark.asyncio
async def test_daily_chg_negative_shown_red(portfolio: Portfolio) -> None:
    """Daily change cell is red for a negative percentage."""
    prices = {"AAPL": 140.0, "NVDA": 90.0}
    prev_closes = {"AAPL": 150.0, "NVDA": 100.0}
    app = PortfolioApp(
        portfolios=[portfolio],
        prices=prices,
        forex_rates=USD_RATES,
        prev_closes=prev_closes,
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        chg_cell = table.get_cell_at((0, _COL_CHG_PCT))
        assert "red" in chg_cell.style
        assert "-" in str(chg_cell)


@pytest.mark.asyncio
async def test_daily_chg_missing_prev_close_shows_dash() -> None:
    """Daily change shows '--' when previous close is unavailable."""
    portfolio = Portfolio(
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(
        portfolios=[portfolio], prices=prices, forex_rates=USD_RATES, prev_closes={}
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert str(table.get_cell_at((0, _COL_CHG))) == "--"


@pytest.mark.asyncio
async def test_daily_chg_watchlist_dim_style() -> None:
    """Watchlist daily change cell uses dim style."""
    portfolio = Portfolio(watchlist=[WatchlistItem("TSLA")])
    prices = {"TSLA": 260.0}
    prev_closes = {"TSLA": 250.0}
    app = PortfolioApp(
        portfolios=[portfolio],
        prices=prices,
        forex_rates=USD_RATES,
        prev_closes=prev_closes,
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        chg_cell = table.get_cell_at((0, _COL_CHG_PCT))
        assert "dim" in chg_cell.style
        assert "%" in str(chg_cell)


# ---------------------------------------------------------------------------
# Coverage gap tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_row_meta_empty_table_returns_none() -> None:
    """get_row_meta returns None when the DataTable has no rows (IndexError path)."""
    p = Portfolio()  # empty portfolio -> no rows
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        widget = app.query_one(PortfolioTableWidget)
        assert widget.get_row_meta() is None


@pytest.mark.asyncio
async def test_row_selected_unknown_key_does_not_post_message(
    portfolio: Portfolio,
) -> None:
    """on_data_table_row_selected does nothing when row key has no metadata."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        widget = app.query_one(PortfolioTableWidget)
        # Simulate a RowSelected event for a key not in _row_meta
        mock_event = MagicMock()
        mock_event.row_key.value = "nonexistent"
        widget.on_data_table_row_selected(mock_event)
        # App should still be running normally; no crash


@pytest.mark.asyncio
async def test_repaint_without_portfolio_returns_early() -> None:
    """PortfolioTableWidget._repaint is a no-op before refresh_data is called."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        widget = app.query_one(PortfolioTableWidget)
        widget._portfolio = None
        widget._repaint()  # must not raise


@pytest.mark.asyncio
async def test_table_to_portfolio_index_invalid_id_returns_zero() -> None:
    """_table_to_portfolio_index falls back to 0 when the table id suffix is not an int."""  # noqa: E501
    p1 = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    p2 = Portfolio(positions=[Position(symbol="NVDA", quantity=1, avg_cost=100.0)])
    app = PortfolioApp(
        portfolios=[p1, p2],
        prices={"AAPL": 100.0, "NVDA": 100.0},
        forex_rates=USD_RATES,
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        bad_table = MagicMock()
        bad_table.id = "table-xyz"  # not a valid integer suffix
        assert app._table_to_portfolio_index(bad_table) == 0
        # Also cover the branch where id doesn't start with "table-" at all
        other_table = MagicMock()
        other_table.id = "something-else"
        assert app._table_to_portfolio_index(other_table) == 0


@pytest.mark.asyncio
async def test_show_error_no_widget_is_silent(portfolio: Portfolio) -> None:
    """_show_error is a no-op when the #error widget is not found."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "query_one", side_effect=NoMatches):
            app._show_error("some error")  # must not raise


@pytest.mark.asyncio
async def test_call_from_thread_reraises_non_shutdown_error(
    portfolio: Portfolio,
) -> None:
    """_call_from_thread_if_running re-raises RuntimeErrors not from shutdown."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()

        def _raise(*_a, **_kw):
            raise RuntimeError("unexpected internal error")

        app.call_from_thread = _raise
        with pytest.raises(RuntimeError, match="unexpected internal error"):
            app._call_from_thread_if_running(lambda: None)


@pytest.mark.asyncio
async def test_handle_add_equity_mutation_error_shows_error_bar(
    portfolio: Portfolio,
) -> None:
    """_handle_add_equity shows the error bar when add_equity returns an error."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        result = {
            "symbol": "AAPL",
            "qty": 10.0,
            "avg_cost": 100.0,
            "currency": "USD",
            "asset_type": None,
            "external_id": None,
        }
        with patch("stonks_cli.app_actions.add_equity", return_value="bad input"):
            app._handle_add(0, app_actions.add_equity, result)
        await pilot.pause()
        err = app.query_one("#error", Static)
        assert err.has_class("visible")


@pytest.mark.asyncio
async def test_handle_add_cash_mutation_error_shows_error_bar(
    portfolio: Portfolio,
) -> None:
    """_handle_add_cash shows the error bar when add_cash returns an error."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch("stonks_cli.app_actions.add_cash", return_value="bad cash"):
            app._handle_add(
                0, app_actions.add_cash, {"currency": "EUR", "amount": 100.0}
            )
        await pilot.pause()
        err = app.query_one("#error", Static)
        assert err.has_class("visible")


@pytest.mark.asyncio
async def test_handle_add_watch_duplicate_shows_error_bar() -> None:
    """Adding a duplicate watchlist item shows the error bar."""
    p = Portfolio(
        positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)],
        watchlist=[WatchlistItem("TSLA")],
    )
    prices = {"AAPL": 160.0}
    app = PortfolioApp(portfolios=[p], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        app.screen.query_one("#watch", Button).press()
        await pilot.pause()

        app.screen.query_one("#symbol", Input).value = "TSLA"
        app.screen.query_one("#ok", Button).press()
        await pilot.pause()

        err = app.query_one("#error", Static)
        assert err.has_class("visible")
        assert "TSLA" in str(err.render())


@pytest.mark.asyncio
async def test_handle_edit_watch_cancel_preserves_item() -> None:
    """Cancelling the watchlist edit form leaves the item unchanged (result=None path)."""  # noqa: E501
    p = Portfolio(watchlist=[WatchlistItem("TSLA")])
    app = PortfolioApp(portfolios=[p], prices={"TSLA": 250.0}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()
        app.screen.query_one("#cancel", Button).press()
        await pilot.pause()

    assert p.watchlist[0].symbol == "TSLA"


@pytest.mark.asyncio
async def test_get_active_selection_no_table_returns_none(
    portfolio: Portfolio,
) -> None:
    """_get_active_selection returns None when there is no active table."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "_get_active_table_and_index", return_value=None):
            assert app._get_active_selection() is None


@pytest.mark.asyncio
async def test_get_active_selection_no_meta_returns_none(
    portfolio: Portfolio,
) -> None:
    """_get_active_selection returns None when the table has no cursor metadata."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "_get_row_meta", return_value=None):
            assert app._get_active_selection() is None


@pytest.mark.asyncio
async def test_action_add_no_table_is_noop(portfolio: Portfolio) -> None:
    """action_add does nothing when there is no active table."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "_get_active_table_and_index", return_value=None):
            app.action_add()  # must not raise or push a screen


@pytest.mark.asyncio
async def test_action_edit_no_selection_is_noop(portfolio: Portfolio) -> None:
    """action_edit does nothing when there is no active selection."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "_get_active_selection", return_value=None):
            app.action_edit()  # must not raise


@pytest.mark.asyncio
async def test_action_remove_no_selection_is_noop(portfolio: Portfolio) -> None:
    """action_remove does nothing when there is no active selection."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "_get_active_selection", return_value=None):
            app.action_remove()  # must not raise


@pytest.mark.asyncio
async def test_dispatch_edit_watch_not_found_is_noop() -> None:
    """_dispatch_edit_watch does nothing when the symbol is not in the watchlist."""
    p = Portfolio(watchlist=[WatchlistItem("TSLA")])
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        # "NVDA" is not in the watchlist; should log a warning and return
        app._dispatch_edit_watch(p, 0, "Test", "NVDA")  # must not raise


@pytest.mark.asyncio
async def test_dispatch_edit_position_not_found_is_noop() -> None:
    """_dispatch_edit_position does nothing when the symbol is not in positions."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=10, avg_cost=150.0)])
    app = PortfolioApp(portfolios=[p], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        app._dispatch_edit_position(p, 0, "Test", "NVDA")  # must not raise


@pytest.mark.asyncio
async def test_action_view_logs_opens_screen(portfolio: Portfolio) -> None:
    """Pressing 'l' pushes the log viewer screen."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        with patch.object(app, "push_screen") as mock_push:
            app.action_view_logs()
        mock_push.assert_called_once()


@pytest.mark.asyncio
async def test_get_row_meta_unrelated_table_returns_none(
    portfolio: Portfolio,
) -> None:
    """_get_row_meta returns None when the table is not owned by any widget."""
    prices = {"AAPL": 160.0, "NVDA": 90.0}
    app = PortfolioApp(portfolios=[portfolio], prices=prices, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        unrelated = DataTable()
        assert app._get_row_meta(unrelated) is None


@pytest.mark.asyncio
async def test_refresh_prices_skipped_when_lock_held(portfolio: Portfolio) -> None:
    """_refresh_prices is a no-op when the refresh lock is already held."""
    snap = MarketSnapshot.from_maps(prices={"AAPL": 160.0}, forex_rates=USD_RATES)

    with patch("stonks_cli.app.build_market_snapshot", return_value=snap) as mock_bms:
        app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

        async with app.run_test() as pilot:
            await pilot.pause()
            app._refresh_lock.acquire()
            try:
                _REAL_REFRESH_PRICES.__wrapped__(app)
            finally:
                app._refresh_lock.release()

    mock_bms.assert_not_called()


@pytest.mark.asyncio
async def test_refresh_news_skipped_while_previous_refresh_runs(
    portfolio: Portfolio,
) -> None:
    """News refreshes share one thread pool, so a refresh that overlaps a
    slow one must be skipped instead of queueing behind it."""
    with patch("stonks_cli.app.NewsFetcher") as mock_fetcher:
        app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

        async with app.run_test() as pilot:
            await pilot.pause()
            app._news_refresh_lock.acquire()
            try:
                _REAL_REFRESH_NEWS.__wrapped__(app)
            finally:
                app._news_refresh_lock.release()

    mock_fetcher.return_value.fetch_for_symbols.assert_not_called()


@pytest.mark.asyncio
async def test_refresh_news_releases_lock_after_failure(portfolio: Portfolio) -> None:
    with patch("stonks_cli.app.NewsFetcher") as mock_fetcher:
        mock_fetcher.return_value.fetch_for_symbols.side_effect = RuntimeError("x")
        app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

        async with app.run_test() as pilot:
            await pilot.pause()
            with patch.object(app, "_call_from_thread_if_running") as post:
                _REAL_REFRESH_NEWS.__wrapped__(app)
            assert not app._news_refresh_lock.locked()
            post.assert_called_once()

    mock_fetcher.return_value.fetch_for_symbols.assert_called_once()


@pytest.mark.asyncio
async def test_action_add_watch_cancel_form_is_noop() -> None:
    """Pressing 'a' -> watch -> cancel does nothing (_handle_add_watch result=None)."""
    p = Portfolio(positions=[Position(symbol="AAPL", quantity=1, avg_cost=100.0)])
    app = PortfolioApp(portfolios=[p], prices={"AAPL": 100.0}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        app.screen.query_one("#watch", Button).press()
        await pilot.pause()

        app.screen.query_one("#cancel", Button).press()
        await pilot.pause()

    assert len(p.watchlist) == 0


@pytest.mark.asyncio
async def test_dispatch_edit_cash_not_found_is_noop() -> None:
    """_dispatch_edit_cash does nothing when the currency is not in the portfolio."""
    p = Portfolio(cash=[CashPosition(currency="EUR", amount=1000.0)])
    app = PortfolioApp(
        portfolios=[p],
        prices={},
        forex_rates={"USD": {"USD": 1.0, "EUR": 1.1}},
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        app._dispatch_edit_cash(
            p, 0, "Test", "JPY"
        )  # JPY not in portfolio; must not raise


@pytest.mark.asyncio
async def test_c_no_longer_opens_a_screen(portfolio: Portfolio) -> None:
    """The AI chat was removed; its old key must not open anything."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)

    async with app.run_test() as pilot:
        await pilot.pause()
        app.query_one(DataTable).focus()
        await pilot.press("c")
        await pilot.pause()
        assert app.screen is app.screen_stack[0]


def _static_content(widget: Static) -> str:
    """Return the plain-text content currently displayed by a Static widget.

    Uses the public ``render()`` API rather than poking the
    name-mangled ``_Static__content`` attribute so the helper survives
    Textual internal renames.
    """
    return str(widget.render())


async def _combined_total(app: PortfolioApp, pilot, attempts: int = 50) -> Static:
    """Return the footer's aggregate-total Static once it is mounted.

    ``Footer`` recomposes itself after its bindings settle, which removes
    and re-mounts its children asynchronously.  On slow runners (Windows CI)
    a single ``pilot.pause()`` can land in the gap between removal and
    re-mount, so the label is briefly missing (``NoMatches``) or present
    twice (``TooManyMatches``).  Keep yielding to the event loop until
    exactly one instance exists.
    """
    footer = app.query_one(FooterWithTotal)
    for _ in range(attempts):
        try:
            return footer.query_one(f".{FooterWithTotal._TOTAL_CLASS}", Static)
        except (NoMatches, TooManyMatches):
            await pilot.pause()
    raise AssertionError("combined-total label never settled in the footer")


@pytest.mark.asyncio
async def test_combined_total_widget_hidden_in_single_portfolio_mode(
    portfolio: Portfolio,
) -> None:
    """The aggregate label is always mounted (so the footer layout stays
    stable across single-/multi-portfolio modes) but is hidden via the
    ``-hidden`` class when only one portfolio is loaded -- otherwise it
    would just duplicate the per-portfolio Total row."""
    app = PortfolioApp(portfolios=[portfolio], prices={}, forex_rates=USD_RATES)
    async with app.run_test() as pilot:
        await pilot.pause()
        widget = await _combined_total(app, pilot)
        assert "-hidden" in widget.classes

    multi = PortfolioApp(
        portfolios=[portfolio, Portfolio(name="Second")],
        prices={},
        forex_rates=USD_RATES,
    )
    async with multi.run_test() as pilot:
        await pilot.pause()
        widget = await _combined_total(multi, pilot)
        assert "-hidden" not in widget.classes


@pytest.mark.asyncio
async def test_combined_total_widget_renders_value(portfolio: Portfolio) -> None:
    """When prices and forex rates are available, the aggregate footer
    must display the summed value across all portfolios in the first
    portfolio's base currency."""
    second = Portfolio(
        name="Second",
        positions=[Position(symbol="MSFT", quantity=10, avg_cost=200.0)],
    )
    app = PortfolioApp(
        portfolios=[portfolio, second],
        prices={"AAPL": 200.0, "NVDA": 150.0, "MSFT": 300.0},
        forex_rates=USD_RATES,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        widget = await _combined_total(app, pilot)
        text = _static_content(widget)
        # portfolio fixture: AAPL 100 @ 200 + NVDA 200 @ 150 = 50_000;
        # second: MSFT 10 @ 300 = 3_000; total 53_000
        assert "Total (USD)" in text
        assert "53,000.00" in text


@pytest.mark.asyncio
async def test_combined_total_widget_renders_na_on_missing_price(
    portfolio: Portfolio,
) -> None:
    """When any price is missing the aggregate must render ``N/A`` rather
    than a misleading partial sum."""
    second = Portfolio(
        name="Second",
        positions=[Position(symbol="MISSING", quantity=10, avg_cost=200.0)],
    )
    app = PortfolioApp(
        portfolios=[portfolio, second],
        prices={"AAPL": 200.0, "NVDA": 150.0},  # MISSING absent
        forex_rates=USD_RATES,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        widget = await _combined_total(app, pilot)
        text = _static_content(widget)
        assert "N/A" in text


@pytest.mark.asyncio
async def test_news_headline_with_brackets_is_not_parsed_as_markup() -> None:
    """A headline like "[Update] Apple beats" must keep its bracketed word;
    rendering it as markup silently dropped "[Update]"."""
    from stonks_cli.widgets import NewsItemRow

    item = NewsItem(
        headline="[Update] Apple beats [/] estimates",
        source="Re[u]ters",
        published_at="10:00",
        url="https://example.com",
    )

    class TestApp(App):
        def compose(self):
            yield NewsItemRow(item, 0)

    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        texts = [str(w.render()) for w in app.query(".news-headline, .news-meta")]
    assert "[Update] Apple beats [/] estimates" in texts
    assert " (Re[u]ters)" in texts


class TestOpenUrlSuppressesBrowserStdio:
    """``PortfolioApp.open_url`` must mute the child browser's stdio so that
    GL / GPU / D-Bus warnings logged by the browser don't bleed into the
    controlling terminal and corrupt the TUI render.
    """

    @patch.object(PortfolioApp, "run_worker")
    @patch("stonks_cli.app.sys")
    @patch("stonks_cli.app.subprocess.Popen")
    def test_linux_launches_xdg_open_with_devnull(
        self, mock_popen, mock_sys, _mock_worker
    ):
        mock_sys.platform = "linux"
        app = PortfolioApp(portfolios=[], prices={}, forex_rates=USD_RATES)
        app.open_url("https://example.com/article")

        mock_popen.assert_called_once()
        args, kwargs = mock_popen.call_args
        assert args[0] == ["xdg-open", "https://example.com/article"]
        # The whole point of the override: stdio must be silenced.
        import subprocess as _sp

        assert kwargs["stdin"] == _sp.DEVNULL
        assert kwargs["stdout"] == _sp.DEVNULL
        assert kwargs["stderr"] == _sp.DEVNULL
        assert kwargs["start_new_session"] is True

    @patch.object(PortfolioApp, "run_worker")
    @patch("stonks_cli.app.sys")
    @patch("stonks_cli.app.subprocess.Popen")
    def test_macos_launches_open_with_devnull(self, mock_popen, mock_sys, _mock_worker):
        mock_sys.platform = "darwin"
        app = PortfolioApp(portfolios=[], prices={}, forex_rates=USD_RATES)
        app.open_url("https://example.com")

        args, _ = mock_popen.call_args
        assert args[0] == ["open", "https://example.com"]

    @patch("stonks_cli.app.webbrowser.open")
    @patch("stonks_cli.app.subprocess.Popen", side_effect=FileNotFoundError)
    @patch("stonks_cli.app.sys")
    def test_falls_back_to_webbrowser_when_xdg_open_missing(
        self, mock_sys, _mock_popen, mock_wb
    ):
        mock_sys.platform = "linux"
        app = PortfolioApp(portfolios=[], prices={}, forex_rates=USD_RATES)
        app.open_url("https://example.com", new_tab=True)

        mock_wb.assert_called_once_with("https://example.com", new=2)

    @patch.object(PortfolioApp, "run_worker")
    @patch("stonks_cli.app.sys")
    @patch("stonks_cli.app.subprocess.Popen")
    def test_reaps_child_via_textual_worker(self, mock_popen, mock_sys, mock_worker):
        # Without reaping, ``xdg-open`` would linger as a zombie until the
        # TUI itself exits.  Verify that a Textual worker is scheduled to
        # call ``proc.wait`` so the kernel can clean up, and so the
        # task is visible in devtools / reaped on app teardown.
        mock_sys.platform = "linux"
        fake_proc = MagicMock()
        mock_popen.return_value = fake_proc

        app = PortfolioApp(portfolios=[], prices={}, forex_rates=USD_RATES)
        app.open_url("https://example.com")

        mock_worker.assert_called_once()
        args, kwargs = mock_worker.call_args
        assert args[0] is fake_proc.wait
        assert kwargs["thread"] is True

    @patch("stonks_cli.app.subprocess.Popen")
    def test_browser_session_opens_the_link_in_the_browser(self, mock_popen):
        # Under ``stonks serve`` a handler launched here would open the link
        # on the server; Textual's web driver sends it to the user instead.
        from textual.app import App

        app = PortfolioApp(portfolios=[], prices={}, forex_rates=USD_RATES)
        with (
            patch.object(PortfolioApp, "is_web", new=True),
            patch.object(App, "open_url") as textual_open,
        ):
            app.open_url("https://example.com", new_tab=False)

        textual_open.assert_called_once_with("https://example.com", new_tab=False)
        mock_popen.assert_not_called()

    @patch("stonks_cli.app.os")
    @patch("stonks_cli.app.sys")
    def test_windows_uses_startfile(self, mock_sys, mock_os):
        # Windows path: bypasses subprocess / xdg-open and calls
        # ``os.startfile`` directly, which detaches the URL handler
        # natively without leaking stdio onto the TUI.
        mock_sys.platform = "win32"
        app = PortfolioApp(portfolios=[], prices={}, forex_rates=USD_RATES)
        app.open_url("https://example.com")

        mock_os.startfile.assert_called_once_with("https://example.com")

    @patch("stonks_cli.app.webbrowser.open")
    @patch("stonks_cli.app.os")
    @patch("stonks_cli.app.sys")
    def test_windows_falls_back_to_webbrowser_when_startfile_fails(
        self, mock_sys, mock_os, mock_wb
    ):
        mock_sys.platform = "win32"
        mock_os.startfile.side_effect = OSError("association missing")
        app = PortfolioApp(portfolios=[], prices={}, forex_rates=USD_RATES)
        app.open_url("https://example.com", new_tab=True)

        mock_wb.assert_called_once_with("https://example.com", new=2)
