"""CLI formatted output for portfolio show command."""

from stonks_cli.market import MarketSnapshot
from stonks_cli.models import Portfolio, portfolio_totals
from stonks_cli.portfolio_table import (
    TABLE_COLUMNS,
    build_row_data,
    row_cells,
    total_row_cells,
)


def _collect_rows(portfolio: Portfolio, snap: MarketSnapshot) -> list[tuple[str, ...]]:
    """Return the cells of every portfolio row, as the dashboard shows them."""
    return [row_cells(rd) for rd in build_row_data(portfolio, snap)]


def _render_table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
    """Render a fixed-width text table."""
    col_widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            col_widths[i] = max(col_widths[i], len(cell))

    header_line = "  ".join(h.ljust(w) for h, w in zip(headers, col_widths))
    lines = [header_line, "-" * len(header_line)]
    for row in rows:
        lines.append("  ".join(cell.ljust(w) for cell, w in zip(row, col_widths)))

    return "\n".join(lines)


def format_show_table(portfolio: Portfolio, snap: MarketSnapshot) -> str:
    """Build a plain-text table for a single portfolio."""
    rows = _collect_rows(portfolio, snap)
    totals = portfolio_totals(
        portfolio, snap.quotes, snap.rates(portfolio.base_currency)
    )
    # Same TOTAL row as the dashboard, so both views agree.
    total_row = tuple(
        str(cell) for cell in total_row_cells(totals, portfolio.base_currency)
    )
    return _render_table(TABLE_COLUMNS, [*rows, total_row])
