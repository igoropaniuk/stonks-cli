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
from stonks_cli.forms import (
    CashFormScreen,
    ConfirmScreen,
    EquityFormScreen,
    TypeSelectScreen,
    WatchFormScreen,
)
from stonks_cli.models import Portfolio
from stonks_cli.portfolio_table import ROW_KIND_LABELS, RowKind, RowMeta
from stonks_cli.storage import PortfolioConflictError, PortfolioStore
from stonks_cli.widgets import TOTAL_ROW_KEY, PortfolioTableWidget

logger = logging.getLogger(__name__)

_AddFormFactory = Callable[[], Any]
_ActiveSelection = tuple[Portfolio, int, str, RowMeta]
_ScreenCallback = Callable[[Any], None]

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

    if TYPE_CHECKING:

        def _show_error(self, msg: str) -> None: ...

        def _populate_tables(self) -> None: ...

        def _refresh_prices(self) -> object: ...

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
