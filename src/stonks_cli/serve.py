"""``stonks serve``: the dashboard in a web browser, through textual-serve.

textual-serve starts one dashboard process per browser tab and relays the
terminal over a WebSocket.  It has no authentication, so the dashboard is
read-only unless the user asks otherwise, and listens on the loopback
interface unless given another host.

textual-serve does not check where a request comes from either.  Browsers
let any web page open a WebSocket to 127.0.0.1, so without the checks
below any site visited while ``stonks serve`` runs could read the
portfolio; a domain pointed at 127.0.0.1 (DNS rebinding) could do the same
through the page itself.
"""

import ipaddress
import json
import os
import shlex
import sys
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
_LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
# The dashboard's arguments, as a JSON list, for each tab's process.
SERVE_ARGS_ENV = "STONKS_SERVE_ARGS"
_CHILD_MODULE = "stonks_cli.serve"


def dashboard_args(
    paths: list[Path],
    refresh: float,
    read_only: bool,
    log_level: str,
) -> list[str]:
    """Return the ``stonks`` arguments that run one dashboard for a tab."""
    args = ["--log-level", log_level]
    for path in paths:
        args += ["-p", str(path.expanduser().resolve())]
    args += ["dashboard", "--refresh", str(refresh)]
    if read_only:
        args.append("--read-only")
    return args


def child_command() -> str:
    """Return the shell command textual-serve runs for each browser tab.

    textual-serve hands the command to the shell (cmd.exe on Windows), where
    a portfolio path such as ``R&D\\portfolio.yaml`` would be cut at the
    ``&``.  So the arguments travel in :data:`SERVE_ARGS_ENV`, which the tab
    inherits, and the command is only this interpreter, so the dashboard is
    the same installation as the ``stonks`` serving it.
    """
    if sys.platform == "win32":
        # Inside double quotes cmd.exe keeps spaces and "&" literal; a
        # Windows path cannot contain a double quote.
        return f'"{sys.executable}" -m {_CHILD_MODULE}'
    return shlex.join([sys.executable, "-m", _CHILD_MODULE])


def run_child() -> None:
    """Run the dashboard of one browser tab with the arguments from serve."""
    from stonks_cli.main import main

    main(args=json.loads(os.environ[SERVE_ARGS_ENV]), prog_name="stonks")


def is_loopback(host: str) -> bool:
    """Return True if *host* only accepts connections from this machine."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_wildcard(host: str) -> bool:
    """Return True if *host* means "every address" (0.0.0.0 or ::)."""
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return False


def _hostname(netloc: str) -> str:
    """Return the lower-case host name of *netloc* (``host[:port]``)."""
    return (urlsplit(f"//{netloc}").hostname or "").lower()


def host_allowed(host_header: str | None, bind_host: str, public_url: str) -> bool:
    """Return True if a request's ``Host`` header names this server.

    Accepted: the public URL's host, the address it listens on and, when
    that is a loopback address, the other names for this machine.  Any
    other name is a domain someone pointed at the server.
    """
    if not host_header:
        return False
    allowed = {_hostname(urlsplit(public_url).netloc), bind_host.lower()}
    if is_loopback(bind_host):
        allowed |= _LOOPBACK_NAMES
    return _hostname(host_header) in allowed


def origin_allowed(origin: str | None, public_url: str) -> bool:
    """Return True if a WebSocket ``Origin`` is the dashboard page itself.

    Browsers always send ``Origin`` on a WebSocket, so a page from another
    site is refused.  The page is always at the public URL: the address the
    server announces, which other local names are redirected to, or the
    proxy's address in front of it.  Scheme, host and port must all match.
    A client that sends no ``Origin`` is not a browser and could connect
    anyway, so it is let through.
    """
    if origin is None:
        return True
    got = _origin(origin)
    return got is not None and got == _origin(public_url)


def _origin(url: str) -> tuple[str, str, int] | None:
    """Return the (scheme, host, port) of *url*, the default port filled in.

    ``http://x`` and ``http://x:80`` are the same origin; ``https://x`` is
    not, so the scheme counts.  None for anything that is not an HTTP URL.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if port is None:
        port = 443 if parts.scheme == "https" else 80
    return parts.scheme, parts.hostname.lower(), port


def server_url(host: str, port: int) -> str:
    """Return the URL a browser uses to reach ``host:port`` directly."""
    name = f"[{host}]" if ":" in host else host  # IPv6 needs brackets
    return f"http://{name}" if port == 80 else f"http://{name}:{port}"


if __name__ == "__main__":
    run_child()
