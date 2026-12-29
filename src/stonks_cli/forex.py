"""Exchange rates from Yahoo's ``XXXYYY=X`` pairs, one way for every caller.

The dashboard needs today's rate and the history chart a rate per day;
both resolve a currency the same way: the direct pair, else the inverse
pair, else a cross through USD (minor currencies such as UAH are often
quoted only against USD).  Rates that are not finite and positive count
as missing.
"""

import numpy as np
import pandas as pd  # type: ignore[import-untyped]


def pair_symbols(currencies: list[str], base: str) -> list[str]:
    """Return every Yahoo pair :func:`rate_series` may read, de-duplicated.

    Direct pairs come first, then inverse pairs, then the USD crosses (only
    for a non-USD base), so one batched download can answer all of them.
    """
    base = base.upper()
    others = [c.upper() for c in currencies if c.upper() != base]
    syms = [f"{c}{base}=X" for c in others] + [f"{base}{c}=X" for c in others]
    if base != "USD" and others:
        for c in others:
            if c != "USD":
                syms += [f"{c}USD=X", f"USD{c}=X"]
        syms += [f"USD{base}=X", f"{base}USD=X"]
    return list(dict.fromkeys(syms))


def _series(close: pd.DataFrame, symbol: str) -> pd.Series | None:
    """Return the usable values of *symbol*'s column, or None if it has none."""
    if symbol not in close.columns:
        return None
    col = pd.to_numeric(close[symbol], errors="coerce")
    col = col.where(np.isfinite(col) & (col > 0))
    return col if col.notna().any() else None


def _pair(close: pd.DataFrame, cur: str, base: str) -> pd.Series | None:
    direct = _series(close, f"{cur}{base}=X")
    if direct is not None:
        return direct
    inverse = _series(close, f"{base}{cur}=X")
    return 1.0 / inverse if inverse is not None else None


def rate_series(close: pd.DataFrame, currency: str, base: str) -> pd.Series | None:
    """Return how many *base* units one *currency* unit buys, per row of *close*.

    *close* holds the Close columns of the pairs from :func:`pair_symbols`.
    Returns None when no route has data.
    """
    currency, base = currency.upper(), base.upper()
    rate = _pair(close, currency, base)
    if rate is None and "USD" not in (currency, base):
        to_usd, usd_to_base = _pair(close, currency, "USD"), _pair(close, "USD", base)
        if to_usd is not None and usd_to_base is not None:
            cross = to_usd * usd_to_base
            rate = cross if cross.notna().any() else None
    return rate


def is_cross(close: pd.DataFrame, currency: str, base: str) -> bool:
    """Return True when *currency* resolves only through the USD cross."""
    return _pair(close, currency.upper(), base.upper()) is None


def latest_rate(series: pd.Series) -> float | None:
    """Return the last usable value of a :func:`rate_series` result."""
    values = series.dropna()
    return float(values.iloc[-1]) if not values.empty else None


def spot_rate(close: pd.DataFrame, currency: str, base: str) -> float | None:
    """Return today's rate: how many *base* units one *currency* unit buys.

    Resolved like :func:`rate_series`, except that a USD cross multiplies
    each leg's latest usable close.  The two legs may last trade on
    different days (a weekend, a holiday), and a row-by-row product would
    then have no value at all.
    """
    currency, base = currency.upper(), base.upper()
    direct = _pair(close, currency, base)
    if direct is not None:
        return latest_rate(direct)
    if "USD" in (currency, base):
        return None
    to_usd, usd_to_base = _pair(close, currency, "USD"), _pair(close, "USD", base)
    if to_usd is None or usd_to_base is None:
        return None
    first, second = latest_rate(to_usd), latest_rate(usd_to_base)
    return first * second if first is not None and second is not None else None
