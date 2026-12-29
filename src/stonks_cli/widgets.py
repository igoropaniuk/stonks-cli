"""Widgets that make up the portfolio screen."""

from typing import Any

from rich.cells import cell_len
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.dom import NoScreen
from textual.message import Message
from textual.widget import Widget
from textual.widgets import DataTable, Footer, Static

from stonks_cli.formatting import fmt_news_time
from stonks_cli.market import MarketSnapshot
from stonks_cli.models import Portfolio
from stonks_cli.news_fetcher import NewsItem
from stonks_cli.portfolio_table import (
    TABLE_COL_WEIGHTS,
    RowMeta,
    TuiRowData,
    to_tui_rows,
    total_row_cells,
)
from stonks_cli.portfolio_view import (
    TABLE_COLUMNS,
    pick_columns,
    portfolio_view,
    visible_columns,
)

TOTAL_ROW_KEY = "__total__"


class PortfolioTableWidget(Widget):
    """DataTable with a pinned TOTAL row for a single portfolio.

    Owns sort state, row metadata, and all table-rendering logic.
    Call :meth:`refresh_data` to push new portfolio/price data into the widget.
    """

    DEFAULT_CSS = """
    PortfolioTableWidget { height: auto; width: 1fr; }
    PortfolioTableWidget DataTable { overflow-x: auto; }
    """

    def __init__(
        self,
        widget_id: str | None = None,
        table_id: str | None = None,
        portfolio_index: int = 0,
    ) -> None:
        super().__init__(id=widget_id)
        # Which of the app's portfolios this table shows.
        self.portfolio_index = portfolio_index
        self._table_id = table_id
        self._sort_column: int | None = None
        self._sort_reverse: bool = False
        self._row_meta: dict[str, RowMeta] = {}
        # Indexes into TABLE_COLUMNS of the columns on screen.
        self._columns = visible_columns(wide=False)
        # Widest cell (header included) of each column on screen.
        self._content_widths: list[int] = []
        # Cached market data: populated by refresh_data(), reused on sort.
        self._portfolio: Portfolio | None = None
        self._snap: MarketSnapshot = MarketSnapshot()

    def compose(self) -> ComposeResult:
        yield DataTable(zebra_stripes=True, cursor_type="row", id=self._table_id)

    def on_mount(self) -> None:
        self._add_columns()

    def _add_columns(self) -> None:
        table = self.query_one(DataTable)
        for label in pick_columns(TABLE_COLUMNS, self._columns):
            table.add_column(label)
        self.call_after_refresh(self.resize_columns)

    @property
    def wide(self) -> bool:
        """True when the table shows every column, not the compact set."""
        return self._columns == visible_columns(wide=True)

    def set_wide(self, wide: bool) -> None:
        """Show every column (*wide*) or the compact set, keeping the sort."""
        columns = visible_columns(wide)
        if columns == self._columns:
            return
        # Clearing the columns resets the cursor: keep it on the same row.
        selected = self._cursor_key()
        self._columns = columns
        if self._sort_column not in columns:
            self._sort_column = None
            self._sort_reverse = False
        self.query_one(DataTable).clear(columns=True)
        self._add_columns()
        self._repaint(selected)

    def on_resize(self) -> None:
        self.resize_columns()

    def resize_columns(self) -> None:
        """Fit the columns to the widest cell of every table, sharing the rest."""
        table = self.query_one(DataTable)
        cols = table.ordered_columns
        if not cols:
            return
        n = len(cols)
        # Each column has 1-char padding on each side inside the DataTable.
        # Total overhead = 2 * n chars.
        available = self.size.width - 2 * n
        widths = self._shared_widths(cols)
        # Every column fits its widest cell, so amounts are never cut; the
        # space left over is shared out by weight.  When even that does not
        # fit, the table scrolls horizontally.
        remaining = available - sum(widths)
        if remaining > 0:
            weights = pick_columns(TABLE_COL_WEIGHTS, self._columns)
            total_weight = sum(weights)
            for i in range(n):
                widths[i] += int(remaining * weights[i] / total_weight)
            # The rounding remainder goes to the last column.
            widths[-1] += available - sum(widths)
        for col, width in zip(cols, widths):
            col.width = width
            col.auto_width = False
        table.refresh()

    def _shared_widths(self, cols: list[Any]) -> list[int]:
        """Return the widest cell of each column across every portfolio table.

        Sizing each table on its own would leave the columns of stacked
        portfolios out of line.
        """
        widths = [col.label.cell_len for col in cols]
        for table in self._tables():
            theirs = table.content_widths(self._columns)
            if theirs is not None and len(theirs) == len(widths):
                widths = [max(a, b) for a, b in zip(widths, theirs)]
        return widths

    def content_widths(self, columns: tuple[int, ...]) -> list[int] | None:
        """Return the widest cell of each column, if this table shows *columns*."""
        return list(self._content_widths) if columns == self._columns else None

    def _tables(self) -> list["PortfolioTableWidget"]:
        """Return every portfolio table on this widget's screen."""
        try:
            return list(self.screen.query(PortfolioTableWidget))
        except NoScreen:
            return [self]

    def refresh_data(self, portfolio: Portfolio, snap: MarketSnapshot) -> None:
        """Push new data into the widget and repaint."""
        self._portfolio = portfolio
        self._snap = snap
        self._repaint()

    def _cursor_key(self) -> str | None:
        """Return the key of the row under the cursor, or None."""
        table = self.query_one(DataTable)
        try:
            return str(table.ordered_rows[table.cursor_row].key.value)
        except (IndexError, AttributeError):
            return None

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
        # Sort state is kept as an index into TABLE_COLUMNS, so it survives
        # switching between the compact and the wide view.
        col = self._columns[event.column_index]
        if self._sort_column == col:
            self._sort_reverse = not self._sort_reverse
        else:
            self._sort_column = col
            self._sort_reverse = False
        self._repaint()

    # ------------------------------------------------------------------
    # Internal rendering
    # ------------------------------------------------------------------

    def _repaint(self, selected: str | None = None) -> None:
        """Redraw the rows, keeping the cursor on *selected* or its row."""
        if self._portfolio is None:
            return
        table = self.query_one(DataTable)
        self._render_rows(table, selected or self._cursor_key())
        # New contents can widen a column of every table, not just this one.
        for widget in self._tables():
            widget.resize_columns()

    def _apply_sort(self, rows: list[TuiRowData]) -> list[TuiRowData]:
        if self._sort_column is None:
            return rows
        col = self._sort_column
        return sorted(
            rows,
            key=lambda r: r[0][col],
            reverse=self._sort_reverse,
        )

    def _add_row(self, table: DataTable, cells: tuple[Any, ...], key: str) -> None:
        shown = pick_columns(cells, self._columns)
        table.add_row(*shown, key=key)
        self._content_widths = [
            max(width, cell_len(str(cell)))
            for width, cell in zip(self._content_widths, shown, strict=True)
        ]

    def _write_rows(self, table: DataTable, rows: list[TuiRowData]) -> None:
        self._row_meta.clear()
        for _, cells, meta in rows:
            rkey = f"{meta.kind.name}:{meta.symbol}"
            self._add_row(table, cells, rkey)
            self._row_meta[rkey] = meta

    def _render_rows(self, table: DataTable, selected: str | None) -> None:
        portfolio = self._portfolio
        assert portfolio is not None
        saved_cursor = table.cursor_coordinate
        table.clear()
        self._content_widths = [
            cell_len(label) for label in pick_columns(TABLE_COLUMNS, self._columns)
        ]
        view = portfolio_view(portfolio, self._snap)
        self._write_rows(table, self._apply_sort(to_tui_rows(view.rows)))
        # The TOTAL row stays last regardless of sorting and has no
        # RowMeta, so edit/delete/detail actions ignore it.
        total = total_row_cells(view.totals, view.base_currency, self.wide)
        self._add_row(table, total, TOTAL_ROW_KEY)
        # Follow the selected row to wherever sorting put it; when it is
        # gone (removed), stay at the same position.
        row = saved_cursor.row
        if selected is not None and selected in table.rows:
            row = table.get_row_index(selected)
        table.move_cursor(row=row, column=0)


class NewsFeedWidget(Widget, can_focus=True, can_focus_children=False):
    """Fixed-height scrollable news panel shown below portfolio tables."""

    class OpenURL(Message):
        """Request to open a URL in the system browser."""

        def __init__(self, url: str) -> None:
            self.url = url
            super().__init__()

    BINDINGS = [
        Binding("up", "select_prev", show=False),
        Binding("down", "select_next", show=False),
        Binding("enter", "open_selected", "Open link", show=False),
    ]

    DEFAULT_CSS = """
    NewsFeedWidget {
        height: 10;
        overflow-y: auto;
        border-top: solid $accent;
        padding: 0 1;
    }
    NewsFeedWidget:focus {
        border-top: solid $accent-lighten-2;
    }
    #news-header {
        height: auto;
    }
    #news-items {
        height: auto;
    }
    .news-headline {
        width: auto;
    }
    .news-meta {
        height: auto;
        color: $text-muted;
        width: auto;
    }
    .news-prefix {
        width: 21;
    }
    .news-row {
        height: auto;
    }
    .news-row.selected {
        background: $boost;
    }
    .news-row.selected .news-headline {
        text-style: bold underline;
    }
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._items_data: list[NewsItem] = []
        self._selected_index = 0

    def compose(self) -> ComposeResult:
        yield Static("News", id="news-header")
        yield Vertical(Static("Loading news...", classes="news-meta"), id="news-items")

    def set_items(self, items: list[NewsItem]) -> None:
        self._items_data = items
        if items:
            self._selected_index = min(self._selected_index, len(items) - 1)
        else:
            self._selected_index = 0
        self.query_one("#news-header", Static).update("[bold]News[/bold]")
        self._render_items(items)

    def set_error(self, message: str) -> None:
        self._items_data = []
        self._selected_index = 0
        self.query_one("#news-header", Static).update("[bold]News[/bold]")
        self._render_error(message)

    @work(group="news-panel", exclusive=True, exit_on_error=False)
    async def _render_items(self, items: list[NewsItem]) -> None:
        body = self.query_one("#news-items", Vertical)
        widgets: list[Widget] = []
        if not items:
            widgets.append(Static("No recent news.", classes="news-meta"))
        else:
            for index, item in enumerate(items):
                widgets.append(NewsItemRow(item, index))
        async with body.batch():
            await body.remove_children()
            await body.mount_all(widgets)
        self._apply_selection()

    @work(group="news-panel", exclusive=True, exit_on_error=False)
    async def _render_error(self, message: str) -> None:
        body = self.query_one("#news-items", Vertical)
        async with body.batch():
            await body.remove_children()
            await body.mount(Static(message, classes="news-meta"))

    def watch_has_focus(self, _has_focus: bool) -> None:
        super().watch_has_focus(_has_focus)
        self._apply_selection()

    def _rows(self) -> list["NewsItemRow"]:
        return list(self.query(NewsItemRow))

    def _apply_selection(self) -> None:
        rows = self._rows()
        for index, row in enumerate(rows):
            if self.has_focus and index == self._selected_index:
                row.add_class("selected")
                row.scroll_visible(immediate=True)
            else:
                row.remove_class("selected")

    def _select_index(self, index: int) -> None:
        if not self._items_data:
            return
        self._selected_index = max(0, min(index, len(self._items_data) - 1))
        self._apply_selection()

    def action_select_prev(self) -> None:
        self._select_index(self._selected_index - 1)

    def action_select_next(self) -> None:
        self._select_index(self._selected_index + 1)

    def action_open_selected(self) -> None:
        if not self._items_data:
            return
        item = self._items_data[self._selected_index]
        if item.url:
            self.post_message(self.OpenURL(item.url))

    def select_item(self, index: int, open_link: bool = False) -> None:
        self.focus()
        self._select_index(index)
        if open_link:
            self.action_open_selected()

    def on_news_item_row_selected(self, message: "NewsItemRow.Selected") -> None:
        self.select_item(message.index, open_link=True)


class NewsItemRow(Horizontal):
    """Single-line news item with datetime, clickable headline, and source."""

    class Selected(Message):
        """Posted when a news item row is clicked."""

        def __init__(self, index: int) -> None:
            self.index = index
            super().__init__()

    def __init__(self, item: NewsItem, index: int) -> None:
        super().__init__(classes="news-row")
        self._item = item
        self._index = index

    def compose(self) -> ComposeResult:
        ticker = f" {self._item.symbol}" if self._item.symbol else ""
        # Headlines and sources are untrusted text: "[Update] ..." or a
        # closing-tag lookalike must render verbatim, not as Textual markup.
        yield Static(
            f"{fmt_news_time(self._item.timestamp)}{ticker}",
            classes="news-meta news-prefix",
            markup=False,
        )
        yield Static(self._item.headline, classes="news-headline", markup=False)
        yield Static(f" ({self._item.source})", classes="news-meta", markup=False)

    def on_click(self) -> None:
        self.post_message(self.Selected(self._index))


class FooterWithTotal(Footer):
    """``Footer`` subclass that injects a ``Total all portfolios`` label
    just left of the command-palette indicator.

    Multiple ``dock: right`` widgets in Textual all anchor to the same
    right edge and overlap, so we can't simply yield a second
    ``dock: right`` Static after the palette and expect them to stack.
    Instead we ``dock: right`` the label and offset it leftwards by
    ``margin-right`` equal to the rendered palette width plus a small
    gap, putting it visually just to the left of ``^palette``.

    When ``show_total`` is False the label is mounted with the
    ``-hidden`` class so the DOM is identical between single- and
    multi-portfolio modes; only its ``display`` flips.

    Footer triggers a ``recompose`` once its ``_bindings_ready`` reactive
    flips, which wipes any children the previous ``compose`` yielded
    (including ours).  We cache the most recent renderable on the
    instance so each recompose re-creates the Static with the value the
    app last set via :meth:`set_total_renderable`, rather than flashing
    back to empty between recompose and the next price refresh.
    """

    # The command-palette FooterKey renders with ``dock: right`` and a
    # vertical-key border on the left.  Its width is the key glyph + label
    # padding -- empirically ~12 cells in the default theme.  We clear it
    # plus a 2-cell gap so the total doesn't visually collide with the
    # palette border.
    _PALETTE_GAP = 14

    # A CSS class is used rather than a fixed ``id`` because Footer's
    # ``_bindings_ready`` reactive triggers a ``recompose`` (and pushing
    # another screen on top does too).  Textual's recompose asynchronously
    # removes children before mounting fresh ones, but on Windows the
    # removal hasn't always settled by the time ``mount_all`` runs, so a
    # widget with a fixed ID gets reported as a duplicate and the whole
    # screen push aborts.  Querying by class is collision-free.
    _TOTAL_CLASS = "combined-total"

    DEFAULT_CSS = f"""
    FooterWithTotal Static.{_TOTAL_CLASS} {{
        dock: right;
        width: auto;
        padding: 0 1;
        margin-right: {_PALETTE_GAP};
        color: $accent;
        text-style: bold;
    }}
    FooterWithTotal Static.{_TOTAL_CLASS}.-hidden {{
        display: none;
    }}
    """

    def __init__(self, *, show_total: bool, **kw: Any) -> None:
        super().__init__(**kw)
        self._show_total = show_total
        self._cached_renderable: Text | str = ""

    def compose(self) -> ComposeResult:
        yield from super().compose()
        classes = self._TOTAL_CLASS
        if not self._show_total:
            classes += " -hidden"
        yield Static(self._cached_renderable, classes=classes)

    def set_total_renderable(self, renderable: Text | str) -> None:
        """Update the cached label and any live Static instance.

        Called by the app each time per-portfolio totals are refreshed.
        Caching on the instance means the next recompose (triggered by
        ``Footer`` itself when its bindings settle, or by a screen push
        on top of the portfolio screen) re-creates the Static with the
        latest value.

        Iterates over ``query`` rather than calling ``query_one`` because
        during recompose the old Static is briefly still in the DOM while
        the new one mounts: ``query_one`` would raise ``TooManyMatches``
        in that window.  Iteration covers 0, 1, or N matches without an
        exception; if the Static isn't mounted yet the cached value is
        picked up by the next ``compose``.
        """
        self._cached_renderable = renderable
        for widget in self.query(f".{self._TOTAL_CLASS}").results(Static):
            widget.update(renderable)
