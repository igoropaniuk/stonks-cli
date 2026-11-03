"""The HTTP session shared by every yfinance call."""

import threading

from curl_cffi import requests

_lock = threading.Lock()
_session: requests.Session | None = None


def yf_session() -> requests.Session:
    """Return the session to pass to yfinance calls as ``session=``.

    Without one, yfinance creates a new curl session for every ``Ticker``,
    ``download`` and ``Search``.  Each discarded session keeps a socket and
    an eventfd open until the garbage collector frees it, so a TUI that
    refreshes every minute ran out of file descriptors after a few days.
    The settings match yfinance's own default session.

    The price and news workers start together, so creation is locked:
    ``functools.cache`` may run the constructor once per racing caller,
    and each extra session would replace yfinance's active one.
    """
    global _session
    if _session is None:
        with _lock:
            if _session is None:
                _session = requests.Session(impersonate="chrome")
    return _session
