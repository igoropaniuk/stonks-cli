"""Market quote for one symbol, shared by every portfolio view.

Kept apart from :mod:`stonks_cli.market` so price sources such as the bond
fetcher can subclass :class:`Quote` without importing the whole pipeline.
"""

from dataclasses import dataclass

from stonks_cli.market_session import Session
from stonks_cli.models import daily_change_abs, daily_change_pct


@dataclass(frozen=True)
class Quote:
    """Market data for one symbol, as of one snapshot.

    Attributes:
        price: Last price in the major currency unit; None when no source
            priced the symbol.
        prev_close: Previous close in the same unit as *price*.
        session: The :class:`Session` the price comes from.
        exchange: Exchange code from yfinance.
    """

    price: float | None = None
    prev_close: float | None = None
    session: str = Session.REGULAR
    exchange: str | None = None

    def change_abs(self) -> float | None:
        """Return today's change in price units, or None."""
        return daily_change_abs(self.price, self.prev_close, self.session)

    def change_pct(self) -> float | None:
        """Return today's change in percent, or None."""
        if self.price is None:
            return None
        return daily_change_pct(self.price, self.prev_close, self.session)


# Returned for a symbol the snapshot knows nothing about.
NO_QUOTE = Quote()
