"""Shared table schema and row view-model for portfolio tables.

Both the TUI (app.py) and the CLI show command (show.py) need the same
column schema and the same cells per row.  :func:`build_row_data` computes
the values, :func:`row_cells` turns them into text, and the TUI only adds
colors and sort keys on top, so both views print the same value for the
same row.
"""

from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, NamedTuple

from rich.text import Text

from stonks_cli.bond_fetcher import BondQuote
from stonks_cli.exchanges import exchange_label
from stonks_cli.helpers import fmt_chg, fmt_price, fmt_qty
from stonks_cli.market import MarketSnapshot
from stonks_cli.market_session import SESSION_BADGE, Session
from stonks_cli.models import Portfolio, PortfolioTotals
from stonks_cli.quote import Quote

TABLE_COLUMNS = (
    "Instrument",
    "Exchange",
    "Qty",
    "Avg Cost",
    "Last Price",
    "Daily Chg",
    "Daily Chg %",
    "Mkt Value",
    "Unrealized P&L",
)

# Relative column weights for proportional width distribution.
# Order matches TABLE_COLUMNS; higher weight = wider column.
TABLE_COL_WEIGHTS = (3, 2, 1, 2, 2, 2, 2, 2, 2)


class RowKind(Enum):
    POSITION = auto()
    WATCHLIST = auto()
    CASH = auto()


@dataclass
class RowData:
    """All computed values for one table row, presentation-agnostic."""

    kind: RowKind
    symbol: str  # ticker for positions/watchlist, currency code for cash
    exchange: str  # exchange label (or "Cash")
    qty: float | None  # shares / cash amount; None for watchlist
    avg_cost: float | None  # per-share cost; None for watchlist/cash
    last: float | None  # last price or FX rate for cash; None when unavailable
    session: str  # Session.* value
    chg_pct: float | None  # daily change %; None when not computable
    chg_abs: float | None  # daily change in price units; None when not computable
    mkt_value: (
        float | None
    )  # qty * last (base currency for cash); None when unavailable
    pnl: float | None  # unrealised P&L; None for watchlist/cash
    # Currency of avg_cost, last, mkt_value and pnl; for cash, the balance's
    # currency (mkt_value is then in base currency).  None for watchlist.
    currency: str | None = None
    # Par amount of one bond for a bond position, whose avg_cost, last and
    # chg_abs are then in percent of par.  None for anything else.
    face_value: float | None = None


# Exchange-column label for a bond that no source could price.
UNPRICED_BOND_LABEL = "Bond"


def _exchange_cell(
    symbol: str, quote: Quote, asset_type: str | None, is_bond: bool = False
) -> str:
    """Return the Exchange cell: a bond's price source, else its exchange.

    *is_bond* marks a bond position, labelled "Bond" while no source has
    priced it.  A watchlist item tagged ``asset_type: bond`` shares the
    position's quote, so it shows the same source.
    """
    if isinstance(quote, BondQuote):
        return quote.source_label
    if is_bond:
        return UNPRICED_BOND_LABEL
    return exchange_label(symbol, quote.exchange, asset_type)


def build_row_data(portfolio: Portfolio, snap: MarketSnapshot) -> list[RowData]:
    """Return one :class:`RowData` per portfolio item (positions, watchlist, cash).

    Args:
        portfolio: The portfolio to compute rows for.
        snap: Market data; forex rates are taken for the portfolio's base
            currency.
    """
    rows: list[RowData] = []
    rates = snap.rates(portfolio.base_currency)

    for pos in portfolio.positions:
        quote = snap.quote(pos.symbol)
        last = quote.price
        rows.append(
            RowData(
                kind=RowKind.POSITION,
                symbol=pos.symbol,
                exchange=_exchange_cell(pos.symbol, quote, pos.asset_type, pos.is_bond),
                qty=pos.quantity,
                avg_cost=pos.avg_cost,
                last=last,
                session=quote.session,
                chg_pct=quote.change_pct(),
                chg_abs=quote.change_abs(),
                mkt_value=pos.market_value(last) if last is not None else None,
                pnl=pos.unrealized_pnl(last) if last is not None else None,
                currency=pos.currency,
                face_value=pos.bond.face_value if pos.bond is not None else None,
            )
        )

    for item in portfolio.watchlist:
        quote = snap.quote(item.symbol)
        rows.append(
            RowData(
                kind=RowKind.WATCHLIST,
                symbol=item.symbol,
                exchange=_exchange_cell(item.symbol, quote, item.asset_type),
                qty=None,
                avg_cost=None,
                last=quote.price,
                session=quote.session,
                chg_pct=quote.change_pct(),
                chg_abs=quote.change_abs(),
                mkt_value=None,
                pnl=None,
            )
        )

    for cash_pos in portfolio.cash:
        rate = rates.get(cash_pos.currency)
        rows.append(
            RowData(
                kind=RowKind.CASH,
                symbol=cash_pos.currency,
                exchange="Cash",
                qty=cash_pos.amount,
                avg_cost=1.0,
                last=rate,
                session=Session.REGULAR,
                chg_pct=None,
                chg_abs=None,
                mkt_value=cash_pos.amount * rate if rate is not None else None,
                pnl=None,
                currency=cash_pos.currency,
            )
        )

    return rows


def _num(value: float | None, spec: str, missing: str) -> str:
    return missing if value is None else format(value, spec)


def row_cells(rd: RowData) -> tuple[str, ...]:
    """Return the text of each cell of *rd*, one per TABLE_COLUMNS entry.

    This is the only place a row is formatted: the TUI styles these strings
    and ``stonks show`` prints them as they are.  ``--`` marks a column that
    does not apply to the row, ``N/A`` a value that could not be fetched.
    """
    if rd.kind == RowKind.CASH:
        assert rd.qty is not None
        return (
            rd.symbol,
            rd.exchange,
            f"{rd.qty:,.2f}",
            "1.00",
            _num(rd.last, ".4f", "N/A"),
            "--",
            "--",
            _num(rd.mkt_value, ",.2f", "N/A"),
            "--",
        )
    # A held position without a price has a value we could not compute; a
    # watchlist item has none at all.
    missing = "N/A" if rd.kind == RowKind.POSITION else "--"
    return (
        rd.symbol,
        rd.exchange,
        fmt_qty(rd.qty) if rd.qty is not None else "--",
        _num(rd.avg_cost, ".2f", "--"),
        fmt_price(rd.last, rd.session),
        _num(rd.chg_abs, "+.2f", "--"),
        fmt_chg(rd.chg_pct),
        _num(rd.mkt_value, ",.2f", missing),
        _num(rd.pnl, "+,.2f", missing),
    )


# ---------------------------------------------------------------------------
# TUI-specific row types and rendering
# ---------------------------------------------------------------------------


class RowMeta(NamedTuple):
    """Identifies a table row's kind and subject symbol/currency."""

    kind: RowKind
    symbol: str  # ticker for position/watchlist, currency code for cash


class TuiRowData(NamedTuple):
    """One table row: sort key, display cells, and row metadata."""

    sort_key: tuple[Any, ...]
    cells: tuple[str | Text, ...]
    meta: RowMeta


ROW_KIND_LABELS: dict[RowKind, str] = {
    RowKind.POSITION: "position",
    RowKind.CASH: "cash",
    RowKind.WATCHLIST: "watch",
}


# Indexes into TABLE_COLUMNS of the cells the TUI colors.
_COL_LAST, _COL_CHG_ABS, _COL_CHG_PCT, _COL_PNL = 4, 5, 6, 8

_SESSION_BADGE_STYLE: dict[str, str] = {
    Session.PRE: "bold yellow",
    Session.POST: "bold cyan",
    Session.CLOSED: "bold red",
    Session.STALE: "bold red reverse",
}


def _price_text(cell: str, session: str) -> Text:
    """Return the price cell from :func:`row_cells` with its badge colored."""
    text = Text(cell)
    badge = SESSION_BADGE.get(session)
    if badge and cell.endswith(badge):
        text.stylize(_SESSION_BADGE_STYLE.get(session, ""), len(cell) - len(badge))
    return text


def _styled_cells(rd: RowData, cells: tuple[str, ...]) -> tuple[str | Text, ...]:
    """Color the cells from :func:`row_cells` for the TUI; the text is unchanged.

    Changes are green or red, P&L also bold, and watchlist rows dim.
    """
    dim = rd.kind == RowKind.WATCHLIST
    out: list[str | Text] = list(cells)
    if rd.last is not None and rd.kind != RowKind.CASH:
        out[_COL_LAST] = _price_text(cells[_COL_LAST], rd.session)
    for col, value in ((_COL_CHG_ABS, rd.chg_abs), (_COL_CHG_PCT, rd.chg_pct)):
        if value is not None:
            color = "green" if value >= 0 else "red"
            out[col] = Text(cells[col], style=f"dim {color}" if dim else color)
    if rd.pnl is not None:
        style = "bold green" if rd.pnl >= 0 else "bold red"
        out[_COL_PNL] = Text(cells[_COL_PNL], style=style)
    # DataTable parses a plain str cell as markup, which would drop a
    # bracketed part of a label such as "T-BILL [@AUCTION]"; Text is shown
    # as is.
    plain = "dim" if dim else ""
    return tuple(Text(c, style=plain) if isinstance(c, str) else c for c in out)


def _sort_key(rd: RowData) -> tuple[Any, ...]:
    """Return the row's sort values, one per column; unknown values sort as 0."""
    values = (
        rd.qty,
        rd.avg_cost,
        rd.last,
        rd.chg_abs,
        rd.chg_pct,
        rd.mkt_value,
        rd.pnl,
    )
    return (rd.symbol, rd.exchange, *(0.0 if v is None else v for v in values))


_TOTAL_DASH = Text("--", style="bold")


def _fmt_total(value: float | None, signed: bool = False) -> Text:
    """Return a bold total cell; signed values are colored green/red."""
    if value is None:
        return _TOTAL_DASH.copy()
    if not signed:
        return Text(f"{value:,.2f}", style="bold")
    sign = "+" if value >= 0 else ""
    color = "green" if value >= 0 else "red"
    return Text(f"{sign}{value:,.2f}", style=f"bold {color}")


def total_chg_pct(totals: PortfolioTotals) -> float | None:
    """Return today's change as a percentage of yesterday's portfolio value.

    Yesterday's value is ``mkt_value - daily_chg``, so cash and positions in
    closed markets count toward it.  None when either total is unknown or
    yesterday's value is zero.
    """
    if totals.daily_chg is None or totals.mkt_value is None:
        return None
    prev_value = totals.mkt_value - totals.daily_chg
    if prev_value == 0:
        return None
    return totals.daily_chg / prev_value * 100


def total_row_cells(totals: PortfolioTotals, base_currency: str) -> tuple[Text, ...]:
    """Return the display cells of the TOTAL row, one per TABLE_COLUMNS entry.

    Totals are in *base_currency*, shown in the Exchange column.  Columns
    with no meaningful sum (quantity, avg cost, price) and unknown totals
    show ``--``.  The total cost is not shown: it would sit under "Avg Cost".
    """
    chg_pct = total_chg_pct(totals)
    if chg_pct is None:
        chg_pct_cell = _TOTAL_DASH.copy()
    else:
        color = "green" if chg_pct >= 0 else "red"
        chg_pct_cell = Text(fmt_chg(chg_pct), style=f"bold {color}")
    return (
        Text("TOTAL", style="bold"),
        Text(base_currency, style="bold"),
        _TOTAL_DASH.copy(),
        _TOTAL_DASH.copy(),
        _TOTAL_DASH.copy(),
        _fmt_total(totals.daily_chg, signed=True),
        chg_pct_cell,
        _fmt_total(totals.mkt_value),
        _fmt_total(totals.pnl, signed=True),
    )


def to_tui_rows(row_data: list[RowData]) -> list[TuiRowData]:
    """Convert shared :class:`RowData` objects to TUI-specific :class:`TuiRowData`.

    The cell text comes from :func:`row_cells`; only styling and sort keys
    are added here.
    """
    return [
        TuiRowData(
            _sort_key(rd),
            _styled_cells(rd, row_cells(rd)),
            RowMeta(rd.kind, rd.symbol),
        )
        for rd in row_data
    ]
