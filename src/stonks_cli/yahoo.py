"""The one module that talks to yfinance.

Every Yahoo Finance request goes through here, so each one shares the
session from :func:`~stonks_cli.yf_session.yf_session`, and the numbers
yfinance returns are checked once, on the way in: a price that is NaN,
infinite or zero reads as missing.  Importing yfinance anywhere else is
refused by ruff (``TID251``).
"""

import logging
from typing import Any

import pandas as pd  # type: ignore[import-untyped]
import yfinance as yf

from stonks_cli.quote import valid_price
from stonks_cli.yf_session import yf_session

logger = logging.getLogger(__name__)

# For type hints in modules that read many Ticker attributes (the detail
# screen); construct one with :func:`ticker`.
Ticker = yf.Ticker


def ticker(symbol: str) -> yf.Ticker:
    """Return a yfinance ``Ticker`` for *symbol* on the shared session."""
    return yf.Ticker(symbol, session=yf_session())


def info(symbol: str) -> dict[str, Any]:
    """Return ``Ticker.info`` for *symbol*, or an empty dict if Yahoo has none."""
    data = ticker(symbol).info
    return data if isinstance(data, dict) else {}


def download(tickers: list[str], **kwargs: Any) -> pd.DataFrame:
    """Call ``yf.download`` on the shared session; errors propagate."""
    return yf.download(tickers=tickers, progress=False, session=yf_session(), **kwargs)


def download_close(
    symbols: list[str],
    *,
    period: str,
    description: str = "price",
    auto_adjust: bool = True,
    interval: str | None = None,
    prepost: bool = False,
) -> pd.DataFrame | None:
    """Batch-download *symbols* and return the ``Close`` DataFrame, or ``None``.

    Each caller extracts and interprets the per-symbol series itself.

    Args:
        symbols: Already-normalised ticker list passed directly to yfinance.
        period: yfinance period string (e.g. ``"1d"``, ``"5d"``).
        description: Short label used in error log messages.
        auto_adjust: Passed to ``yf.download`` (default True).
        interval: Optional bar interval (e.g. ``"1m"``); omitted when None.
        prepost: Whether to include pre/post-market bars (default False).

    Returns:
        The ``Close`` DataFrame (always a DataFrame, never a Series), or
        ``None`` if the download failed or returned an empty result.
    """
    kw: dict[str, Any] = {"period": period, "auto_adjust": auto_adjust}
    # threads=False: yfinance's worker threads each open their own curl
    # handle and SQLite connection.
    kw["threads"] = False
    if interval is not None:
        kw["interval"] = interval
    if prepost:
        kw["prepost"] = True
    try:
        data = download(symbols, **kw)
    except Exception as exc:  # noqa: BLE001
        logger.error("%s download failed for %s: %s", description, symbols, exc)
        return None
    if data.empty:
        return None
    close = data["Close"]
    # yfinance returns a Series (not a DataFrame) when a single ticker is
    # requested and the result has no MultiIndex.  Normalise so callers can
    # always assume a DataFrame.
    if isinstance(close, pd.Series):
        close = close.to_frame(name=symbols[0])
    return close


def last_price(symbol: str) -> float | None:
    """Return the latest price of *symbol* from a one-symbol request.

    Stands in for ``Ticker.fast_info.last_price``, deprecated in yfinance
    1.9: its warning fired on every call and made up most of the log.
    While the market is open, Yahoo's daily bar for today carries the
    current price, so this is the latest price, not only yesterday's close.

    Like ``last_price``, a latest bar without a close (or no bars at all)
    falls back to the quote's ``regularMarketPrice`` from the same
    request's metadata; only then is an older close used.  Returns None
    when Yahoo has no usable price.
    """
    t = ticker(symbol.upper())
    # keepna: a dropped trailing row would hide that the latest close is
    # missing and return an older one ahead of the quote.
    hist = t.history(period="5d", auto_adjust=False, keepna=True)
    closes = (
        hist["Close"]
        if hist is not None and "Close" in hist
        else pd.Series(dtype=float)
    )
    if not closes.empty:
        latest = valid_price(closes.iloc[-1])
        if latest is not None:
            return latest
    # get_history_metadata() reuses the metadata of the request above.
    quote = valid_price(t.get_history_metadata().get("regularMarketPrice"))
    if quote is not None:
        return quote
    for value in reversed(closes.dropna().tolist()):
        older = valid_price(value)
        if older is not None:
            return older
    return None


def quote_metadata(symbol: str) -> tuple[str | None, str | None]:
    """Return ``(exchange code, quote currency)`` for *symbol*.

    Both come from the price-history metadata (one five-day daily
    request).  Not ``fast_info``: yfinance 1.9 deprecates it and warns on
    every access.  Unknown tickers have no metadata; non-string values
    from odd tickers read as None.
    """
    meta = ticker(symbol).get_history_metadata()
    exchange = meta.get("exchangeName")
    currency = meta.get("currency")
    return (
        exchange if isinstance(exchange, str) else None,
        currency if isinstance(currency, str) else None,
    )


def ticker_news(symbol: str) -> list[dict[str, Any]]:
    """Return the raw ``Ticker.news`` articles for *symbol*; errors propagate."""
    return ticker(symbol).news or []


def search_news(query: str, count: int) -> list[dict[str, Any]]:
    """Return up to *count* raw news articles from Yahoo's search API."""
    return (
        yf.Search(
            query,
            max_results=0,
            news_count=count,
            lists_count=0,
            include_cb=False,
            recommended=0,
            session=yf_session(),
        ).news
        or []
    )
