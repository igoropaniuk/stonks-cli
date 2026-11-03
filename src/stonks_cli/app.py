"""Textual TUI for portfolio display."""

import logging
import os
import subprocess
import sys
import threading
import webbrowser
from collections import deque
from collections.abc import Callable
from functools import partial
from typing import Any

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.message import Message
from textual.widget import Widget
from textual.widgets import DataTable, Footer, Header, Label, Static

from stonks_cli import app_actions
from stonks_cli.detail import StockDetailScreen
from stonks_cli.dto import BacktestConfig, CashResult, EquityResult, WatchResult
from stonks_cli.forms import (
    BacktestFormScreen,
    CashFormScreen,
    ConfirmScreen,
    EquityFormScreen,
    TypeSelectScreen,
    WatchFormScreen,
)
from stonks_cli.helpers import ThreadGuardMixin
from stonks_cli.logviewer import LogViewerScreen
from stonks_cli.market import MarketSnapshot, build_market_snapshot
from stonks_cli.models import (
    CashPosition,
    Portfolio,
    Position,
    WatchlistItem,
    combined_portfolio_total,
    portfolio_totals,
)
from stonks_cli.news_fetcher import NewsFetcher, NewsItem
from stonks_cli.portfolio_table import (
    ROW_KIND_LABELS,
    TABLE_COL_WEIGHTS,
    TABLE_COLUMNS,
    RowKind,
    RowMeta,
    TuiRowData,
    build_row_data,
    to_tui_rows,
    total_row_cells,
)
from stonks_cli.storage import PortfolioConflictError, PortfolioStore

logger = logging.getLogger(__name__)


DEFAULT_REFRESH_INTERVAL: float = 60.0
NEWS_HISTORY_LIMIT: int = 100

_AddFormFactory = Callable[[], Any]
_ActiveSelection = tuple[Portfolio, int, str, RowMeta]
_ScreenCallback = Callable[[Any], None]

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
            f"{self._item.published_at}{ticker}",
            classes="news-meta news-prefix",
            markup=False,
        )
        yield Static(self._item.headline, classes="news-headline", markup=False)
        yield Static(f" ({self._item.source})", classes="news-meta", markup=False)

    def on_click(self) -> None:
        self.post_message(self.Selected(self._index))


class _FooterWithTotal(Footer):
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
    _FooterWithTotal Static.{_TOTAL_CLASS} {{
        dock: right;
        width: auto;
        padding: 0 1;
        margin-right: {_PALETTE_GAP};
        color: $accent;
        text-style: bold;
    }}
    _FooterWithTotal Static.{_TOTAL_CLASS}.-hidden {{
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


class PortfolioApp(ThreadGuardMixin, App[None]):
    """Full-screen portfolio table with periodic price refresh."""

    TITLE = "Stonks"
    AUTO_FOCUS = "DataTable"
    BINDINGS = [
        ("q", "quit", "Quit"),
        Binding("tab", "focus_next", "Next", show=True, priority=True),
        ("a", "add", "Add"),
        ("e", "edit", "Edit"),
        ("r", "remove", "Remove"),
        ("f", "financials", "Details"),
        ("l", "view_logs", "Logs"),
        ("n", "toggle_news", "News"),
        ("g", "chart", "Chart"),
        ("b", "backtest", "Backtest"),
    ]

    CSS = """
    DataTable { height: auto; width: 100%; }
    .portfolio-header {
        padding: 1 1 0 1;
        color: $accent;
        text-style: bold;
    }
    #status {
        padding: 0 1;
        color: $text-muted;
    }
    #error {
        padding: 0 1;
        color: $error;
        display: none;
    }
    #error.visible {
        display: block;
    }
    """

    def __init__(
        self,
        portfolios: list[Portfolio],
        prices: dict[str, float] | None = None,
        forex_rates: dict[str, dict[str, float]] | None = None,
        sessions: dict[str, str] | None = None,
        prev_closes: dict[str, float] | None = None,
        refresh_interval: float = DEFAULT_REFRESH_INTERVAL,
        stores: list[PortfolioStore] | None = None,
    ) -> None:
        super().__init__()
        self.portfolios = portfolios
        self._snap = MarketSnapshot(
            prices=prices or {},
            forex_rates=forex_rates or {},
            sessions=sessions or {},
            prev_closes=prev_closes or {},
        )
        self.refresh_interval = refresh_interval
        self.stores = stores or []
        self._refresh_lock = threading.Lock()
        self._news_refresh_lock = threading.Lock()
        self._news_items: deque[NewsItem] = deque(maxlen=NEWS_HISTORY_LIMIT)

    def compose(self) -> ComposeResult:
        yield Header()
        if len(self.portfolios) == 1:
            with Vertical():
                yield PortfolioTableWidget()
        else:
            with VerticalScroll():
                for i, portfolio in enumerate(self.portfolios):
                    label = portfolio.name or f"Portfolio {i + 1}"
                    yield Label(label, id=f"header-{i}", classes="portfolio-header")
                    yield PortfolioTableWidget(
                        widget_id=f"pf-{i}",
                        table_id=f"table-{i}",
                    )
        yield Static("", id="status")
        yield Static("", id="error")
        yield NewsFeedWidget(id="news-panel")
        # The aggregate "Total all portfolios" label only renders when more
        # than one portfolio is loaded -- in single-portfolio mode it would
        # just duplicate the per-portfolio TOTAL row.  We always mount it
        # so the footer layout doesn't shift; visibility is toggled via the
        # ``-hidden`` class on the Static inside.
        yield _FooterWithTotal(
            show_total=len(self.portfolios) > 1,
        )

    def on_mount(self) -> None:
        self._populate_tables()
        self._refresh_prices()
        self.set_interval(self.refresh_interval, self._refresh_prices)
        self._refresh_news()
        self.set_interval(self.refresh_interval, self._refresh_news)

    # ------------------------------------------------------------------
    # Portfolio editing helpers
    # ------------------------------------------------------------------

    def _get_active_table_and_index(self) -> tuple[DataTable, int] | None:
        """Return the focused DataTable and its portfolio index, or None."""
        focused = self.focused
        if isinstance(focused, DataTable):
            return focused, self._table_to_portfolio_index(focused)
        try:
            table = self.query_one(DataTable)
            return table, 0
        except NoMatches:
            return None

    def _table_to_portfolio_index(self, table: DataTable) -> int:
        if len(self.portfolios) == 1:
            return 0
        tid = table.id or ""
        if tid.startswith("table-"):
            try:
                return int(tid[6:])
            except ValueError:
                pass
        return 0

    def _save(self, idx: int) -> bool:
        """Persist portfolio *idx*; return False if it was changed on disk.

        When the file was modified outside the TUI (for example by the CLI)
        since it was loaded, saving would overwrite that change.  Instead
        the portfolio is reloaded from disk, the in-memory edit is
        discarded, and the user is told to repeat it.
        """
        if idx >= len(self.stores):
            return True
        store = self.stores[idx]
        try:
            store.save(self.portfolios[idx])
        except PortfolioConflictError:
            logger.warning("Portfolio %s changed on disk; reloading", store.path)
            self.portfolios[idx] = store.load()
            self._show_error(
                f"{store.path.name} was changed outside the app and has been "
                "reloaded. Please repeat your edit."
            )
            return False
        return True

    def _save_and_refresh(self, idx: int) -> None:
        """Persist portfolio *idx* and repaint the tables."""
        self._save(idx)
        self._populate_tables()

    def _pname(self, idx: int) -> str:
        """Return a display name for portfolio *idx*."""
        p = self.portfolios[idx]
        return p.name or f"Portfolio {idx + 1}"

    def _show_error(self, msg: str) -> None:
        """Display *msg* in the #error bar, or hide it when *msg* is empty."""
        try:
            widget = self.query_one("#error", Static)
        except NoMatches:
            return
        widget.update(msg)
        if msg:
            widget.add_class("visible")
        else:
            widget.remove_class("visible")

    def _show_mutation_error(self, err: str | None) -> bool:
        """Show *err* and return False, or clear the error bar and return True."""
        if err:
            self._show_error(err)
            return False
        self._show_error("")
        return True

    def _handle_add(
        self,
        idx: int,
        action: Callable[[Any, Any], str | None],
        result: Any,
    ) -> None:
        if result is None:
            return
        err = action(result, self.portfolios[idx])
        if not self._show_mutation_error(err):
            return
        self._save_and_refresh(idx)
        self._refresh_prices()

    def _push_add_form(self, pos_type: str | None, idx: int, pname: str) -> None:
        """Open the selected add-form flow for portfolio *idx*."""
        handlers: dict[str, tuple[_AddFormFactory, _ScreenCallback]] = {
            "equity": (
                lambda: EquityFormScreen(title=f"[{pname}] Add Equity Position"),
                partial(self._handle_add, idx, app_actions.add_equity),
            ),
            "cash": (
                lambda: CashFormScreen(title=f"[{pname}] Add Cash Position"),
                partial(self._handle_add, idx, app_actions.add_cash),
            ),
            "watch": (
                lambda: WatchFormScreen(title=f"[{pname}] Add Watch Item"),
                partial(self._handle_add, idx, app_actions.add_watch),
            ),
        }
        screen_and_handler = handlers.get(pos_type or "")
        if screen_and_handler is None:
            return
        make_screen, handler = screen_and_handler
        self.push_screen(make_screen(), handler)

    def _handle_edit_cash(
        self,
        portfolio: Portfolio,
        idx: int,
        cash_pos: CashPosition,
        result: CashResult | None,
    ) -> None:
        if result is None:
            return
        err = app_actions.edit_cash(portfolio, cash_pos, result)
        if not self._show_mutation_error(err):
            return
        self._save_and_refresh(idx)

    def _handle_edit_watch(
        self,
        portfolio: Portfolio,
        idx: int,
        old_item: WatchlistItem,
        result: WatchResult | None,
    ) -> None:
        if result is None:
            return
        err = app_actions.edit_watch(portfolio, old_item, result)
        if not self._show_mutation_error(err):
            return
        self._save_and_refresh(idx)

    def _handle_edit_position(
        self,
        portfolio: Portfolio,
        idx: int,
        pos: Position,
        result: EquityResult | None,
    ) -> None:
        if result is None:
            return
        err = app_actions.edit_position(portfolio, pos, result)
        if not self._show_mutation_error(err):
            return
        self._save_and_refresh(idx)

    def _handle_remove_confirmation(
        self,
        portfolio: Portfolio,
        idx: int,
        kind: RowKind,
        identifier: str,
        confirmed: bool | None,
    ) -> None:
        if not confirmed:
            return
        app_actions.remove_selected_item(portfolio, kind, identifier)
        self._save_and_refresh(idx)

    def _get_active_selection(self) -> _ActiveSelection | None:
        """Return the currently selected portfolio context, or None."""
        active = self._get_active_table_and_index()
        if active is None:
            return None
        table, idx = active
        meta = self._get_row_meta(table)
        if meta is None:
            return None
        portfolio = self.portfolios[idx]
        return portfolio, idx, self._pname(idx), meta

    def action_add(self) -> None:
        active = self._get_active_table_and_index()
        if active is None:
            return
        _, idx = active
        pname = self._pname(idx)
        self.push_screen(
            TypeSelectScreen(portfolio_name=pname),
            partial(self._push_add_form, idx=idx, pname=pname),
        )

    def _edit_cash(
        self, portfolio: Portfolio, idx: int, pname: str, cash_pos: CashPosition
    ) -> None:
        """Push the cash-edit form and apply the result."""
        self.push_screen(
            CashFormScreen(
                title=f"[{pname}] Edit Cash Position",
                currency=cash_pos.currency,
                amount=str(cash_pos.amount),
            ),
            partial(self._handle_edit_cash, portfolio, idx, cash_pos),
        )

    def _edit_watch(
        self, portfolio: Portfolio, idx: int, pname: str, old_item: WatchlistItem
    ) -> None:
        """Push the watchlist-edit form and apply the result."""
        self.push_screen(
            WatchFormScreen(
                title=f"[{pname}] Edit Watch Item",
                symbol=old_item.symbol,
                asset_type=old_item.asset_type,
                external_id=old_item.external_id or "",
            ),
            partial(self._handle_edit_watch, portfolio, idx, old_item),
        )

    def _edit_position(
        self, portfolio: Portfolio, idx: int, pname: str, pos: Position
    ) -> None:
        """Push the equity-edit form and apply the result."""
        self.push_screen(
            EquityFormScreen(
                title=f"[{pname}] Edit Equity Position",
                symbol=pos.symbol,
                qty=str(pos.quantity),
                avg_cost=str(pos.avg_cost),
                currency=pos.currency,
                asset_type=pos.asset_type,
                external_id=pos.external_id or "",
                bond=pos.bond,
            ),
            partial(self._handle_edit_position, portfolio, idx, pos),
        )

    def _dispatch_edit_cash(
        self, portfolio: Portfolio, idx: int, pname: str, identifier: str
    ) -> None:
        cash_pos = portfolio.get_cash(identifier)
        if cash_pos is None:
            return
        self._edit_cash(portfolio, idx, pname, cash_pos)

    def _dispatch_edit_watch(
        self, portfolio: Portfolio, idx: int, pname: str, identifier: str
    ) -> None:
        old_item = app_actions.watch_item(portfolio, identifier)
        if old_item is None:
            logger.warning("Could not find watchlist item %s to edit", identifier)
            return
        self._edit_watch(portfolio, idx, pname, old_item)

    def _dispatch_edit_position(
        self, portfolio: Portfolio, idx: int, pname: str, identifier: str
    ) -> None:
        pos = portfolio.get_position(identifier)
        if pos is None:
            return
        self._edit_position(portfolio, idx, pname, pos)

    def _dispatch_edit_selection(self, selection: _ActiveSelection) -> None:
        """Open the correct edit flow for the selected row."""
        portfolio, idx, pname, meta = selection
        handlers: dict[RowKind, Callable[[Portfolio, int, str, str], None]] = {
            RowKind.CASH: self._dispatch_edit_cash,
            RowKind.WATCHLIST: self._dispatch_edit_watch,
            RowKind.POSITION: self._dispatch_edit_position,
        }
        handlers[meta.kind](portfolio, idx, pname, meta.symbol)

    def action_edit(self) -> None:
        selection = self._get_active_selection()
        if selection is None:
            return
        self._dispatch_edit_selection(selection)

    def _prompt_remove_selection(self, selection: _ActiveSelection) -> None:
        """Open the remove confirmation dialog for the selected row."""
        portfolio, idx, pname, meta = selection
        identifier = meta.symbol
        kind = ROW_KIND_LABELS[meta.kind]
        self.push_screen(
            ConfirmScreen(f"[{pname}] Remove {kind}: {identifier}?"),
            partial(
                self._handle_remove_confirmation,
                portfolio,
                idx,
                meta.kind,
                identifier,
            ),
        )

    def action_remove(self) -> None:
        selection = self._get_active_selection()
        if selection is None:
            return
        self._prompt_remove_selection(selection)

    # ------------------------------------------------------------------
    # Log viewer
    # ------------------------------------------------------------------

    def action_view_logs(self) -> None:
        self.push_screen(LogViewerScreen())

    def action_toggle_news(self) -> None:
        try:
            widget = self.query_one(NewsFeedWidget)
            widget.display = not widget.display
        except NoMatches:
            pass

    # ------------------------------------------------------------------
    # Chart view
    # ------------------------------------------------------------------

    def action_chart(self) -> None:
        """Open a candlestick chart for the currently selected symbol
        or the portfolio on TOTAL.
        """
        active = self._get_active_table_and_index()
        if active is not None and self._total_row_selected(active[0]):
            from stonks_cli.history_screen import PortfolioHistoryScreen

            self.push_screen(PortfolioHistoryScreen(self.portfolios[active[1]]))
            return
        selection = self._get_active_selection()
        if selection is None:
            return
        portfolio, _, _, meta = selection
        if meta.kind == RowKind.CASH:
            return
        if self._bond_position(portfolio, meta) is not None:
            self.notify(
                "Charts aren't available for bonds. Press f for bond details.",
                severity="warning",
            )
            return
        from stonks_cli.chart import CandleChartScreen

        self.push_screen(CandleChartScreen(meta.symbol))

    # ------------------------------------------------------------------
    # Backtest
    # ------------------------------------------------------------------

    def action_backtest(self) -> None:
        """Open the backtest configuration form for the active portfolio."""
        active = self._get_active_table_and_index()
        if active is None:
            return
        _, idx = active
        portfolio = self.portfolios[idx]
        if not portfolio.positions:
            self._show_error("No equity positions to backtest")
            return
        pname = self._pname(idx)
        self.push_screen(
            BacktestFormScreen(title=f"[{pname}] Backtest Configuration"),
            partial(self._handle_backtest_config, idx),
        )

    def _handle_backtest_config(self, idx: int, config: BacktestConfig | None) -> None:
        if config is None:
            return
        from stonks_cli.backtest_detail import BacktestScreen

        self.push_screen(BacktestScreen(self.portfolios[idx], config))

    # ------------------------------------------------------------------
    # Detail view
    # ------------------------------------------------------------------

    def action_financials(self) -> None:
        selection = self._get_active_selection()
        if selection is None:
            return
        portfolio, _, _, meta = selection
        self._open_detail(portfolio, meta)

    def on_portfolio_table_widget_row_selected(
        self, event: PortfolioTableWidget.RowSelected
    ) -> None:
        self._open_detail(event.portfolio, event.meta)

    @staticmethod
    def _bond_position(portfolio: Portfolio | None, meta: RowMeta) -> Position | None:
        """Return the bond position behind *meta*, or None if it isn't one."""
        if portfolio is None or meta.kind != RowKind.POSITION:
            return None
        pos = portfolio.get_position(meta.symbol)
        return pos if pos is not None and pos.is_bond else None

    def _open_detail(self, portfolio: Portfolio | None, meta: RowMeta) -> None:
        """Open the bond or stock detail screen for the selected row."""
        if meta.kind == RowKind.CASH:
            return
        bond_pos = self._bond_position(portfolio, meta)
        if bond_pos is not None:
            from stonks_cli.bond_detail import BondDetailScreen

            self.push_screen(
                BondDetailScreen(bond_pos, self._snap.bond_quotes.get(bond_pos.symbol))
            )
            return
        self.push_screen(StockDetailScreen(meta.symbol))

    def on_news_feed_widget_open_url(self, message: NewsFeedWidget.OpenURL) -> None:
        self.open_url(message.url)

    def open_url(self, url: str, *, new_tab: bool = True) -> None:
        """Open *url* in the system browser, suppressing its stdio.

        Textual's default ``open_url`` delegates to ``webbrowser.open``,
        which ``Popen``s the browser without redirecting its stdout /
        stderr.  Anything the browser logs (GL / GPU warnings, D-Bus
        complaints, etc.) then leaks into the controlling terminal and
        scribbles over the TUI.  We launch the OS URL handler ourselves
        with stdio piped to ``DEVNULL`` and ``start_new_session=True``
        so the child is detached cleanly, and fall back to
        ``webbrowser.open`` if no system handler is available.

        Note: the ``new_tab`` argument is only honoured on the
        ``webbrowser.open`` fallback path -- ``xdg-open`` / ``open`` /
        ``os.startfile`` don't expose a portable way to control whether
        the URL replaces the active tab or spawns a new one.  In
        practice every modern desktop browser opens external invocations
        in a new tab anyway, so the parameter is kept for API symmetry
        with Textual's signature.
        """
        if sys.platform == "darwin":
            launcher: list[str] | None = ["open", url]
        elif sys.platform.startswith("win"):
            launcher = None  # use os.startfile on Windows
        else:
            launcher = ["xdg-open", url]

        if launcher is None:
            try:
                os.startfile(url)  # type: ignore[attr-defined]
                return
            except OSError:
                webbrowser.open(url, new=2 if new_tab else 0)
                return

        try:
            proc = subprocess.Popen(  # noqa: S603 -- argv comes from a fixed list
                launcher,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
        except OSError:
            # No xdg-open / open on PATH -- fall back to webbrowser, which
            # still leaks stdio but at least gets the user to the URL.
            webbrowser.open(url, new=2 if new_tab else 0)
            return

        # ``xdg-open`` / ``open`` typically exit within milliseconds after
        # handing off to the browser, but we never call ``wait()`` from
        # the foreground, so the kernel would keep the exited child as a
        # zombie until ``PortfolioApp`` itself exits.  A long-running TUI
        # that opens many news links would accumulate one entry per click
        # in the process table.  Run the reap as a Textual worker so the
        # framework owns its lifecycle (visible in devtools, cleaned up
        # on app teardown) and we still don't block the UI.
        self.run_worker(
            proc.wait,
            name="open-url-reap",
            group="open-url",
            thread=True,
            exit_on_error=False,
        )

    # ------------------------------------------------------------------
    # Rendering helpers
    # ------------------------------------------------------------------

    def _populate_tables(self) -> None:
        try:
            status = self.query_one("#status", Static)
            all_empty = not any(
                p.positions or p.cash or p.watchlist for p in self.portfolios
            )
            if all_empty:
                status.update(
                    "No positions yet.  Press 'a' to add your first position."
                )
            elif not self._snap.prices:
                status.update("Obtaining market data...")
            else:
                status.update("")
        except NoMatches:
            pass
        if len(self.portfolios) == 1:
            self._populate_single()
        else:
            for i, portfolio in enumerate(self.portfolios):
                self._populate_for(i, portfolio)
            self._update_combined_total()

    def _update_combined_total(self) -> None:
        """Refresh the aggregate "Total all portfolios" label in the footer.

        Goes through ``_FooterWithTotal.set_total_renderable`` rather than
        updating the Static directly so the value survives the Footer's
        post-``_bindings_ready`` recompose -- without the cache, the
        label would flash to empty between recompose and the next price
        refresh.
        """
        try:
            footer = self.query_one(_FooterWithTotal)
        except NoMatches:
            return
        total, base = combined_portfolio_total(
            self.portfolios, self._snap.prices, self._snap.forex_rates
        )
        label = Text(f"Total ({base})  ")
        if total is None:
            renderable: Text = label.append("N/A", style="bold")
        else:
            renderable = label.append(f"{total:,.2f}", style="bold")
        footer.set_total_renderable(renderable)

    def _populate_single(self) -> None:
        try:
            widget = self.query_one(PortfolioTableWidget)
        except NoMatches:
            return
        self._refresh_widget(widget, self.portfolios[0])

    def _populate_for(self, i: int, portfolio: Portfolio) -> None:
        try:
            widget = self.query_one(f"#pf-{i}", PortfolioTableWidget)
        except NoMatches:
            return
        self._refresh_widget(widget, portfolio)

    def _refresh_widget(
        self, widget: PortfolioTableWidget, portfolio: Portfolio
    ) -> None:
        widget.refresh_data(portfolio, self._snap)

    @staticmethod
    def _total_row_selected(table: DataTable) -> bool:
        """Return True when the cursor is on *table*'s TOTAL row."""
        try:
            row_key = table.ordered_rows[table.cursor_row].key
        except (IndexError, AttributeError):
            return False
        return row_key.value == TOTAL_ROW_KEY

    def _get_row_meta(self, table: DataTable) -> RowMeta | None:
        """Return the RowMeta for the row currently under the cursor, or None."""
        for widget in self.query(PortfolioTableWidget):
            if widget.query_one(DataTable) is table:
                return widget.get_row_meta()
        return None

    # ------------------------------------------------------------------
    # News refresh
    # ------------------------------------------------------------------

    def _collect_symbols(self) -> list[str]:
        """Return unique equity/watchlist symbols across all portfolios.

        Bonds are left out: their symbols are user-chosen labels with no
        news feed behind them.
        """
        symbols: set[str] = set()
        for portfolio in self.portfolios:
            for pos in portfolio.positions:
                if not pos.is_bond:
                    symbols.add(pos.symbol)
            for item in portfolio.watchlist:
                symbols.add(item.symbol)
        return list(symbols)

    @work(thread=True)
    def _refresh_news(self) -> None:
        # The news fetcher shares one thread pool; while slow requests hold
        # it, later ticks would queue more batches behind them and delay
        # both news updates and shutdown.  Skip the tick instead.
        if not self._news_refresh_lock.acquire(blocking=False):
            return
        try:
            self._do_refresh_news()
        finally:
            self._news_refresh_lock.release()

    def _do_refresh_news(self) -> None:
        symbols = self._collect_symbols()
        if not symbols:
            return
        try:
            items = NewsFetcher().fetch_for_symbols(
                symbols, max_items=NEWS_HISTORY_LIMIT
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("News refresh failed: %s", exc)
            self._call_from_thread_if_running(
                self._show_news_error, f"News unavailable: {exc}"
            )
            return
        self._call_from_thread_if_running(self._update_news_panel, items)

    def _merge_news_items(self, items: list[NewsItem]) -> list[NewsItem]:
        """Merge newly fetched items into a fixed-size in-session news ring buffer."""
        seen_urls = {
            item.url or f"{item.timestamp}:{item.headline}" for item in self._news_items
        }

        for item in items:
            key = item.url or f"{item.timestamp}:{item.headline}"
            if key in seen_urls:
                continue
            seen_urls.add(key)
            self._news_items.append(item)

        return sorted(self._news_items, key=lambda x: x.timestamp, reverse=True)

    def _update_news_panel(self, items: list[NewsItem]) -> None:
        try:
            merged_items = self._merge_news_items(items)
            self.query_one(NewsFeedWidget).set_items(merged_items)
        except NoMatches:
            pass

    def _show_news_error(self, message: str) -> None:
        try:
            self.query_one(NewsFeedWidget).set_error(message)
        except NoMatches:
            pass

    # ------------------------------------------------------------------
    # Price refresh
    # ------------------------------------------------------------------

    @work(thread=True)
    def _refresh_prices(self) -> None:
        if not self._refresh_lock.acquire(blocking=False):
            return
        try:
            self._do_refresh_prices()
        except Exception as exc:  # noqa: BLE001
            logger.error("Price refresh failed: %s", exc, exc_info=True)
            self._call_from_thread_if_running(
                self._show_error, f"Price refresh failed: {exc}"
            )
        finally:
            self._refresh_lock.release()

    def _do_refresh_prices(self) -> None:
        snap = build_market_snapshot(self.portfolios)
        self._call_from_thread_if_running(self._apply_snapshot, snap)

    def _apply_snapshot(self, snap: MarketSnapshot) -> None:
        self._snap = snap
        self._show_error("")
        self._populate_tables()
