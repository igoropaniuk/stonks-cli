"""Tests for the shared yfinance session."""

import threading
import time
from unittest.mock import patch

from stonks_cli import yf_session as yf_session_module
from stonks_cli.yf_session import yf_session


def test_returns_one_session_for_the_whole_process():
    """yfinance builds a new curl session for every call it isn't given
    one; each discarded session held a socket and an eventfd until garbage
    collection, and a TUI left open for days ran out of file descriptors."""
    assert yf_session() is yf_session()


def test_concurrent_first_calls_create_one_session(monkeypatch):
    """The price and news workers start together; racing first calls must
    still build exactly one session."""
    monkeypatch.setattr(yf_session_module, "_session", None)
    created = []

    def slow_session(**kwargs):
        time.sleep(0.05)  # widen the race window
        session = object()
        created.append(session)
        return session

    callers = 8
    barrier = threading.Barrier(callers)
    results = []

    def call():
        barrier.wait()
        results.append(yf_session())

    with patch.object(yf_session_module.requests, "Session", side_effect=slow_session):
        threads = [threading.Thread(target=call) for _ in range(callers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert len(created) == 1
    assert all(r is created[0] for r in results)
