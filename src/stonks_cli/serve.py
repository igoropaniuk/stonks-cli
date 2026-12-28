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
import shlex
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
_LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})


def dashboard_command(
    paths: list[Path],
    refresh: float,
    read_only: bool,
    log_level: str,
) -> str:
    """Return the shell command that runs one dashboard for a browser tab.

    textual-serve runs it through the shell, so every argument is quoted.
    The current interpreter is used, so the served dashboard is the same
    installation as the ``stonks`` that serves it.
    """
    argv = [sys.executable, "-m", "stonks_cli", "--log-level", log_level]
    for path in paths:
        argv += ["-p", str(path.expanduser().resolve())]
    argv += ["dashboard", "--refresh", str(refresh)]
    if read_only:
        argv.append("--read-only")
    if sys.platform == "win32":
        return subprocess.list2cmdline(argv)
    return shlex.join(argv)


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
