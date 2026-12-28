"""Shared builders for tests."""

from typing import Any

from stonks_cli.app import PortfolioApp
from stonks_cli.market import MarketSnapshot
from stonks_cli.market_session import Session
from stonks_cli.quote import Quote


def snapshot_from_maps(
    prices: dict[str, float] | None = None,
    sessions: dict[str, str] | None = None,
    prev_closes: dict[str, float] | None = None,
    exchange_codes: dict[str, str] | None = None,
    forex_rates: dict[str, dict[str, float]] | None = None,
) -> MarketSnapshot:
    """Build a snapshot from per-field maps keyed by symbol."""
    prices = prices or {}
    sessions = sessions or {}
    prev_closes = prev_closes or {}
    exchange_codes = exchange_codes or {}
    symbols = (
        prices.keys() | sessions.keys() | prev_closes.keys() | exchange_codes.keys()
    )
    quotes = {
        sym: Quote(
            price=prices.get(sym),
            prev_close=prev_closes.get(sym),
            session=sessions.get(sym, Session.REGULAR),
            exchange=exchange_codes.get(sym),
        )
        for sym in symbols
    }
    return MarketSnapshot(quotes=quotes, forex_rates=forex_rates or {})


_MAP_ARGS = ("prices", "sessions", "prev_closes", "forex_rates")


def make_app(*args: Any, **kwargs: Any) -> PortfolioApp:
    """Build a PortfolioApp, taking prices and rates as per-field maps."""
    maps = {k: kwargs.pop(k) for k in _MAP_ARGS if k in kwargs}
    if maps:
        kwargs["snapshot"] = snapshot_from_maps(**maps)
    return PortfolioApp(*args, **kwargs)
