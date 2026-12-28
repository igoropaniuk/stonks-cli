"""Tests for ``stonks serve``."""

import shlex
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from stonks_cli.main import main
from stonks_cli.serve import dashboard_command, is_loopback


class TestDashboardCommand:
    def test_read_only_dashboard_for_each_portfolio(self, tmp_path: Path):
        work = tmp_path / "my work.yaml"
        command = dashboard_command(
            [tmp_path / "a.yaml", work], 30.0, read_only=True, log_level="INFO"
        )
        argv = _argv(command)
        assert argv[:3] == [sys.executable, "-m", "stonks_cli"]
        assert argv[3:5] == ["--log-level", "INFO"]
        # The space in the path survives the shell textual-serve runs.
        assert argv[5:9] == ["-p", str(tmp_path / "a.yaml"), "-p", str(work)]
        assert argv[9:] == ["dashboard", "--refresh", "30.0", "--read-only"]

    def test_edits_allowed(self, tmp_path: Path):
        command = dashboard_command(
            [tmp_path / "a.yaml"], 60.0, read_only=False, log_level="WARNING"
        )
        assert "--read-only" not in _argv(command)

    def test_paths_are_absolute(self, tmp_path: Path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        command = dashboard_command(
            [Path("rel.yaml")], 60.0, read_only=True, log_level="WARNING"
        )
        assert str((tmp_path / "rel.yaml").resolve()) in _argv(command)

    def test_windows_quoting(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")
        path = tmp_path / "my work.yaml"
        command = dashboard_command([path], 60.0, read_only=True, log_level="WARNING")
        assert f'"{path}"' in command


@pytest.mark.parametrize(
    ("host", "loopback"),
    [
        ("127.0.0.1", True),
        ("127.1.2.3", True),
        ("::1", True),
        ("localhost", True),
        ("0.0.0.0", False),
        ("192.168.1.10", False),
        ("::", False),
        ("example.com", False),
    ],
)
def test_is_loopback(host: str, loopback: bool):
    assert is_loopback(host) is loopback


@pytest.fixture
def server_cls():
    with patch("textual_serve.server.Server") as cls:
        yield cls


def _serve(tmp_path: Path, *args: str):
    portfolio = tmp_path / "p.yaml"
    return CliRunner().invoke(main, ["-p", str(portfolio), "serve", *args])


class TestServeCommand:
    def test_defaults(self, tmp_path: Path, server_cls: MagicMock):
        result = _serve(tmp_path)

        assert result.exit_code == 0, result.output
        command = server_cls.call_args.args[0]
        assert _argv(command)[-1] == "--read-only"
        kwargs = server_cls.call_args.kwargs
        assert (kwargs["host"], kwargs["port"]) == ("127.0.0.1", 8000)
        assert kwargs["public_url"] is None
        server_cls.return_value.serve.assert_called_once()
        assert "Warning" not in result.output

    def test_options(self, tmp_path: Path, server_cls: MagicMock):
        result = _serve(
            tmp_path,
            "--host",
            "0.0.0.0",
            "--port",
            "9000",
            "--public-url",
            "https://stonks.example.com",
            "--refresh",
            "15",
            "--allow-edits",
        )

        assert result.exit_code == 0, result.output
        argv = _argv(server_cls.call_args.args[0])
        assert "--read-only" not in argv
        assert argv[-2:] == ["--refresh", "15.0"]
        kwargs = server_cls.call_args.kwargs
        assert (kwargs["host"], kwargs["port"]) == ("0.0.0.0", 9000)
        assert kwargs["public_url"] == "https://stonks.example.com"
        assert "without authentication" in result.output

    def test_port_in_use(self, tmp_path: Path, server_cls: MagicMock):
        server_cls.return_value.serve.side_effect = OSError(98, "address in use")

        result = _serve(tmp_path, "--port", "9000")

        assert result.exit_code == 1
        assert "cannot listen on 127.0.0.1:9000: address in use" in result.output

    def test_broken_portfolio_fails_before_serving(
        self, tmp_path: Path, server_cls: MagicMock
    ):
        (tmp_path / "p.yaml").write_text("positions: [", encoding="utf-8")

        result = _serve(tmp_path)

        assert result.exit_code == 1
        assert "Error: Cannot parse portfolio file" in result.output
        assert result.exception is None or isinstance(result.exception, SystemExit)
        server_cls.assert_not_called()

    def test_without_the_extra(self, tmp_path: Path):
        with patch.dict(sys.modules, {"textual_serve.server": None}):
            result = _serve(tmp_path)

        assert result.exit_code == 1
        assert "stonks-cli[serve]" in result.output


def test_python_m_stonks_cli():
    result = subprocess.run(
        [sys.executable, "-m", "stonks_cli", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip()


def _argv(command: str) -> list[str]:
    """Split *command* the way the platform's shell will.

    ``dashboard_command`` quotes for cmd.exe on Windows, where backslashes
    are path separators, not escapes, so POSIX splitting would eat them.
    """
    if sys.platform != "win32":
        return shlex.split(command)
    return [
        arg[1:-1] if len(arg) > 1 and arg[0] == arg[-1] == '"' else arg
        for arg in shlex.split(command, posix=False)
    ]
