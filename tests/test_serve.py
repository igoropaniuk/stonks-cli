"""Tests for ``stonks serve``."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from stonks_cli.main import main
from stonks_cli.serve import (
    SERVE_ARGS_ENV,
    child_command,
    dashboard_args,
    host_allowed,
    is_loopback,
    is_wildcard,
    origin_allowed,
    server_url,
)


class TestDashboardArgs:
    def test_read_only_dashboard_for_each_portfolio(self, tmp_path: Path):
        work = tmp_path / "R&D" / "my work.yaml"
        args = dashboard_args(
            [tmp_path / "a.yaml", work], 30.0, read_only=True, log_level="INFO"
        )
        assert args == [
            "--log-level",
            "INFO",
            "-p",
            str((tmp_path / "a.yaml").resolve()),
            "-p",
            str(work.resolve()),
            "dashboard",
            "--refresh",
            "30.0",
            "--read-only",
        ]

    def test_edits_allowed(self, tmp_path: Path):
        args = dashboard_args(
            [tmp_path / "a.yaml"], 60.0, read_only=False, log_level="WARNING"
        )
        assert "--read-only" not in args

    def test_paths_are_absolute(self, tmp_path: Path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        args = dashboard_args([Path("rel.yaml")], 60.0, True, "WARNING")
        assert str((tmp_path / "rel.yaml").resolve()) in args


class TestChildCommand:
    def test_only_the_interpreter_reaches_the_shell(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        command = child_command()
        assert shlex.split(command) == [sys.executable, "-m", "stonks_cli.serve"]

    def test_windows_quotes_the_interpreter(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setattr(sys, "executable", r"C:\R&D\Python\python.exe")
        assert child_command() == r'"C:\R&D\Python\python.exe" -m stonks_cli.serve'

    def test_paths_with_shell_characters_reach_the_dashboard(self, tmp_path: Path):
        # Runs through the real shell, as textual-serve does: cmd.exe on
        # Windows would cut an unquoted "R&D" path at the "&".
        portfolio = tmp_path / "R&D (old)" / "p.yaml"
        env = {**os.environ, SERVE_ARGS_ENV: json.dumps(["-p", str(portfolio), "show"])}
        result = subprocess.run(
            child_command(),
            shell=True,  # noqa: S602 -- the point of the test
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "Portfolio is empty."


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


@pytest.mark.parametrize(
    ("host", "wildcard"),
    [("0.0.0.0", True), ("::", True), ("127.0.0.1", False), ("example.com", False)],
)
def test_is_wildcard(host: str, wildcard: bool):
    assert is_wildcard(host) is wildcard


@pytest.mark.parametrize(
    ("host", "port", "url"),
    [
        ("127.0.0.1", 8000, "http://127.0.0.1:8000"),
        ("::1", 8000, "http://[::1]:8000"),
        ("192.168.1.20", 80, "http://192.168.1.20"),
    ],
)
def test_server_url(host: str, port: int, url: str):
    assert server_url(host, port) == url


LOCAL = "http://127.0.0.1:8000"
PROXIED = "https://stonks.example.com"


@pytest.mark.parametrize(
    ("host_header", "bind", "public_url", "allowed"),
    [
        ("127.0.0.1:8000", "127.0.0.1", LOCAL, True),
        ("localhost:8000", "127.0.0.1", LOCAL, True),
        ("[::1]:8000", "127.0.0.1", LOCAL, True),
        # DNS rebinding: a foreign name that resolves to 127.0.0.1.
        ("evil.example:8000", "127.0.0.1", LOCAL, False),
        (None, "127.0.0.1", LOCAL, False),
        # Behind a proxy that keeps Host (Caddy) or rewrites it (nginx).
        ("stonks.example.com", "127.0.0.1", PROXIED, True),
        ("127.0.0.1:8000", "127.0.0.1", PROXIED, True),
        ("evil.example", "127.0.0.1", PROXIED, False),
        # Listening on every interface: only the public name.
        ("stonks.example.com", "0.0.0.0", PROXIED, True),
        ("localhost:8000", "0.0.0.0", PROXIED, False),
    ],
)
def test_host_allowed(host_header, bind, public_url, allowed):
    assert host_allowed(host_header, bind, public_url) is allowed


@pytest.mark.parametrize(
    ("origin", "public_url", "allowed"),
    [
        ("http://127.0.0.1:8000", LOCAL, True),
        # Pages on other local names are redirected to the served address
        # first, so their origin never reaches the WebSocket.
        ("http://localhost:8000", LOCAL, False),
        ("https://evil.example", LOCAL, False),
        # Same host, another port: another local site.
        ("http://127.0.0.1:3000", LOCAL, False),
        ("null", LOCAL, False),
        # Not a browser: nothing to protect against.
        (None, LOCAL, True),
        ("https://stonks.example.com", PROXIED, True),
        ("https://stonks.example.com:443", PROXIED, True),
        # Same host, but plain HTTP: not the page the proxy serves.
        ("http://stonks.example.com", PROXIED, False),
        ("http://127.0.0.1:80", "http://127.0.0.1", True),
        ("https://127.0.0.1:8000", LOCAL, False),
        ("http://127.0.0.1:notaport", LOCAL, False),
        ("https://evil.example", PROXIED, False),
    ],
)
def test_origin_allowed(origin, public_url, allowed):
    assert origin_allowed(origin, public_url) is allowed


class TestStonksServer:
    """The real server, on loopback, against the attacks it must refuse."""

    @staticmethod
    async def _start(public_url: str | None = None):
        import socket

        from aiohttp.test_utils import TestClient, TestServer

        from stonks_cli.serve_server import StonksServer

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        command = subprocess.list2cmdline([sys.executable, "-c", "pass"])
        server = StonksServer(command, "127.0.0.1", port, public_url=public_url)
        app = await server._make_app()
        client = TestClient(TestServer(app, host="127.0.0.1", port=port))
        await client.start_server()
        return client

    @pytest.fixture
    async def client(self):
        client = await self._start()
        yield client
        await client.close()

    async def test_other_local_name_moves_to_the_served_address(self, client):
        # The page's WebSocket goes to 127.0.0.1; a page left on "localhost"
        # would fail the origin check.
        response = await client.get(
            "/?x=1",
            headers={"Host": f"localhost:{client.port}"},
            allow_redirects=False,
        )
        assert response.status == 302
        assert response.headers["Location"] == f"http://127.0.0.1:{client.port}/?x=1"

    async def test_no_redirect_behind_a_proxy(self):
        # nginx rewrites Host to the upstream address; the page must load.
        client = await self._start(public_url="https://stonks.example.com/")
        try:
            response = await client.get("/", allow_redirects=False)
            assert response.status == 200
            assert "wss://stonks.example.com/ws" in await response.text()
        finally:
            await client.close()

    async def test_page_for_its_own_host(self, client):
        response = await client.get("/")
        assert response.status == 200

    async def test_page_refused_for_a_foreign_host(self, client):
        response = await client.get("/", headers={"Host": "evil.example"})
        assert response.status == 403

    async def test_websocket_refused_from_another_site(self, client):
        from aiohttp import WSServerHandshakeError

        with pytest.raises(WSServerHandshakeError) as err:
            await client.ws_connect("/ws", origin="https://evil.example")
        assert err.value.status == 403

    async def test_page_load_of_the_websocket_url(self, client, caplog):
        # A browser opening /ws as a page (no Upgrade header) used to log
        # two tracebacks; it is a plain bad request.
        response = await client.get("/ws", headers={"Accept": "text/html"})
        assert response.status == 400
        assert "Traceback" not in caplog.text
        assert not [r for r in caplog.records if r.levelname == "ERROR"]

    async def test_websocket_from_its_own_page(self, client):
        own = f"http://127.0.0.1:{client.port}"
        ws = await client.ws_connect("/ws", origin=own)
        await ws.close()


@pytest.fixture
def server_cls():
    with patch("stonks_cli.serve_server.StonksServer") as cls:
        yield cls


def _serve(tmp_path: Path, *args: str):
    portfolio = tmp_path / "p.yaml"
    # serve hands the dashboard's arguments to its tabs in the environment.
    with patch.dict(os.environ):
        result = CliRunner().invoke(main, ["-p", str(portfolio), "serve", *args])
        result.tab_args = json.loads(os.environ.get(SERVE_ARGS_ENV, "null"))
    return result


class TestServeCommand:
    def test_defaults(self, tmp_path: Path, server_cls: MagicMock):
        result = _serve(tmp_path)

        assert result.exit_code == 0, result.output
        assert server_cls.call_args.args[0] == child_command()
        assert result.tab_args[-1] == "--read-only"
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
        assert "--read-only" not in result.tab_args
        assert result.tab_args[-2:] == ["--refresh", "15.0"]
        kwargs = server_cls.call_args.kwargs
        assert (kwargs["host"], kwargs["port"]) == ("0.0.0.0", 9000)
        assert kwargs["public_url"] == "https://stonks.example.com"
        assert "without authentication" in result.output

    def test_every_address_needs_the_public_url(
        self, tmp_path: Path, server_cls: MagicMock
    ):
        # Browsers would be sent to ws://0.0.0.0, which a phone cannot reach.
        result = _serve(tmp_path, "--host", "0.0.0.0")

        assert result.exit_code == 2
        assert "--public-url http://" in result.output
        server_cls.assert_not_called()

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
        hidden = {"textual_serve.server": None, "stonks_cli.serve_server": None}
        with patch.dict(sys.modules, hidden):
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
