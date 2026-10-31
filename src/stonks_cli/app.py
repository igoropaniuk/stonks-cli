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

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.widgets import Header, Label, Static

from stonks_cli import app_actions
from stonks_cli.actions import PortfolioActionsMixin
from stonks_cli.detail import StockDetailScreen
from stonks_cli.dto import BacktestConfig, CashResult, EquityResult, WatchResult
from stonks_cli.forms import (
    BacktestFormScreen,
    CashFormScreen,
    EquityFormScreen,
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
)
from stonks_cli.news_fetcher import NewsFetcher, NewsItem
from stonks_cli.portfolio_table import RowKind, RowMeta
from stonks_cli.storage import PortfolioStore
from stonks_cli.widgets import (
    FooterWithTotal,
    NewsFeedWidget,
    PortfolioTableWidget,
)

logger = logging.getLogger(__name__)


DEFAULT_REFRESH_INTERVAL: float = 60.0
NEWS_HISTORY_LIMIT: int = 100

_ActiveSelection = tuple[Portfolio, int, str, RowMeta]


class PortfolioApp(ThreadGuardMixin, PortfolioActionsMixin, App[None]):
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
        yield FooterWithTotal(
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

        Goes through ``FooterWithTotal.set_total_renderable`` rather than
        updating the Static directly so the value survives the Footer's
        post-``_bindings_ready`` recompose -- without the cache, the
        label would flash to empty between recompose and the next price
        refresh.
        """
        try:
            footer = self.query_one(FooterWithTotal)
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
