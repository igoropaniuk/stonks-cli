"""CLI formatted output for portfolio show command."""

from stonks_cli.market import MarketSnapshot
from stonks_cli.models import Portfolio
from stonks_cli.portfolio_view import (
    TABLE_COLUMNS,
    pick_columns,
    portfolio_view,
    row_cells,
    total_cells,
    visible_columns,
)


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


def format_show_table(
    portfolio: Portfolio, snap: MarketSnapshot, wide: bool = False
) -> str:
    """Build a plain-text table for a single portfolio.

    *wide* adds the columns the dashboard shows after pressing ``c``.
    """
    view = portfolio_view(portfolio, snap)
    # Same rows and TOTAL as the dashboard, so both views agree.
    rows = [row_cells(rd) for rd in view.rows]
    total_row = total_cells(view.totals, view.base_currency, wide)
    cols = visible_columns(wide)
    return _render_table(
        pick_columns(TABLE_COLUMNS, cols),
        [pick_columns(row, cols) for row in [*rows, total_row]],
    )
