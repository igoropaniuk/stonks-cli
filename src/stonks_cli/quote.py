"""Market quote for one symbol, shared by every portfolio view.

Kept apart from :mod:`stonks_cli.market` so price sources such as the bond
fetcher can subclass :class:`Quote` without importing the whole pipeline.
"""

import math
from dataclasses import dataclass

from stonks_cli.market_session import Session


def daily_change_pct(last: float, prev: float | None, session: str) -> float | None:
    """Return the daily change as a percentage, or None when it cannot be computed.

    Returns None when *prev* is absent/zero or the market session is 'closed'.
    """
    if prev is None or prev == 0 or session in (Session.CLOSED, Session.STALE):
        return None
    return (last - prev) / prev * 100


def daily_change_abs(
    last: float | None, prev: float | None, session: str
) -> float | None:
    """Return the daily change in price units, or None when it cannot be computed.

    Returns None when either price is absent or the market session is
    'closed' or 'stale'.
    """
    if last is None or prev is None or session in (Session.CLOSED, Session.STALE):
        return None
    return last - prev


def finite(value: object) -> float | None:
    """Return *value* as a float, or None for None, NaN, infinity and non-numbers.

    The one check for numbers from a data source (Yahoo, CoinGecko,
    Treasury): a missing value must read as missing, never as ``nan`` or
    ``inf`` on screen.
    """
    if value is None:
        return None
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def valid_price(value: object) -> float | None:
    """Return *value* as a price, or None unless it is finite and above zero.

    A zero price is a missing quote, not a free asset: Yahoo and CoinGecko
    both report missing data that way at times.
    """
    f = finite(value)
    return f if f is not None and f > 0 else None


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

    @property
    def source_label(self) -> str | None:
        """Where the price comes from, when it is not the exchange; see
        :class:`~stonks_cli.bond_fetcher.BondQuote`."""
        return None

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
