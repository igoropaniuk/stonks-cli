"""Textual-only building blocks shared by the dashboard's screens."""

import logging
from collections.abc import Callable
from typing import Any

from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.message_pump import NoActiveAppError
from textual.widget import Widget
from textual.widgets import Static

logger = logging.getLogger(__name__)

_SHUTDOWN_ERRORS = {"App is not running", "no running event loop"}


def kv_row(container: Widget, label: str, value: str) -> None:
    """Mount a single label/value row into *container*."""
    row = Horizontal(classes="kv-row")
    container.mount(row)
    row.mount(Static(label, classes="kv-label"))
    row.mount(Static(value, classes="kv-value"))


# ---------------------------------------------------------------------------
# Shared CSS for detail-style screens (StockDetailScreen, BacktestScreen)
# ---------------------------------------------------------------------------

DETAIL_SCREEN_CSS = """
.section-title {
    padding: 1 1 0 1;
    text-style: bold;
    color: $accent;
}
.summary-grid {
    height: auto;
    padding: 0 1;
}
.summary-col {
    width: 1fr;
    height: auto;
}
.kv-row {
    height: 1;
    padding: 0 1;
}
.kv-label {
    width: 30;
    color: $text-muted;
}
.kv-value {
    width: 1fr;
    text-style: bold;
}
#loading {
    height: 3;
    content-align: center middle;
}
#error-msg {
    padding: 1;
    color: $error;
}
"""


# ---------------------------------------------------------------------------
# Scroll navigation bindings and actions shared across detail screens
# ---------------------------------------------------------------------------

SCROLL_BINDINGS = [
    Binding("escape", "app.pop_screen", "Back"),
    Binding("q", "app.pop_screen", "Back", priority=True),
    Binding("up", "scroll_up", "Scroll Up", show=True),
    Binding("down", "scroll_down", "Scroll Down", show=True),
    Binding("pageup", "page_up", "Page Up", show=True),
    Binding("pagedown", "page_down", "Page Down", show=True),
]


class ScrollableScreenMixin:
    """Mixin providing scroll/page actions for a screen with a VerticalScroll.

    Subclasses must set ``_scroll_id`` (the CSS id of the VerticalScroll
    container, e.g. ``"detail-scroll"`` or ``"bt-scroll"``).
    """

    _scroll_id: str = "scroll"

    def _scroll(self) -> VerticalScroll:
        return self.query_one(f"#{self._scroll_id}", VerticalScroll)  # type: ignore[attr-defined]

    def action_scroll_up(self) -> None:
        self._scroll().scroll_up()

    def action_scroll_down(self) -> None:
        self._scroll().scroll_down()

    def action_page_up(self) -> None:
        self._scroll().scroll_page_up()

    def action_page_down(self) -> None:
        self._scroll().scroll_page_down()


class ThreadGuardMixin:
    """Mixin that provides a shutdown-safe ``call_from_thread`` helper.

    Worker threads may finish during app shutdown, at which point
    ``call_from_thread`` raises either ``RuntimeError("App is not running")``
    or ``NoActiveAppError``.  Both are treated as harmless no-ops.

    Works for both :class:`textual.app.App` subclasses (where ``self.app``
    returns ``self``) and :class:`textual.screen.Screen` subclasses.
    """

    def _call_from_thread_if_running(self, fn: Callable[..., Any], *args: Any) -> bool:
        """Call *fn* on the Textual event loop from a worker thread.

        Returns ``True`` if the call was dispatched, ``False`` if the app was
        already shutting down.
        """
        try:
            self.app.call_from_thread(fn, *args)  # type: ignore[attr-defined]
        except NoActiveAppError:
            logger.debug(
                "Skipping UI callback %s: no active app",
                getattr(fn, "__name__", repr(fn)),
            )
            return False
        except RuntimeError as exc:
            if not exc.args or exc.args[0] not in _SHUTDOWN_ERRORS:
                raise
            logger.debug(
                "Skipping UI callback %s: app is shutting down",
                getattr(fn, "__name__", repr(fn)),
            )
            return False
        return True
