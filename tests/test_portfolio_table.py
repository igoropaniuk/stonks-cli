"""Tests for the row and TOTAL row helpers in stonks_cli.portfolio_table."""

from datetime import date

import pytest
from rich.text import Text

from stonks_cli.bond_fetcher import BondQuote, BondSource
from stonks_cli.bonds import BondInfo
from stonks_cli.market import MarketSnapshot
from stonks_cli.models import (
    CashPosition,
    Portfolio,
    PortfolioTotals,
    Position,
    WatchlistItem,
)
from stonks_cli.portfolio_table import to_tui_rows, total_row_cells
from stonks_cli.portfolio_view import TABLE_COLUMNS, portfolio_view, row_cells
from tests.helpers import snapshot_from_maps

PORTFOLIO = Portfolio(
    positions=[Position("AAPL", 10, 150.0), Position("DEAD", 2, 5.0)],
    watchlist=[WatchlistItem("TSLA"), WatchlistItem("GONE")],
    cash=[CashPosition("EUR", 1000.0), CashPosition("JPY", 5000.0)],
)
SNAP = snapshot_from_maps(
    prices={"AAPL": 160.0, "TSLA": 240.0},
    prev_closes={"AAPL": 150.0, "TSLA": 250.0},
    sessions={"TSLA": "post"},
    exchange_codes={"AAPL": "NMS", "TSLA": "NMS"},
    forex_rates={"USD": {"USD": 1.0, "EUR": 1.1}},
)


def _cells() -> dict[str, tuple[str, ...]]:
    return {rd.symbol: row_cells(rd) for rd in portfolio_view(PORTFOLIO, SNAP).rows}


class TestRowCells:
    def test_priced_position(self):
        assert _cells()["AAPL"] == (
            "AAPL",
            "NASDAQ",
            "10",
            "150.00",
            "160.00",
            "+10.00",
            "+6.67%",
            "1,600.00",
            "1,600.00",
            "+100.00",
            "+6.67%",
            # DEAD has no price, so the portfolio total and weights are unknown.
            "N/A",
        )

    def test_unpriced_position_shows_na(self):
        cells = _cells()["DEAD"]
        assert cells[4:] == ("N/A", "--", "--", "N/A", "N/A", "N/A", "N/A", "N/A")

    def test_watchlist_shows_dash_for_unused_columns(self):
        cells = _cells()["TSLA"]
        assert cells[2:] == (
            ("--", "--", "240.00 AH", "-10.00", "-4.00%") + ("--",) * 5
        )
        assert _cells()["GONE"][4:] == ("N/A",) + ("--",) * 7

    def test_cash(self):
        cells = _cells()
        assert cells["EUR"] == (
            "EUR",
            "Cash",
            "1,000.00",
            "1.00",
            "1.1000",
            "--",
            "--",
            "1,100.00",
            "1,100.00",
            "--",
            "--",
            "N/A",
        )
        assert cells["JPY"][4:] == ("N/A", "--", "--", "N/A", "N/A", "--", "--", "N/A")

    def test_base_value_and_weight(self):
        portfolio = Portfolio(
            positions=[
                Position("AAPL", 10, 150.0),
                Position("SAP.DE", 5, 100.0, "EUR"),
            ],
            cash=[CashPosition("EUR", 1000.0)],
        )
        snap = snapshot_from_maps(
            prices={"AAPL": 160.0, "SAP.DE": 120.0},
            forex_rates={"USD": {"USD": 1.0, "EUR": 1.1}},
        )
        rows = {rd.symbol: rd for rd in portfolio_view(portfolio, snap).rows}
        # Total: 1600 + 600 * 1.1 + 1000 * 1.1 = 3360
        assert rows["SAP.DE"].mkt_value == 600.0
        assert rows["SAP.DE"].base_value == pytest.approx(660.0)
        assert rows["SAP.DE"].pnl_pct == pytest.approx(20.0)
        assert rows["AAPL"].weight == pytest.approx(1600 / 3360 * 100)
        assert rows["SAP.DE"].weight == pytest.approx(660 / 3360 * 100)
        assert rows["EUR"].weight == pytest.approx(1100 / 3360 * 100)
        assert sum(rd.weight for rd in rows.values()) == pytest.approx(100.0)
        assert row_cells(rows["SAP.DE"])[8:] == (
            "660.00",
            "+100.00",
            "+20.00%",
            "19.64%",
        )

    def test_no_weights_when_the_total_is_not_finite(self):
        portfolio = Portfolio(
            positions=[Position("AAPL", 10, 150.0), Position("BAD", 1, 1.0)]
        )
        snap = snapshot_from_maps(
            prices={"AAPL": 160.0, "BAD": float("inf")},
            forex_rates={"USD": {"USD": 1.0}},
        )
        rows = {rd.symbol: rd for rd in portfolio_view(portfolio, snap).rows}
        assert rows["AAPL"].weight is None
        assert rows["BAD"].weight is None
        assert row_cells(rows["AAPL"])[-1] == "N/A"

    def test_tui_cells_have_the_same_text(self):
        rows = portfolio_view(PORTFOLIO, SNAP).rows
        for rd, tui in zip(rows, to_tui_rows(rows), strict=True):
            assert tuple(str(c) for c in tui.cells) == row_cells(rd)


class TestBondExchangeCell:
    BOND = BondInfo(maturity=date(2031, 9, 30), coupon=5.0)

    def _exchange(self, snap: MarketSnapshot) -> str:
        pos = Position("US-T", 1, 100.0, bond=self.BOND)
        (rd,) = portfolio_view(Portfolio(positions=[pos]), snap).rows
        return rd.exchange

    @pytest.mark.parametrize(
        ("source", "label"),
        [
            (BondSource.FEDINVEST, "UST"),
            (BondSource.CURVE, "UST model"),
            # A dash in the symbol must not turn it into crypto.
            (BondSource.MANUAL, "Manual"),
        ],
    )
    def test_priced_bond_shows_its_source(self, source, label):
        quote = BondQuote(price=99.0, source=source)
        assert self._exchange(MarketSnapshot(quotes={"US-T": quote})) == label

    def test_unpriced_bond_shows_bond(self):
        assert self._exchange(MarketSnapshot()) == "Bond"

    def test_bond_on_watchlist_shows_its_source(self):
        portfolio = Portfolio(
            positions=[Position("US-T", 1, 100.0, bond=self.BOND)],
            watchlist=[WatchlistItem("US-T", asset_type="bond")],
        )
        quote = BondQuote(price=99.0, source=BondSource.MANUAL)
        rows = portfolio_view(portfolio, MarketSnapshot(quotes={"US-T": quote})).rows
        assert [rd.exchange for rd in rows] == ["Manual", "Manual"]


def test_tui_shows_bracketed_labels_literally():
    """Regression: DataTable read str cells as markup and dropped "[@...]"."""
    from textual.widgets._data_table import default_cell_formatter

    pos = Position("T-BILL [@AUCTION]", 1, 100.0)
    (row,) = to_tui_rows(
        portfolio_view(Portfolio(positions=[pos]), MarketSnapshot()).rows
    )
    for cell in row.cells:
        assert isinstance(cell, Text)
    rendered = default_cell_formatter(row.cells[0])
    assert isinstance(rendered, Text)
    assert rendered.plain == "T-BILL [@AUCTION]"


class TestTuiStyles:
    def _tui(self) -> dict[str, tuple]:
        rows = to_tui_rows(portfolio_view(PORTFOLIO, SNAP).rows)
        return {r.meta.symbol: r.cells for r in rows}

    def test_position_changes_and_pnl_are_colored(self):
        cells = self._tui()["AAPL"]
        assert cells[5].style == "green"
        assert cells[6].style == "green"
        assert cells[9].style == "bold green"
        assert cells[10].style == "bold green"

    def test_price_text_comes_from_row_cells(self, monkeypatch):
        # The TUI styles the shared text instead of formatting the price again.
        monkeypatch.setattr(
            "stonks_cli.portfolio_view.fmt_price",
            lambda last, session: "N/A" if last is None else f"{last:.4f} AH",
        )
        price = self._tui()["TSLA"][4]
        assert price.plain == "240.0000 AH"
        assert [(s.start, s.style) for s in price.spans] == [(9, "bold cyan")]

    def test_watchlist_is_dim_but_keeps_badge_color(self):
        cells = self._tui()["TSLA"]
        assert cells[0].style == "dim"
        assert cells[5].style == "dim red"
        price = cells[4]
        assert isinstance(price, Text)
        assert any(span.style == "bold cyan" for span in price.spans)


def _totals(**kwargs) -> PortfolioTotals:
    args = {
        "cost": 900.0,
        "daily_chg": 10.0,
        "mkt_value": 1010.0,
        "pnl": 110.0,
        "position_cost": 550.0,
    }
    return PortfolioTotals(**{**args, **kwargs})


class TestTotalChgPct:
    def test_relative_to_previous_value(self):
        # Yesterday's value: 1010 - 10 = 1000 -> +1%
        assert _totals().chg_pct == pytest.approx(1.0)

    def test_negative_change(self):
        t = _totals(daily_chg=-50.0, mkt_value=950.0)
        assert t.chg_pct == pytest.approx(-50.0 / 1000.0 * 100)

    def test_none_without_daily_change(self):
        assert _totals(daily_chg=None).chg_pct is None

    def test_none_without_market_value(self):
        assert _totals(mkt_value=None).chg_pct is None

    def test_none_when_previous_value_is_zero(self):
        assert _totals(daily_chg=10.0, mkt_value=10.0).chg_pct is None


class TestTotalRowCells:
    def _cells(self, totals: PortfolioTotals, wide: bool = False) -> dict[str, str]:
        cells = total_row_cells(totals, "EUR", wide)
        return {col: str(cell) for col, cell in zip(TABLE_COLUMNS, cells)}

    def test_values(self):
        cells = self._cells(_totals())
        assert cells == {
            "Instrument": "TOTAL",
            "Exchange": "EUR",
            "Qty": "--",
            "Avg Cost": "--",
            "Last Price": "--",
            "Daily Chg": "+10.00",
            "Daily Chg %": "+1.00%",
            "Mkt Value": "1,010.00",
            "Base Value": "1,010.00",
            "Unrealized P&L": "+110.00",
            "P&L %": "+20.00%",
            "Weight": "--",
        }

    def test_wide_view_shows_the_total_only_under_base_value(self):
        # Mkt Value holds each position's own currency: it does not add up.
        cells = self._cells(_totals(), wide=True)
        assert cells["Mkt Value"] == "--"
        assert cells["Base Value"] == "1,010.00"

    def test_unknown_totals_show_dash(self):
        cells = self._cells(
            PortfolioTotals(cost=None, daily_chg=None, mkt_value=None, pnl=None)
        )
        for col in TABLE_COLUMNS[2:]:
            assert cells[col] == "--", col


class TestTotalPnlPct:
    def test_relative_to_position_cost(self):
        assert _totals().pnl_pct == pytest.approx(110.0 / 550.0 * 100)

    def test_none_without_pnl(self):
        assert _totals(pnl=None).pnl_pct is None

    def test_none_without_position_cost(self):
        assert _totals(position_cost=None).pnl_pct is None
        assert _totals(position_cost=0.0).pnl_pct is None


class TestTotalsFromOneComputation:
    """Regression: the weights and the TOTAL each summed the portfolio, and
    only the weights treated an infinite total as unknown, so an inf
    manual bond price showed finite-looking weights next to an inf TOTAL."""

    def test_infinite_total_is_unknown_everywhere(self):
        from stonks_cli.bonds import BondInfo
        from stonks_cli.portfolio_view import total_cells

        bond = BondInfo(maturity=date(2031, 9, 30), coupon=5.0, price=float("inf"))
        p = Portfolio(positions=[Position("UST", 1, 99.0, bond=bond)])
        snap = snapshot_from_maps(
            prices={"UST": float("inf")}, forex_rates={"USD": {"USD": 1.0}}
        )
        view = portfolio_view(p, snap)
        assert view.totals.mkt_value is None
        assert view.rows[0].weight is None
        assert total_cells(view.totals, "USD", wide=True)[8] == "--"
