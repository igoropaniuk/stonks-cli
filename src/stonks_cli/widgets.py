"""Widgets that make up the portfolio screen."""

from textual.app import ComposeResult
from textual.message import Message
from textual.widget import Widget
from textual.widgets import DataTable

from stonks_cli.market import MarketSnapshot
from stonks_cli.models import Portfolio, portfolio_totals
from stonks_cli.portfolio_table import (
    TABLE_COL_WEIGHTS,
    TABLE_COLUMNS,
    RowMeta,
    TuiRowData,
    build_row_data,
    to_tui_rows,
    total_row_cells,
)

TOTAL_ROW_KEY = "__total__"


class PortfolioTableWidget(Widget):
    """DataTable with a pinned TOTAL row for a single portfolio.

    Owns sort state, row metadata, and all table-rendering logic.
    Call :meth:`refresh_data` to push new portfolio/price data into the widget.
    """

    DEFAULT_CSS = """
    PortfolioTableWidget { height: auto; width: 1fr; }
    PortfolioTableWidget DataTable { overflow-x: hidden; }
    """

    _COL_WEIGHTS = TABLE_COL_WEIGHTS

    def __init__(
        self,
        widget_id: str | None = None,
        table_id: str | None = None,
    ) -> None:
        super().__init__(id=widget_id)
        self._table_id = table_id
        self._sort_column: int | None = None
        self._sort_reverse: bool = False
        self._row_meta: dict[str, RowMeta] = {}
        # Cached market data: populated by refresh_data(), reused on sort.
        self._portfolio: Portfolio | None = None
        self._snap: MarketSnapshot = MarketSnapshot()

    def compose(self) -> ComposeResult:
        yield DataTable(zebra_stripes=True, cursor_type="row", id=self._table_id)

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        for label in TABLE_COLUMNS:
            table.add_column(label)
        self.call_after_refresh(self._resize_columns)

    def on_resize(self) -> None:
        self._resize_columns()

    def _resize_columns(self) -> None:
        table = self.query_one(DataTable)
        cols = table.ordered_columns
        if not cols:
            return
        n = len(cols)
        # Each column has 1-char padding on each side inside the DataTable.
        # Total overhead = 2 * n chars.
        available = max(n, self.size.width - 2 * n)
        total_weight = sum(self._COL_WEIGHTS)
        # Pre-allocate minimum width of 1 to every column, then distribute
        # the remaining space proportionally so widths never go negative.
        widths = [1] * n
        remaining = available - n
        if remaining > 0:
            for i in range(n):
                widths[i] += int(remaining * self._COL_WEIGHTS[i] / total_weight)
        # Assign any rounding remainder to the last column so total fills exactly.
        widths[-1] += available - sum(widths)
        for col, width in zip(cols, widths):
            col.width = width
            col.auto_width = False
        table.refresh()

    def refresh_data(self, portfolio: Portfolio, snap: MarketSnapshot) -> None:
        """Push new data into the widget and repaint."""
        self._portfolio = portfolio
        self._snap = snap
        self._repaint()

    def get_row_meta(self) -> RowMeta | None:
        """Return the RowMeta for the row currently under the cursor."""
        table = self.query_one(DataTable)
        try:
            row_key = table.ordered_rows[table.cursor_row].key
        except (IndexError, AttributeError):
            return None
        return self._row_meta.get(str(row_key.value))

    def get_meta_for_key(self, rkey: str) -> RowMeta | None:
        """Return the RowMeta for a specific row key string."""
        return self._row_meta.get(rkey)

    class RowSelected(Message):
        """Posted when the user selects a row in this widget's table."""

        def __init__(self, meta: RowMeta, portfolio: Portfolio | None = None) -> None:
            self.meta = meta
            self.portfolio = portfolio
            super().__init__()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        meta = self.get_meta_for_key(str(event.row_key.value))
        if meta is not None:
            self.post_message(self.RowSelected(meta, self._portfolio))

    def on_data_table_header_selected(self, event: DataTable.HeaderSelected) -> None:
        col = event.column_index
        if self._sort_column == col:
            self._sort_reverse = not self._sort_reverse
        else:
            self._sort_column = col
            self._sort_reverse = False
        self._repaint()

    # ------------------------------------------------------------------
    # Internal rendering
    # ------------------------------------------------------------------

    def _repaint(self) -> None:
        if self._portfolio is None:
            return
        table = self.query_one(DataTable)
        self._render_rows(table)

    def _apply_sort(self, rows: list[TuiRowData]) -> list[TuiRowData]:
        if self._sort_column is None:
            return rows
        col = self._sort_column
        return sorted(
            rows,
            key=lambda r: r[0][col],
            reverse=self._sort_reverse,
        )

    def _write_rows(self, table: DataTable, rows: list[TuiRowData]) -> None:
        self._row_meta.clear()
        for _, cells, meta in rows:
            rkey = f"{meta.kind.name}:{meta.symbol}"
            table.add_row(*cells, key=rkey)
            self._row_meta[rkey] = meta

    def _render_rows(self, table: DataTable) -> None:
        portfolio = self._portfolio
        assert portfolio is not None
        saved_cursor = table.cursor_coordinate
        table.clear()
        rates = self._snap.forex_rates.get(portfolio.base_currency, {})
        rows = to_tui_rows(
            build_row_data(
                portfolio,
                self._snap.prices,
                self._snap.sessions,
                self._snap.prev_closes,
                self._snap.exchange_codes,
                rates,
            )
        )
        self._write_rows(table, self._apply_sort(rows))
        # The TOTAL row stays last regardless of sorting and has no
        # RowMeta, so edit/delete/detail actions ignore it.
        totals = portfolio_totals(
            portfolio,
            self._snap.prices,
            self._snap.prev_closes,
            self._snap.sessions,
            rates,
        )
        table.add_row(
            *total_row_cells(totals, portfolio.base_currency), key=TOTAL_ROW_KEY
        )
        table.move_cursor(row=saved_cursor.row, column=saved_cursor.column)
