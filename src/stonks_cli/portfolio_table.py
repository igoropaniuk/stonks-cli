"""The dashboard's portfolio table: colors and sort keys over the shared rows.

The values and the cell text come from :mod:`stonks_cli.portfolio_view`,
the same as ``stonks show`` and the JSON output.
"""

from typing import Any, NamedTuple

from rich.text import Text

from stonks_cli.market_session import SESSION_BADGE, Session
from stonks_cli.models import PortfolioTotals
from stonks_cli.portfolio_view import RowData, RowKind, row_cells, total_cells

# Relative column weights for proportional width distribution.
# Order matches TABLE_COLUMNS; higher weight = wider column.
TABLE_COL_WEIGHTS = (3, 2, 1, 2, 2, 2, 2, 2, 2, 2, 2, 1)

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
_COL_LAST, _COL_CHG_ABS, _COL_CHG_PCT, _COL_PNL, _COL_PNL_PCT = 4, 5, 6, 9, 10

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
        out[_COL_PNL_PCT] = Text(cells[_COL_PNL_PCT], style=style)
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
        rd.base_value,
        rd.pnl,
        rd.pnl_pct,
        rd.weight,
    )
    return (rd.symbol, rd.exchange, *(0.0 if v is None else v for v in values))


def total_row_cells(
    totals: PortfolioTotals, base_currency: str, wide: bool = False
) -> tuple[Text, ...]:
    """Return the TOTAL row of :func:`total_cells`, bold, with gains green
    and losses red."""
    signs = {
        5: totals.daily_chg,
        6: totals.chg_pct,
        9: totals.pnl,
        10: totals.pnl_pct,
    }
    cells: list[Text] = []
    for i, cell in enumerate(total_cells(totals, base_currency, wide)):
        value = signs.get(i)
        color = "" if value is None else " green" if value >= 0 else " red"
        cells.append(Text(cell, style=f"bold{color}"))
    return tuple(cells)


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
