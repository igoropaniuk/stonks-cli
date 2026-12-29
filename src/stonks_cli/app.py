"""Textual TUI for portfolio display."""

import copy
import logging
import os
import subprocess
import sys
import threading
import webbrowser
from collections import deque

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.widgets import Header, Label, Static

from stonks_cli.actions import PortfolioActionsMixin
from stonks_cli.holdings import classify_portfolios
from stonks_cli.market import MarketSnapshot, build_market_snapshot
from stonks_cli.models import Portfolio, combined_portfolio_total
from stonks_cli.news_fetcher import NewsFetcher, NewsItem
from stonks_cli.storage import PortfolioStore
from stonks_cli.tui_helpers import ThreadGuardMixin
from stonks_cli.widgets import (
    FooterWithTotal,
    NewsFeedWidget,
    PortfolioTableWidget,
)
from stonks_cli.workspace import Workspace

logger = logging.getLogger(__name__)


DEFAULT_REFRESH_INTERVAL: float = 60.0
NEWS_HISTORY_LIMIT: int = 100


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
        ("c", "toggle_columns", "Columns"),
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
        snapshot: MarketSnapshot | None = None,
        refresh_interval: float = DEFAULT_REFRESH_INTERVAL,
        stores: list[PortfolioStore] | None = None,
        read_only: bool = False,
    ) -> None:
        super().__init__()
        self.workspace = Workspace(portfolios, stores, read_only)
        self._snap = snapshot or MarketSnapshot()
        self.refresh_interval = refresh_interval
        # Set on the UI thread only: a price refresh is running, and another
        # was asked for meanwhile (say, after adding a holding).
        self._prices_refreshing = False
        self._prices_stale = False
        self._news_refresh_lock = threading.Lock()
        self._news_items: deque[NewsItem] = deque(maxlen=NEWS_HISTORY_LIMIT)

    @property
    def portfolios(self) -> list[Portfolio]:
        return self.workspace.portfolios

    @property
    def stores(self) -> list[PortfolioStore]:
        return self.workspace.stores

    @property
    def read_only(self) -> bool:
        return self.workspace.read_only

    @property
    def snapshot(self) -> MarketSnapshot:
        """The market data the tables show now."""
        return self._snap

    def compose(self) -> ComposeResult:
        yield Header()
        if len(self.portfolios) == 1:
            with Vertical():
                yield PortfolioTableWidget()
        else:
            with VerticalScroll():
                for i, portfolio in enumerate(self.portfolios):
                    label = portfolio.label(i)
                    yield Label(label, id=f"header-{i}", classes="portfolio-header")
                    yield PortfolioTableWidget(
                        widget_id=f"pf-{i}",
                        table_id=f"table-{i}",
                        portfolio_index=i,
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
    # Error bar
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

    # ------------------------------------------------------------------
    # Opening links
    # ------------------------------------------------------------------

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

        In a browser session (``stonks serve``) Textual's own ``open_url``
        sends the link to the user's browser; launching a handler here
        would open it on the server instead.
        """
        if self.is_web:
            super().open_url(url, new_tab=new_tab)
            return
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
                    "No positions yet."
                    if self.read_only
                    else "No positions yet.  Press 'a' to add your first position."
                )
            elif not self._snap.has_prices:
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
            self.portfolios, self._snap.quotes, self._snap.forex_rates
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
        """Return the symbols with a news feed: equities and crypto.

        Bonds are left out: their symbols are user-chosen labels with no
        news feed behind them.
        """
        return classify_portfolios(self.portfolios).priced_by_market

    def _refresh_news(self) -> None:
        """Fetch news for the symbols held now, in a worker thread."""
        # Read the portfolios here, on the UI thread, where they are edited.
        self._news_worker(self._collect_symbols())

    @work(thread=True)
    def _news_worker(self, symbols: list[str]) -> None:
        # The news fetcher shares one thread pool; while slow requests hold
        # it, later ticks would queue more batches behind them and delay
        # both news updates and shutdown.  Skip the tick instead.
        if not self._news_refresh_lock.acquire(blocking=False):
            return
        try:
            self._fetch_news(symbols)
        finally:
            self._news_refresh_lock.release()

    def _fetch_news(self, symbols: list[str]) -> None:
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

    def _refresh_prices(self) -> None:
        """Price a copy of the portfolios as they are now, in a worker thread.

        Asked again while a refresh runs, the request is queued and run
        when that one ends, so a holding added meanwhile is priced without
        waiting for the next tick.
        """
        if self._prices_refreshing:
            self._prices_stale = True
            return
        self._prices_refreshing = True
        # The worker must not read the portfolios while the UI edits them.
        self._price_worker(copy.deepcopy(self.portfolios))

    @work(thread=True)
    def _price_worker(self, portfolios: list[Portfolio]) -> None:
        self._fetch_prices(portfolios)

    def _fetch_prices(self, portfolios: list[Portfolio]) -> None:
        snap: MarketSnapshot | None = None
        error = ""
        try:
            snap = build_market_snapshot(portfolios)
        except Exception as exc:  # noqa: BLE001
            logger.error("Price refresh failed: %s", exc, exc_info=True)
            error = f"Price refresh failed: {exc}"
        self._call_from_thread_if_running(self._prices_fetched, snap, error)

    def _prices_fetched(self, snap: MarketSnapshot | None, error: str) -> None:
        self._prices_refreshing = False
        if snap is not None:
            self._apply_snapshot(snap)
        else:
            self._show_error(error)
        if self._prices_stale:
            self._prices_stale = False
            self._refresh_prices()

    def _apply_snapshot(self, snap: MarketSnapshot) -> None:
        self._snap = snap
        self._show_error("")
        self._populate_tables()
