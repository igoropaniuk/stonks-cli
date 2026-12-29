"""The one module that talks to yfinance.

Every Yahoo Finance request goes through here, so each one shares the
session from :func:`~stonks_cli.yf_session.yf_session`, and the numbers
yfinance returns are checked once, on the way in: a price that is NaN,
infinite or zero reads as missing.  Importing yfinance anywhere else is
refused by ruff (``TID251``).
"""

import logging
from collections.abc import Mapping
from typing import Any

import pandas as pd  # type: ignore[import-untyped]
import yfinance as yf

from stonks_cli.exchanges import quote_price_divisor
from stonks_cli.quote import finite, valid_price
from stonks_cli.yf_session import yf_session

logger = logging.getLogger(__name__)


def _ticker(symbol: str) -> yf.Ticker:
    return yf.Ticker(symbol, session=yf_session())


# ``Ticker.info`` fields priced per share in the quote currency, which
# for LSE, JSE and TASE listings is the minor unit (pence, cents, agorot).
_PER_SHARE_PRICE_KEYS = frozenset(
    {
        "currentPrice",
        "regularMarketPrice",
        "previousClose",
        "regularMarketPreviousClose",
        "open",
        "regularMarketOpen",
        "bid",
        "ask",
        "dayLow",
        "dayHigh",
        "regularMarketDayLow",
        "regularMarketDayHigh",
        "fiftyTwoWeekLow",
        "fiftyTwoWeekHigh",
        "fiftyDayAverage",
        "twoHundredDayAverage",
        "targetLowPrice",
        "targetHighPrice",
        "targetMeanPrice",
        "targetMedianPrice",
    }
)
_OHLC = ("Open", "High", "Low", "Close", "Adj Close")
_TARGET_KEYS = ("current", "low", "high", "mean", "median")


class TickerData:
    """One Yahoo ticker's data as plain dicts and DataFrames.

    Per-share prices (price history, quote fields of :meth:`info`, analyst
    targets) are in the major currency unit, as everywhere else in
    stonks-cli: an LSE quote in pence comes back in pounds.  Financial
    statements, which Yahoo reports in the major unit, are left as they
    are.  Each property makes a request; errors propagate.
    """

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol.upper()
        self._t = _ticker(self.symbol)
        self._info: dict[str, Any] | None = None

    @property
    def info(self) -> dict[str, Any]:
        """``Ticker.info`` (fetched once), or an empty dict."""
        if self._info is None:
            raw = self._t.info
            raw = dict(raw) if isinstance(raw, dict) else {}
            divisor = quote_price_divisor(raw.get("currency"))
            if divisor != 1.0:
                for key in _PER_SHARE_PRICE_KEYS & raw.keys():
                    value = finite(raw[key])
                    raw[key] = value / divisor if value is not None else None
            self._info = raw
        return self._info

    @property
    def _divisor(self) -> float:
        return quote_price_divisor(self.info.get("currency"))

    def history(self, **kwargs: Any) -> pd.DataFrame:
        """``Ticker.history(**kwargs)`` with OHLC in the major unit."""
        hist = self._t.history(**kwargs)
        if hist is None or hist.empty:
            return hist
        # The chart response names its own currency.  Reading it makes no
        # request, unlike Ticker.info, which may be rate-limited and would
        # then throw away candles that did arrive.
        meta = self._t.history_metadata
        currency = meta.get("currency") if isinstance(meta, Mapping) else None
        divisor = quote_price_divisor(currency if isinstance(currency, str) else None)
        if divisor != 1.0:
            hist = hist.copy()
            for col in _OHLC:
                if col in hist.columns:
                    hist[col] = hist[col] / divisor
        return hist

    @property
    def earnings_history(self) -> pd.DataFrame | None:
        return self._t.earnings_history

    @property
    def earnings_estimate(self) -> pd.DataFrame | None:
        return self._t.earnings_estimate

    @property
    def quarterly_income_stmt(self) -> pd.DataFrame | None:
        return self._t.quarterly_income_stmt

    @property
    def recommendations_summary(self) -> pd.DataFrame | None:
        return self._t.recommendations_summary

    @property
    def analyst_price_targets(self) -> dict[str, Any]:
        """Analyst targets per share (``current``, ``low``, ...), major unit."""
        raw = self._t.analyst_price_targets
        targets = dict(raw) if isinstance(raw, dict) else {}
        divisor = self._divisor
        if divisor != 1.0:
            for key in _TARGET_KEYS:
                if key in targets:
                    value = finite(targets[key])
                    targets[key] = value / divisor if value is not None else None
        return targets


def _download(tickers: list[str], **kwargs: Any) -> pd.DataFrame:
    """Call ``yf.download`` on the shared session; errors propagate."""
    return yf.download(tickers=tickers, progress=False, session=yf_session(), **kwargs)


def download_close(
    symbols: list[str],
    *,
    period: str | None = None,
    start: str | None = None,
    end: str | None = None,
    description: str = "price",
    auto_adjust: bool = True,
    interval: str | None = None,
    prepost: bool = False,
) -> pd.DataFrame | None:
    """Batch-download *symbols* and return the ``Close`` DataFrame, or ``None``.

    Each caller extracts and interprets the per-symbol series itself.

    Args:
        symbols: Already-normalised ticker list passed directly to yfinance.
        period: yfinance period string (e.g. ``"1d"``, ``"5d"``); or give
            *start* and *end* dates (``"YYYY-MM-DD"``) instead.
        description: Short label used in error log messages.
        auto_adjust: Passed to ``yf.download`` (default True).
        interval: Optional bar interval (e.g. ``"1m"``); omitted when None.
        prepost: Whether to include pre/post-market bars (default False).

    Returns:
        The ``Close`` DataFrame (always a DataFrame, never a Series), or
        ``None`` if the download failed or returned an empty result.
    """
    kw: dict[str, Any] = {"auto_adjust": auto_adjust}
    if period is not None:
        kw["period"] = period
    if start is not None:
        kw["start"], kw["end"] = start, end
    # threads=False: yfinance's worker threads each open their own curl
    # handle and SQLite connection.
    kw["threads"] = False
    if interval is not None:
        kw["interval"] = interval
    if prepost:
        kw["prepost"] = True
    try:
        data = _download(symbols, **kw)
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
    t = _ticker(symbol.upper())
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
    meta = _ticker(symbol).get_history_metadata()
    exchange = meta.get("exchangeName")
    currency = meta.get("currency")
    return (
        exchange if isinstance(exchange, str) else None,
        currency if isinstance(currency, str) else None,
    )


def ticker_news(symbol: str) -> list[dict[str, Any]]:
    """Return the raw ``Ticker.news`` articles for *symbol*; errors propagate."""
    return _ticker(symbol).news or []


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
