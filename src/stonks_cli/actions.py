"""Key-bound flows of the portfolio app: add, edit, remove and the views.

The portfolio mutations themselves live in :mod:`stonks_cli.app_actions`;
the mixin here opens the forms and screens, applies their results and
saves the portfolio.
"""

import logging
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any

from textual.app import App
from textual.css.query import NoMatches
from textual.widgets import DataTable

from stonks_cli import app_actions
from stonks_cli.bond_fetcher import BondQuote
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
from stonks_cli.logviewer import LogViewerScreen
from stonks_cli.market import MarketSnapshot
from stonks_cli.models import CashPosition, Portfolio, Position, WatchlistItem
from stonks_cli.portfolio_table import ROW_KIND_LABELS, RowKind, RowMeta
from stonks_cli.storage import PortfolioConflictError, PortfolioStore
from stonks_cli.widgets import TOTAL_ROW_KEY, NewsFeedWidget, PortfolioTableWidget

logger = logging.getLogger(__name__)

_AddFormFactory = Callable[[], Any]
_ActiveSelection = tuple[Portfolio, int, str, RowMeta]
_ScreenCallback = Callable[[Any], None]

# Actions that change a portfolio; disabled in read-only mode.
_EDIT_ACTIONS = frozenset({"add", "edit", "remove"})
_READ_ONLY_MSG = "Read-only mode: changes are not saved."

# The mixin is only ever combined with an App; let the type checker see it
# as one without changing the runtime MRO.
if TYPE_CHECKING:
    _AppBase = App[None]
else:
    _AppBase = object


class PortfolioActionsMixin(_AppBase):
    """Actions behind the key bindings of :class:`~stonks_cli.app.PortfolioApp`.

    The app provides the portfolios, their stores and the methods declared
    under ``TYPE_CHECKING`` below.
    """

    portfolios: list[Portfolio]
    stores: list[PortfolioStore]
    _snap: MarketSnapshot
    read_only: bool

    if TYPE_CHECKING:

        def _show_error(self, msg: str) -> None: ...

        def _populate_tables(self) -> None: ...

        def _refresh_prices(self) -> object: ...

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Hide and disable the actions that change a portfolio when read-only."""
        if self.read_only and action in _EDIT_ACTIONS:
            return False
        return super().check_action(action, parameters)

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
        if self.read_only:
            # The edit actions are disabled, so this is a missed path: keep
            # the file as it is and say so rather than write it.
            logger.error("Refusing to save portfolio %d in read-only mode", idx)
            self._show_error(_READ_ONLY_MSG)
            return False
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

    def _refuse_edit(self) -> bool:
        """Return True, with an error shown, when edits are not allowed.

        The mutation callbacks check this before touching the in-memory
        portfolio, so a path that slips past the disabled keys changes
        neither the file nor what the dashboard shows.
        """
        if self.read_only:
            self._show_error(_READ_ONLY_MSG)
        return self.read_only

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
        if result is None or self._refuse_edit():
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

    def _handle_remove_confirmation(
        self,
        portfolio: Portfolio,
        idx: int,
        kind: RowKind,
        identifier: str,
        confirmed: bool | None,
    ) -> None:
        if not confirmed or self._refuse_edit():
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

    def _handle_edit_cash(
        self,
        portfolio: Portfolio,
        idx: int,
        cash_pos: CashPosition,
        result: CashResult | None,
    ) -> None:
        if result is None or self._refuse_edit():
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
        if result is None or self._refuse_edit():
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
        if result is None or self._refuse_edit():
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

    def action_view_logs(self) -> None:
        self.push_screen(LogViewerScreen())

    def action_toggle_columns(self) -> None:
        """Switch every portfolio table between the compact and wide columns."""
        widgets = list(self.query(PortfolioTableWidget))
        wide = not (widgets and widgets[0].wide)
        for widget in widgets:
            widget.set_wide(wide)

    def action_toggle_news(self) -> None:
        try:
            widget = self.query_one(NewsFeedWidget)
            widget.display = not widget.display
        except NoMatches:
            pass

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

            quote = self._snap.quote(bond_pos.symbol)
            self.push_screen(
                BondDetailScreen(
                    bond_pos, quote if isinstance(quote, BondQuote) else None
                )
            )
            return
        self.push_screen(StockDetailScreen(meta.symbol))
