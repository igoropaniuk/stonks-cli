"""Plain-text formatting of numbers and prices, shared by every view."""

import math
from datetime import datetime

from stonks_cli.market_session import SESSION_BADGE


def fmt_qty(qty: float) -> str:
    """Format a position quantity, dropping the decimal point for whole numbers."""
    return str(int(qty)) if float(qty).is_integer() else str(qty)


def fmt_chg(pct: float | None) -> str:
    """Format a pre-computed change percentage as a display string."""
    if pct is None:
        return "--"
    sign = "+" if pct >= 0 else ""
    return f"{sign}{pct:.2f}%"


def fmt_price(last: float | None, session: str) -> str:
    """Format the last-price cell with a session badge when applicable."""
    if last is None:
        return "N/A"
    badge = SESSION_BADGE.get(session, "")
    return f"{last:.2f} {badge}" if badge else f"{last:.2f}"


def nice_yticks(values: list[float], n: int = 6) -> tuple[list[float], list[str]]:
    """Return (tick_values, tick_labels) with ~n rounded y-axis positions.

    Picks the "nice" step (1/2/5/10 × magnitude) closest to the raw step,
    so labels are always human-readable integers or short decimals.
    """
    if not values:
        return [], []
    if n < 2:
        raise ValueError(f"n must be at least 2, got {n}")
    lo, hi = min(values), max(values)
    if lo >= hi:
        v = round(lo, 2)
        return [v], [str(v)]
    raw_step = (hi - lo) / (n - 1)
    magnitude = 10 ** math.floor(math.log10(raw_step))
    step = min(
        (f * magnitude for f in (1, 2, 5, 10)),
        key=lambda s: abs(s - raw_step),
    )
    lo_tick = math.floor(lo / step) * step
    hi_tick = math.ceil(hi / step) * step
    ticks: list[float] = []
    v = lo_tick
    while v <= hi_tick + step * 1e-9:
        ticks.append(round(v, 8))
        v += step
    if step >= 1:
        labels = [str(int(t)) for t in ticks]
    else:
        decimals = max(0, -math.floor(math.log10(step)))
        labels = [f"{t:.{decimals}f}" for t in ticks]
    return ticks, labels


def fmt_news_time(timestamp: int) -> str:
    """Return a Unix *timestamp* as local ``Mar 31 09:00``; ``N/A`` when unknown."""
    if timestamp <= 0:
        return "N/A"
    try:
        return datetime.fromtimestamp(timestamp).strftime("%b %d %H:%M")
    except (ValueError, OSError, OverflowError):
        return "N/A"
