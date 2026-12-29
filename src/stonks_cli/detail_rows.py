"""Rows of the stock detail tables: which Yahoo fields each shows, and how.

:class:`~stonks_cli.stock_detail.StockDetailFetcher` keeps the fields these
rows name; the dashboard and ``stonks detail`` turn them into text here.
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import NamedTuple

from stonks_cli.quote import finite


def _fmt_price(v) -> str:
    f = finite(v)
    return f"{f:.2f}" if f is not None else "N/A"


def _fmt_bid_ask(price, size) -> str:
    p = finite(price)
    s = finite(size)
    if p is None:
        return "N/A"
    size_str = f" x {int(s)}" if s is not None else ""
    return f"{p:.2f}{size_str}"


def _fmt_range(low, high) -> str:
    lo = finite(low)
    hi = finite(high)
    if lo is None or hi is None:
        return "N/A"
    return f"{lo:.2f} - {hi:.2f}"


def _fmt_int(v) -> str:
    f = finite(v)
    return f"{int(f):,}" if f is not None else "N/A"


def _fmt_large(v) -> str:
    f = finite(v)
    if f is None:
        return "N/A"
    af = abs(f)
    if af >= 1e12:
        return f"{f / 1e12:.2f}T"
    if af >= 1e9:
        return f"{f / 1e9:.2f}B"
    if af >= 1e6:
        return f"{f / 1e6:.2f}M"
    return f"{f:,.0f}"


def _fmt_dec(v, places: int = 2) -> str:
    f = finite(v)
    return f"{f:.{places}f}" if f is not None else "N/A"


def _fmt_pct(v) -> str:
    f = finite(v)
    return f"{f * 100:.2f}%" if f is not None else "N/A"


def _fmt_date(ts) -> str:
    """Format a Unix timestamp as a local date like ``Apr 30, 2025``."""
    f = finite(ts)
    if f is None:
        return "N/A"
    return datetime.fromtimestamp(int(f)).strftime("%b %d, %Y")


def _fmt_dividend(rate, yld) -> str:
    r = finite(rate)
    y = finite(yld)
    if r is None or y is None:
        return "N/A"
    return f"{r:.2f} ({y * 100:.2f}%)"


class DetailRow(NamedTuple):
    """One labelled row of a detail table.

    *keys* name the raw values the row shows, as yfinance's ``Ticker.info``
    calls them; *fmt* takes those values in order and returns the cell text.
    """

    label: str
    keys: tuple[str, ...]
    fmt: Callable[..., str]


def earnings_ts(start, plain) -> float | None:
    """Return the earnings start date when Yahoo has one, else the plain date."""
    return finite(start) or finite(plain)


def _fmt_earnings(start, plain) -> str:
    return _fmt_date(earnings_ts(start, plain))


EARNINGS_KEYS = ("earningsTimestampStart", "earningsTimestamp")

SUMMARY_ROWS = (
    DetailRow("Previous Close", ("previousClose",), _fmt_price),
    DetailRow("Open", ("open",), _fmt_price),
    DetailRow("Bid", ("bid", "bidSize"), _fmt_bid_ask),
    DetailRow("Ask", ("ask", "askSize"), _fmt_bid_ask),
    DetailRow("Day's Range", ("dayLow", "dayHigh"), _fmt_range),
    DetailRow("52 Week Range", ("fiftyTwoWeekLow", "fiftyTwoWeekHigh"), _fmt_range),
    DetailRow("Volume", ("volume",), _fmt_int),
    DetailRow("Avg. Volume", ("averageVolume",), _fmt_int),
    DetailRow("Market Cap (intraday)", ("marketCap",), _fmt_large),
    DetailRow("Beta (5Y Monthly)", ("beta",), _fmt_dec),
    DetailRow("PE Ratio (TTM)", ("trailingPE",), _fmt_dec),
    DetailRow("EPS (TTM)", ("trailingEps",), _fmt_price),
    DetailRow("Earnings Date (est.)", EARNINGS_KEYS, _fmt_earnings),
    DetailRow(
        "Forward Dividend & Yield", ("dividendRate", "dividendYield"), _fmt_dividend
    ),
    DetailRow("Ex-Dividend Date", ("exDividendDate",), _fmt_date),
    DetailRow("1y Target Est", ("targetMeanPrice",), _fmt_price),
)

VALUATION_ROWS = (
    DetailRow("Market Cap", ("marketCap",), _fmt_large),
    DetailRow("Enterprise Value", ("enterpriseValue",), _fmt_large),
    DetailRow("Trailing P/E", ("trailingPE",), _fmt_dec),
    DetailRow("Forward P/E", ("forwardPE",), _fmt_dec),
    DetailRow("PEG Ratio (5yr expected)", ("pegRatio",), _fmt_dec),
    DetailRow("Price/Sales (ttm)", ("priceToSalesTrailing12Months",), _fmt_dec),
    DetailRow("Price/Book (mrq)", ("priceToBook",), _fmt_dec),
    DetailRow("Enterprise Value/Revenue", ("enterpriseToRevenue",), _fmt_dec),
    DetailRow("Enterprise Value/EBITDA", ("enterpriseToEbitda",), _fmt_dec),
)

FINANCIAL_ROWS = (
    DetailRow("Profit Margin", ("profitMargins",), _fmt_pct),
    DetailRow("Return on Assets (ttm)", ("returnOnAssets",), _fmt_pct),
    DetailRow("Return on Equity (ttm)", ("returnOnEquity",), _fmt_pct),
    DetailRow("Revenue (ttm)", ("totalRevenue",), _fmt_large),
    DetailRow("Net Income Avail to Common (ttm)", ("netIncomeToCommon",), _fmt_large),
    DetailRow("Diluted EPS (ttm)", ("trailingEps",), _fmt_price),
    DetailRow("Total Cash (mrq)", ("totalCash",), _fmt_large),
    DetailRow("Total Debt/Equity (mrq)", ("debtToEquity",), _fmt_dec),
)


def format_rows(
    values: Mapping[str, float | None], rows: tuple[DetailRow, ...]
) -> list[tuple[str, str]]:
    """Return ``(label, text)`` for each of *rows* that *values* has data for."""
    return [
        (row.label, row.fmt(*(values.get(k) for k in row.keys)))
        for row in rows
        if any(k in values for k in row.keys)
    ]


def fmt_return(pct: float | None) -> str:
    """Format a trailing return in percent, e.g. ``+ 8.14%``."""
    if pct is None:
        return "N/A"
    sign = "+ " if pct >= 0 else "- "
    return f"{sign}{abs(pct):.2f}%"


def summary_rows(values: Mapping[str, float | None]) -> list[tuple[str, str]]:
    """Return the financial summary as ``(label, text)`` rows."""
    return format_rows(values, SUMMARY_ROWS)


def valuation_rows(values: Mapping[str, float | None]) -> list[tuple[str, str]]:
    """Return the valuation measures as ``(label, text)`` rows."""
    return format_rows(values, VALUATION_ROWS)


def financial_rows(values: Mapping[str, float | None]) -> list[tuple[str, str]]:
    """Return the financial highlights as ``(label, text)`` rows."""
    return format_rows(values, FINANCIAL_ROWS)
