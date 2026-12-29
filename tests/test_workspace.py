"""Tests for stonks_cli.workspace: saving portfolios without the dashboard."""

from stonks_cli.models import Portfolio, Position
from stonks_cli.storage import PortfolioStore
from stonks_cli.workspace import READ_ONLY_MSG, Workspace


def _store(tmp_path, symbol="AAPL"):
    store = PortfolioStore(tmp_path / "portfolio.yaml")
    store.save(Portfolio(positions=[Position(symbol, 1, 100.0)]))
    return store


def test_save_writes_the_portfolio(tmp_path):
    store = _store(tmp_path)
    ws = Workspace([store.load()], [store])
    ws.portfolios[0].add_position("NVDA", 2, 50.0)
    assert ws.save(0) is None
    assert {p.symbol for p in store.load().positions} == {"AAPL", "NVDA"}


def test_save_without_a_store_keeps_memory_only():
    ws = Workspace([Portfolio()])
    assert ws.save(0) is None


def test_read_only_refuses_to_write(tmp_path):
    store = _store(tmp_path)
    ws = Workspace([store.load()], [store], read_only=True)
    ws.portfolios[0].add_position("NVDA", 2, 50.0)
    assert ws.save(0) == READ_ONLY_MSG
    assert [p.symbol for p in store.load().positions] == ["AAPL"]


def test_conflict_reloads_the_file_and_asks_to_repeat(tmp_path):
    store = _store(tmp_path)
    ws = Workspace([store.load()], [store])
    # Another process (the CLI) rewrites the file after the dashboard loaded it.
    PortfolioStore(store.path).save(Portfolio(positions=[Position("TSLA", 3, 10.0)]))
    ws.portfolios[0].add_position("NVDA", 2, 50.0)
    err = ws.save(0)
    assert err is not None and "repeat your edit" in err
    assert [p.symbol for p in ws.portfolios[0].positions] == ["TSLA"]


def test_label_names_unnamed_portfolios_by_position():
    ws = Workspace([Portfolio(name="Work"), Portfolio()])
    assert ws.label(0) == "Work"
    assert ws.label(1) == "Portfolio 2"
