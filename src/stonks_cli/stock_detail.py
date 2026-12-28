"""Stock detail data model, format helpers, and fetcher."""

import logging
import math
import zoneinfo
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

import yfinance as yf

from stonks_cli.yf_session import yf_session

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _finite(value) -> float | None:
    """Convert *value* to float, returning None for None/NaN/inf."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def _period_to_month(period: str) -> str:
    """Convert '0m', '-1m', '-2m' etc. to 'Mar 2026' style labels."""
    try:
        offset = int(period.replace("m", ""))
    except (ValueError, AttributeError) as exc:
        logger.debug("Cannot parse period %r: %s", period, exc)
        return period
    today = datetime.now(tz=zoneinfo.ZoneInfo("UTC"))
    # Shift month by offset, handling year boundaries
    month = today.month + offset
    year = today.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    return datetime(year, month, 1).strftime("%b %Y")


def _fmt_price(v) -> str:
    f = _finite(v)
    return f"{f:.2f}" if f is not None else "N/A"


def _fmt_bid_ask(price, size) -> str:
    p = _finite(price)
    s = _finite(size)
    if p is None:
        return "N/A"
    size_str = f" x {int(s)}" if s is not None else ""
    return f"{p:.2f}{size_str}"


def _fmt_range(low, high) -> str:
    lo = _finite(low)
    hi = _finite(high)
    if lo is None or hi is None:
        return "N/A"
    return f"{lo:.2f} - {hi:.2f}"


def _fmt_int(v) -> str:
    f = _finite(v)
    return f"{int(f):,}" if f is not None else "N/A"


def _fmt_large(v) -> str:
    f = _finite(v)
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
    f = _finite(v)
    return f"{f:.{places}f}" if f is not None else "N/A"


def _fmt_pct(v) -> str:
    f = _finite(v)
    return f"{f * 100:.2f}%" if f is not None else "N/A"


def _fmt_date(ts) -> str:
    """Format a Unix timestamp as a local date like ``Apr 30, 2025``."""
    f = _finite(ts)
    if f is None:
        return "N/A"
    return datetime.fromtimestamp(int(f)).strftime("%b %d, %Y")


def _fmt_dividend(rate, yld) -> str:
    r = _finite(rate)
    y = _finite(yld)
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


def _earnings_ts(start, plain) -> float | None:
    """Return the earnings start date when Yahoo has one, else the plain date."""
    return _finite(start) or _finite(plain)


def _fmt_earnings(start, plain) -> str:
    return _fmt_date(_earnings_ts(start, plain))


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


def _raw_values(info: Mapping, rows: tuple[DetailRow, ...]) -> dict[str, float | None]:
    """Return the finite value of every key *rows* show, None when missing."""
    return {key: _finite(info.get(key)) for row in rows for key in row.keys}


def format_rows(
    values: Mapping[str, float | None], rows: tuple[DetailRow, ...]
) -> list[tuple[str, str]]:
    """Return ``(label, text)`` for each of *rows* that *values* has data for."""
    return [
        (row.label, row.fmt(*(values.get(k) for k in row.keys)))
        for row in rows
        if any(k in values for k in row.keys)
    ]


def _cell(df, row, column: str) -> float | None:
    """Return the finite value at *row*, *column* of *df*; None if the column is absent.

    Yahoo leaves out a column when no row has a value for it.
    """
    return _finite(df.loc[row, column]) if column in df.columns else None


def _fiscal_quarter(ts) -> str:
    """Convert a pandas Timestamp to a fiscal quarter label like 'Q1 FY25'."""
    month = ts.month
    year = ts.year
    q = (month - 1) // 3 + 1
    return f"Q{q} FY{year % 100}"


def fmt_return(pct: float | None) -> str:
    """Format a trailing return in percent, e.g. ``+ 8.14%``."""
    if pct is None:
        return "N/A"
    sign = "+ " if pct >= 0 else "- "
    return f"{sign}{abs(pct):.2f}%"


def _trailing_return(hist) -> float | None:
    """Return the trailing total return in percent of a price history."""
    if hist is None or hist.empty:
        return None
    try:
        # yfinance sometimes returns trailing rows with ``NaN`` ``Close``
        # for an incomplete current session.  Drop NaN rows before reading
        # the endpoints so a missing last close doesn't make the trailing
        # return render as ``- nan%`` in the UI.
        closes = hist["Close"].dropna()
        if len(closes) < 2:
            return None
        first = float(closes.iloc[0])
        last = float(closes.iloc[-1])
        # ``isfinite`` (rather than just ``isnan``) also rejects ``±inf``
        # so a stray infinite close doesn't render as ``- inf%`` -- matches
        # the convention already used by ``_finite`` above.
        if first == 0 or not math.isfinite(first) or not math.isfinite(last):
            return None
        return (last - first) / first * 100
    except (KeyError, IndexError, TypeError):
        return None


def _calc_performance(
    symbol: str,
) -> dict[str, tuple[float | None, float | None]]:
    """Compute trailing returns in percent for *symbol* vs S&P 500 (^GSPC).

    Returns a dict like ``{"YTD Return": (8.14, -3.08), ...}``.
    """
    periods = {
        "YTD Return": "ytd",
        "1-Year Return": "1y",
        "3-Year Return": "3y",
        "5-Year Return": "5y",
    }
    result: dict[str, tuple[float | None, float | None]] = {}
    try:
        stock_ticker = yf.Ticker(symbol, session=yf_session())
        sp_ticker = yf.Ticker("^GSPC", session=yf_session())
        for label, period in periods.items():
            stock_hist = stock_ticker.history(period=period)
            sp_hist = sp_ticker.history(period=period)
            result[label] = (_trailing_return(stock_hist), _trailing_return(sp_hist))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Performance calculation failed for %s: %s", symbol, exc)
    return result


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class StockDetail:
    """Comprehensive detail data for a single stock."""

    symbol: str
    name: str  # full company/fund name
    # Performance overview (trailing returns vs S&P 500)
    # label -> (stock return, S&P 500 return) in percent; None if unknown
    performance: dict[str, tuple[float | None, float | None]]
    # Price history per period: label -> (dates, closes)
    price_histories: dict[str, tuple[list[str], list[float]]]
    # Raw values keyed as in yfinance's Ticker.info; see SUMMARY_ROWS
    summary: dict[str, float | None]
    # Earnings trends (quarterly)
    eps_quarters: list[str]
    eps_actual: list[float | None]
    eps_estimate: list[float | None]
    eps_diff: list[float | None]
    next_earnings_date: float | None  # Unix timestamp
    next_eps_estimate: float | None
    # Revenue vs Earnings (quarterly)
    rev_quarters: list[str]
    rev_values: list[float]
    earn_values: list[float]
    # Analyst
    price_targets: dict[str, float]
    recommendations: list[dict[str, int | str]]
    recommendation_key: str
    num_analysts: int
    # Statistics: raw values, see VALUATION_ROWS and FINANCIAL_ROWS
    valuation: dict[str, float | None]
    financials: dict[str, float | None]

    def summary_rows(self) -> list[tuple[str, str]]:
        """Return the financial summary as ``(label, text)`` rows."""
        return format_rows(self.summary, SUMMARY_ROWS)

    def valuation_rows(self) -> list[tuple[str, str]]:
        """Return the valuation measures as ``(label, text)`` rows."""
        return format_rows(self.valuation, VALUATION_ROWS)

    def financial_rows(self) -> list[tuple[str, str]]:
        """Return the financial highlights as ``(label, text)`` rows."""
        return format_rows(self.financials, FINANCIAL_ROWS)


# ---------------------------------------------------------------------------
# Fetcher
# ---------------------------------------------------------------------------


class StockDetailFetcher:
    """Fetches comprehensive detail data for a single stock ticker."""

    @staticmethod
    def _fetch_price_histories(
        t: yf.Ticker,
        symbol: str,
    ) -> dict[str, tuple[list[str], list[float]]]:
        chart_periods = {
            "1 Day": ("1d", "5m"),
            "1 Month": ("1mo", None),
            "1 Year": ("1y", None),
            "5 Years": ("5y", None),
        }
        result: dict[str, tuple[list[str], list[float]]] = {}
        for label, (period, interval) in chart_periods.items():
            try:
                kw: dict[str, str] = {"period": period}
                if interval:
                    kw["interval"] = interval
                h = t.history(**kw)
                if h is not None and not h.empty:
                    fmt = "%H:%M" if interval else "%Y-%m-%d"
                    # Filter out NaN/inf values that would crash plotext
                    h_finite = h[h["Close"].apply(_finite).notna()]
                    if not h_finite.empty:
                        result[label] = (
                            h_finite.index.strftime(fmt).tolist(),
                            h_finite["Close"].astype(float).tolist(),
                        )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Cannot fetch price history for %s (%s): %s", symbol, period, exc
                )
        return result

    @staticmethod
    def _fetch_summary(info: dict) -> dict[str, float | None]:
        return _raw_values(info, SUMMARY_ROWS)

    @staticmethod
    def _fetch_earnings(
        t: yf.Ticker, symbol: str, earnings_date: float | None
    ) -> tuple[
        list[str],
        list[float | None],
        list[float | None],
        list[float | None],
        float | None,
        float | None,
    ]:
        eps_quarters: list[str] = []
        eps_actual: list[float | None] = []
        eps_estimate: list[float | None] = []
        eps_diff: list[float | None] = []
        try:
            eh = t.earnings_history
            if eh is not None and not eh.empty:
                for q_ts in eh.index:
                    eps_quarters.append(_fiscal_quarter(q_ts))
                    eps_actual.append(_cell(eh, q_ts, "epsActual"))
                    eps_estimate.append(_cell(eh, q_ts, "epsEstimate"))
                    eps_diff.append(_cell(eh, q_ts, "epsDifference"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cannot fetch earnings history for %s: %s", symbol, exc)

        next_eps_estimate: float | None = None
        try:
            ee = t.earnings_estimate
            if ee is not None and not ee.empty and "0q" in ee.index:
                next_eps_estimate = _finite(ee.loc["0q", "avg"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cannot fetch EPS estimate for %s: %s", symbol, exc)

        return (
            eps_quarters,
            eps_actual,
            eps_estimate,
            eps_diff,
            earnings_date,
            next_eps_estimate,
        )

    @staticmethod
    def _fetch_revenue(
        t: yf.Ticker,
        symbol: str,
    ) -> tuple[list[str], list[float], list[float]]:
        rev_quarters: list[str] = []
        rev_values: list[float] = []
        earn_values: list[float] = []
        try:
            qinc = t.quarterly_income_stmt
            if qinc is not None and not qinc.empty:
                cols = list(reversed(qinc.columns))[:5]
                for col in cols:
                    rev_quarters.append(_fiscal_quarter(col))
                    rev = (
                        _finite(qinc.loc["Total Revenue", col])
                        if "Total Revenue" in qinc.index
                        else None
                    )
                    earn = (
                        _finite(qinc.loc["Net Income", col])
                        if "Net Income" in qinc.index
                        else None
                    )
                    rev_values.append((rev or 0.0) / 1e9)
                    earn_values.append((earn or 0.0) / 1e9)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cannot fetch revenue data for %s: %s", symbol, exc)
        return rev_quarters, rev_values, earn_values

    @staticmethod
    def _fetch_analyst(
        t: yf.Ticker, symbol: str, info: dict
    ) -> tuple[dict[str, float], list[dict[str, int | str]], str, int]:
        price_targets: dict[str, float] = {}
        try:
            apt = t.analyst_price_targets
            if isinstance(apt, dict):
                for k in ("current", "low", "mean", "median", "high"):
                    v = _finite(apt.get(k))
                    if v is not None:
                        price_targets[k] = v
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cannot fetch analyst targets for %s: %s", symbol, exc)

        recommendations: list[dict[str, int | str]] = []
        try:
            rs = t.recommendations_summary
            if rs is not None and not rs.empty:
                for _, row in rs.iterrows():
                    recommendations.append(
                        {
                            "period": _period_to_month(str(row.get("period", ""))),
                            "strongBuy": int(row.get("strongBuy", 0)),
                            "buy": int(row.get("buy", 0)),
                            "hold": int(row.get("hold", 0)),
                            "sell": int(row.get("sell", 0)),
                            "strongSell": int(row.get("strongSell", 0)),
                        }
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cannot fetch recommendations for %s: %s", symbol, exc)

        recommendation_key = str(info.get("recommendationKey", "N/A"))
        num_analysts = int(_finite(info.get("numberOfAnalystOpinions")) or 0)
        return price_targets, recommendations, recommendation_key, num_analysts

    @staticmethod
    def _fetch_statistics(
        info: dict,
    ) -> tuple[dict[str, float | None], dict[str, float | None]]:
        return _raw_values(info, VALUATION_ROWS), _raw_values(info, FINANCIAL_ROWS)

    def fetch_stock_detail(self, symbol: str) -> StockDetail:
        """Fetch comprehensive detail for a single ticker."""
        t = yf.Ticker(symbol.upper(), session=yf_session())
        info = t.info if isinstance(t.info, dict) else {}

        performance = _calc_performance(symbol.upper())
        sym = symbol.upper()
        price_histories = self._fetch_price_histories(t, sym)
        summary = self._fetch_summary(info)
        earnings_date = _earnings_ts(*(summary.get(k) for k in EARNINGS_KEYS))
        (
            eps_quarters,
            eps_actual,
            eps_estimate,
            eps_diff,
            next_earnings_date,
            next_eps_estimate,
        ) = self._fetch_earnings(t, sym, earnings_date)
        rev_quarters, rev_values, earn_values = self._fetch_revenue(t, sym)
        price_targets, recommendations, recommendation_key, num_analysts = (
            self._fetch_analyst(t, sym, info)
        )
        valuation, financials_dict = self._fetch_statistics(info)

        return StockDetail(
            symbol=symbol.upper(),
            name=str(info.get("longName") or info.get("shortName") or symbol.upper()),
            performance=performance,
            price_histories=price_histories,
            summary=summary,
            eps_quarters=eps_quarters,
            eps_actual=eps_actual,
            eps_estimate=eps_estimate,
            eps_diff=eps_diff,
            next_earnings_date=next_earnings_date,
            next_eps_estimate=next_eps_estimate,
            rev_quarters=rev_quarters,
            rev_values=rev_values,
            earn_values=earn_values,
            price_targets=price_targets,
            recommendations=recommendations,
            recommendation_key=recommendation_key,
            num_analysts=num_analysts,
            valuation=valuation,
            financials=financials_dict,
        )
