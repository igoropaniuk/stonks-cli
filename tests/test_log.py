"""Tests for stonks_cli.log (setup_logging)."""

import logging
import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from rich.logging import RichHandler

from stonks_cli.log import _LOG_MAX_AGE_DAYS, _cleanup_stale_log_files, setup_logging


@pytest.fixture(autouse=True)
def _reset_logger():
    """Isolate each test: clear the stonks_cli logger before and restore after."""
    logger = logging.getLogger("stonks_cli")
    original_handlers = logger.handlers[:]
    original_level = logger.level
    original_propagate = logger.propagate
    # Clear any state left by previous tests so setup_logging() won't return early.
    logger.handlers.clear()
    logger.setLevel(logging.NOTSET)
    logger.propagate = True
    # setup_logging() also routes Python warnings to the log file; undo
    # that so one test's temp log file doesn't capture the next test's
    # warnings.
    warnings_logger = logging.getLogger("py.warnings")
    original_warnings_handlers = warnings_logger.handlers[:]
    original_warnings_propagate = warnings_logger.propagate
    yield
    logger.handlers = original_handlers
    logger.setLevel(original_level)
    logger.propagate = original_propagate
    logging.captureWarnings(False)
    warnings_logger.handlers = original_warnings_handlers
    warnings_logger.propagate = original_warnings_propagate


class TestSetupLogging:
    def test_attaches_file_handler(self, tmp_path):
        log_dir = tmp_path / "logs"
        with (
            patch("stonks_cli.log.LOG_DIR", log_dir),
            patch("stonks_cli.log.LOG_FILE", log_dir / "stonks.log"),
        ):
            setup_logging()

        logger = logging.getLogger("stonks_cli")
        file_handlers = [
            h for h in logger.handlers if isinstance(h, logging.FileHandler)
        ]
        assert len(file_handlers) == 1

    def test_attaches_rich_handler(self, tmp_path):
        log_dir = tmp_path / "logs"
        with (
            patch("stonks_cli.log.LOG_DIR", log_dir),
            patch("stonks_cli.log.LOG_FILE", log_dir / "stonks.log"),
        ):
            setup_logging()

        logger = logging.getLogger("stonks_cli")
        rich_handlers = [h for h in logger.handlers if isinstance(h, RichHandler)]
        assert len(rich_handlers) == 1

    def test_creates_log_directory(self, tmp_path):
        log_dir = tmp_path / "nested" / "logs"
        assert not log_dir.exists()
        with (
            patch("stonks_cli.log.LOG_DIR", log_dir),
            patch("stonks_cli.log.LOG_FILE", log_dir / "stonks.log"),
        ):
            setup_logging()
        assert log_dir.exists()

    def test_idempotent_called_twice(self, tmp_path):
        log_dir = tmp_path / "logs"
        with (
            patch("stonks_cli.log.LOG_DIR", log_dir),
            patch("stonks_cli.log.LOG_FILE", log_dir / "stonks.log"),
        ):
            setup_logging()
            setup_logging()

        logger = logging.getLogger("stonks_cli")
        assert len(logger.handlers) == 2  # one file + one rich, not doubled

    def test_default_level_is_warning(self, tmp_path):
        log_dir = tmp_path / "logs"
        with (
            patch("stonks_cli.log.LOG_DIR", log_dir),
            patch("stonks_cli.log.LOG_FILE", log_dir / "stonks.log"),
        ):
            setup_logging()

        logger = logging.getLogger("stonks_cli")
        assert logger.level == logging.WARNING

    def test_custom_level_applied(self, tmp_path):
        log_dir = tmp_path / "logs"
        with (
            patch("stonks_cli.log.LOG_DIR", log_dir),
            patch("stonks_cli.log.LOG_FILE", log_dir / "stonks.log"),
        ):
            setup_logging(level=logging.DEBUG)

        logger = logging.getLogger("stonks_cli")
        assert logger.level == logging.DEBUG
        for handler in logger.handlers:
            assert handler.level == logging.DEBUG

    def test_does_not_propagate(self, tmp_path):
        log_dir = tmp_path / "logs"
        with (
            patch("stonks_cli.log.LOG_DIR", log_dir),
            patch("stonks_cli.log.LOG_FILE", log_dir / "stonks.log"),
        ):
            setup_logging()

        assert logging.getLogger("stonks_cli").propagate is False

    def test_file_oserror_falls_back_to_console_only(self, tmp_path):
        log_dir = tmp_path / "logs"
        with (
            patch("stonks_cli.log.LOG_DIR", log_dir),
            patch("stonks_cli.log.LOG_FILE", log_dir / "stonks.log"),
            patch(
                "stonks_cli.log.logging.FileHandler",
                side_effect=OSError("no space left"),
            ),
        ):
            setup_logging()

        logger = logging.getLogger("stonks_cli")
        # Only the RichHandler should be attached; no file handler.
        assert len(logger.handlers) == 1
        assert isinstance(logger.handlers[0], RichHandler)


class TestCleanupStaleLogFiles:
    def _make_old(self, path, days=_LOG_MAX_AGE_DAYS + 1):
        """Write a file and backdate its mtime by *days* days."""
        path.write_text("old log")
        old_mtime = time.time() - days * 24 * 60 * 60
        os.utime(path, (old_mtime, old_mtime))

    def test_removes_old_file(self, tmp_path):
        stale = tmp_path / "stonks.999999999.log"
        self._make_old(stale)
        with patch("stonks_cli.log.LOG_DIR", tmp_path):
            _cleanup_stale_log_files()
        assert not stale.exists()

    def test_keeps_recent_file(self, tmp_path):
        recent = tmp_path / "stonks.999999999.log"
        recent.write_text("recent log")  # mtime = now
        with patch("stonks_cli.log.LOG_DIR", tmp_path):
            _cleanup_stale_log_files()
        assert recent.exists()

    def test_keeps_own_pid_file(self, tmp_path):
        own = tmp_path / f"stonks.{os.getpid()}.log"
        self._make_old(own)
        with patch("stonks_cli.log.LOG_DIR", tmp_path):
            _cleanup_stale_log_files()
        assert own.exists()

    def test_ignores_unrelated_files(self, tmp_path):
        other = tmp_path / "other.log"
        self._make_old(other)
        with patch("stonks_cli.log.LOG_DIR", tmp_path):
            _cleanup_stale_log_files()
        assert other.exists()

    def test_warns_on_oserror(self, tmp_path, caplog):
        stale = tmp_path / "stonks.999999999.log"
        self._make_old(stale)
        _real_unlink = Path.unlink

        def _failing_unlink(self, *args, **kwargs):
            if self.name == stale.name:
                raise OSError("permission denied")
            return _real_unlink(self, *args, **kwargs)

        with (
            patch("stonks_cli.log.LOG_DIR", tmp_path),
            patch("pathlib.Path.unlink", _failing_unlink),
            caplog.at_level(logging.WARNING, logger="stonks_cli"),
        ):
            _cleanup_stale_log_files()
        assert any("stale log file" in r.message for r in caplog.records)

    def test_noop_when_log_dir_missing(self, tmp_path):
        missing = tmp_path / "nonexistent"
        with patch("stonks_cli.log.LOG_DIR", missing):
            _cleanup_stale_log_files()  # must not raise


def test_yfinance_warnings_go_to_the_log_file_only(tmp_path, monkeypatch):
    """yfinance reports failed downloads on its own logger; they belong in
    the file (to explain missing prices) but not on the console."""
    import stonks_cli.log as log_module
    from stonks_cli.log import setup_logging

    log_file = tmp_path / "stonks.log"
    monkeypatch.setattr(log_module, "LOG_DIR", tmp_path)
    monkeypatch.setattr(log_module, "LOG_FILE", log_file)
    yf_logger = logging.getLogger("yfinance")
    saved = (yf_logger.handlers[:], yf_logger.level, yf_logger.propagate)
    yf_logger.handlers.clear()
    try:
        setup_logging(level=logging.WARNING)
        yf_logger.error("$UAHEUR=X: possibly delisted")
        for h in yf_logger.handlers:
            h.flush()
        assert "UAHEUR=X" in log_file.read_text()
        assert all(isinstance(h, logging.FileHandler) for h in yf_logger.handlers)
        assert yf_logger.propagate is False
    finally:
        yf_logger.handlers = saved[0]
        yf_logger.setLevel(saved[1])
        yf_logger.propagate = saved[2]


def test_python_warnings_go_to_the_log_file_only(tmp_path, monkeypatch, capsys):
    """Deprecation warnings from pandas/yfinance must not flood the console."""
    import warnings

    import stonks_cli.log as log_module
    from stonks_cli.log import setup_logging

    log_file = tmp_path / "stonks.log"
    monkeypatch.setattr(log_module, "LOG_DIR", tmp_path)
    monkeypatch.setattr(log_module, "LOG_FILE", log_file)
    warn_logger = logging.getLogger("py.warnings")
    warn_logger.handlers.clear()

    setup_logging(level=logging.WARNING)
    # Call the hook warnings.warn() ends in; setup_logging replaced it.
    warnings.showwarning("inplace is deprecated", FutureWarning, "x.py", 1)
    for h in warn_logger.handlers:
        h.flush()
    assert "inplace is deprecated" in log_file.read_text()
    assert "inplace is deprecated" not in capsys.readouterr().err
    assert warn_logger.propagate is False


@pytest.fixture
def _clean_library_loggers():
    """Give each test fresh yfinance/py.warnings loggers (handlers, filters)."""
    saved = {}
    for name in ("yfinance", "py.warnings"):
        lg = logging.getLogger(name)
        saved[name] = (lg.handlers[:], lg.filters[:], lg.level, lg.propagate)
        lg.handlers.clear()
        lg.filters.clear()
    yield
    for name, (handlers, filters, level, propagate) in saved.items():
        lg = logging.getLogger(name)
        lg.handlers, lg.filters = handlers, filters
        lg.setLevel(level)
        lg.propagate = propagate


def _setup_into(tmp_path, monkeypatch, level):
    import stonks_cli.log as log_module

    log_file = tmp_path / "stonks.log"
    monkeypatch.setattr(log_module, "LOG_DIR", tmp_path)
    monkeypatch.setattr(log_module, "LOG_FILE", log_file)
    setup_logging(level=level)
    return log_file


def _flush_all():
    for name in ("stonks_cli", "yfinance", "py.warnings"):
        for h in logging.getLogger(name).handlers:
            h.flush()


@pytest.mark.usefixtures("_clean_library_loggers")
def test_repeated_yfinance_errors_logged_once(tmp_path, monkeypatch):
    """yfinance logged the same "possibly delisted" error for UAHEUR=X on
    every refresh, thousands of times a day."""
    log_file = _setup_into(tmp_path, monkeypatch, logging.WARNING)
    yf_logger = logging.getLogger("yfinance")
    for _ in range(5):
        yf_logger.error("$UAHEUR=X: possibly delisted")
    yf_logger.error("$XYZ: possibly delisted")
    _flush_all()
    text = log_file.read_text()
    assert text.count("UAHEUR=X") == 1
    assert text.count("$XYZ") == 1


@pytest.mark.usefixtures("_clean_library_loggers")
def test_repeated_yfinance_errors_kept_at_debug(tmp_path, monkeypatch):
    log_file = _setup_into(tmp_path, monkeypatch, logging.DEBUG)
    yf_logger = logging.getLogger("yfinance")
    for _ in range(3):
        yf_logger.error("$UAHEUR=X: possibly delisted")
    _flush_all()
    lines = [ln for ln in log_file.read_text().splitlines() if "UAHEUR" in ln]
    assert [ln.split()[1] for ln in lines] == ["ERROR", "DEBUG", "DEBUG"]


@pytest.mark.usefixtures("_clean_library_loggers")
def test_repeated_python_warnings_logged_once(tmp_path, monkeypatch):
    """yfinance's fast_info deprecation warning was logged on every call
    because pandas and yfinance keep resetting the warnings registry."""
    import warnings

    log_file = _setup_into(tmp_path, monkeypatch, logging.WARNING)
    for _ in range(4):
        warnings.showwarning("fast_info is deprecated", DeprecationWarning, "q.py", 52)
    warnings.showwarning("other", DeprecationWarning, "q.py", 60)
    _flush_all()
    text = log_file.read_text()
    assert text.count("fast_info is deprecated") == 1
    assert text.count("other") == 1


@pytest.mark.usefixtures("_clean_library_loggers")
def test_frequent_repeat_stays_demoted_when_cache_fills(tmp_path, monkeypatch):
    """Clearing the whole cache when it filled let an error seen on every
    refresh back in at ERROR after enough one-off messages."""
    import stonks_cli.log as log_module

    monkeypatch.setattr(log_module._RepeatsToDebug, "_MAX_SEEN", 3)
    log_file = _setup_into(tmp_path, monkeypatch, logging.WARNING)
    yf_logger = logging.getLogger("yfinance")
    for i in range(10):
        yf_logger.error("$UAHEUR=X: possibly delisted")
        yf_logger.error("one-off %d", i)
    _flush_all()
    text = log_file.read_text()
    assert text.count("UAHEUR=X") == 1
    assert text.count("one-off") == 10


@pytest.mark.usefixtures("_clean_library_loggers")
def test_setup_does_not_stack_repeat_filters(tmp_path, monkeypatch):
    _setup_into(tmp_path, monkeypatch, logging.WARNING)
    logging.getLogger("stonks_cli").handlers.clear()
    _setup_into(tmp_path, monkeypatch, logging.WARNING)
    assert len(logging.getLogger("yfinance").filters) == 1
