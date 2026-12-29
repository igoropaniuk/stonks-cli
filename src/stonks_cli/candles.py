"""OHLCV candles and bid/ask for the candle chart, fetched from Yahoo.

Nothing here knows about Textual: the chart screen calls these from its
worker threads and draws what they return.
"""

import bisect
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from stonks_cli import yahoo
from stonks_cli.quote import valid_price

logger = logging.getLogger(__name__)

# Intervals for which Yahoo returns bars for arbitrary past dates (so a
# window can be centred on a date).  1h supports up to ~730 days back;
# daily and weekly bars are unlimited.
HISTORICAL_INTERVALS = {"1h", "1d", "1wk"}

# How many days of bars Yahoo keeps per intraday interval.  Intervals not
# listed have effectively unlimited history.
INTERVAL_RETENTION_DAYS: dict[str, int] = {
    "1m": 7,
    "2m": 60,
    "5m": 60,
    "15m": 60,
    "1h": 730,
}


@dataclass
class CandleData:
    """OHLCV candles in date order, plus the latest bid, ask and close."""

    dates: list[str] = field(default_factory=list)
    opens: list[float] = field(default_factory=list)
    highs: list[float] = field(default_factory=list)
    lows: list[float] = field(default_factory=list)
    closes: list[float] = field(default_factory=list)
    volumes: list[float] = field(default_factory=list)
    bid: float | None = None
    ask: float | None = None
    last: float | None = None

    def __len__(self) -> int:
        return len(self.dates)

    def _ohlcv_fields(self) -> tuple[list, list, list, list, list, list]:
        """Return all six OHLCV list fields as a tuple."""
        return self.dates, self.opens, self.highs, self.lows, self.closes, self.volumes

    def window(self, start: int, end: int) -> "CandleData":
        """Return the candles ``start:end`` (without bid, ask or last)."""
        return CandleData(
            dates=self.dates[start:end],
            opens=self.opens[start:end],
            highs=self.highs[start:end],
            lows=self.lows[start:end],
            closes=self.closes[start:end],
            volumes=self.volumes[start:end],
        )

    def prepend(self, other: "CandleData", n: int) -> None:
        """Prepend the first *n* candles from *other*."""
        for mine, theirs in zip(self._ohlcv_fields(), other._ohlcv_fields()):
            mine[:0] = theirs[:n]

    def append_from(self, candles: list[tuple]) -> None:
        """Append pre-filtered candle tuples ``(date, o, h, l, c, v)``."""
        if not candles:
            return
        for mine, values in zip(self._ohlcv_fields(), zip(*candles)):
            mine += list(values)

    def prepend_older(self, other: "CandleData") -> int:
        """Prepend the candles of *other* dated before ours; return how many."""
        if not self.dates:
            return 0
        n = sum(1 for d in other.dates if d < self.dates[0])
        if n:
            self.prepend(other, n)
        return n

    def append_newer(self, other: "CandleData") -> int:
        """Append the candles of *other* dated after ours; return how many."""
        if not self.dates:
            return 0
        last = self.dates[-1]
        newer = [c for c in zip(*other._ohlcv_fields()) if c[0] > last]
        self.append_from(newer)
        return len(newer)


def fetch_candles(
    symbol: str,
    period: str,
    interval: str,
    start: str | None = None,
    end: str | None = None,
) -> CandleData:
    """Fetch *symbol*'s candles for *period*, or between *start* and *end*."""
    ticker = yahoo.TickerData(symbol)
    if start and end:
        hist = ticker.history(start=start, end=end, interval=interval)
    else:
        hist = ticker.history(period=period, interval=interval)

    data = CandleData()
    if hist.empty:
        return data

    data.dates = [ts.strftime("%Y-%m-%d %H:%M") for ts in hist.index]
    data.opens = hist["Open"].astype(float).tolist()
    data.highs = hist["High"].astype(float).tolist()
    data.lows = hist["Low"].astype(float).tolist()
    data.closes = hist["Close"].astype(float).tolist()
    data.volumes = (
        hist["Volume"].astype(float).tolist()
        if "Volume" in hist.columns
        else [0.0] * len(hist)
    )

    if data.closes:
        data.last = data.closes[-1]

    return data


def fetch_bid_ask(symbol: str) -> tuple[float | None, float | None]:
    """Fetch the current bid and ask of *symbol*; either may be None.

    This is a separate, slow call (Yahoo serves it from another endpoint),
    so the chart makes it on its own timer rather than with every refresh.
    """
    try:
        info = yahoo.TickerData(symbol).info
        return valid_price(info.get("bid")), valid_price(info.get("ask"))
    except Exception:  # noqa: BLE001
        logger.debug("Failed to fetch bid/ask for %s", symbol)
        return None, None


def closest_date_index(dates: list[str], target: str) -> int:
    """Return the index of the date closest to *target* (bisect on sorted dates)."""
    idx = bisect.bisect_left(dates, target)
    if idx == 0:
        return 0
    if idx >= len(dates):
        return len(dates) - 1
    # Return whichever neighbour is lexicographically closer
    if (target >= dates[idx - 1]) and (target <= dates[idx]):
        return idx - 1 if (target < dates[idx]) else idx
    return idx


def _day(date: str) -> datetime:
    return datetime.strptime(date[:10], "%Y-%m-%d")


def _iso(day: datetime) -> str:
    return day.strftime("%Y-%m-%d")


def centred_window(target: str, span_days: int) -> tuple[str, str]:
    """Return the start and (exclusive) end of *span_days* around *target*."""
    day = _day(target)
    half = timedelta(days=span_days // 2)
    return _iso(day - half), _iso(day + half + timedelta(days=1))


def window_before(first: str, span_days: int) -> tuple[str, str]:
    """Return the *span_days* that end where candles dated *first* begin."""
    # Yahoo's end is exclusive, so the first day itself is the end: no
    # one-day gap, and no repeat of the first candle.
    end = _day(first)
    return _iso(end - timedelta(days=span_days)), _iso(end)


def window_after(last: str, span_days: int) -> tuple[str, str]:
    """Return the *span_days* that start on the day of the candle *last*."""
    # Starting on the last day keeps that day's later intraday candles;
    # append_newer drops the ones already shown.
    start = _day(last)
    return _iso(start), _iso(start + timedelta(days=span_days))
