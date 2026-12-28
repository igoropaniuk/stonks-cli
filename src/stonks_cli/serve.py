"""``stonks serve``: the dashboard in a web browser, through textual-serve.

textual-serve starts one dashboard process per browser tab and relays the
terminal over a WebSocket.  It has no authentication, so the dashboard is
read-only unless the user asks otherwise, and listens on the loopback
interface unless given another host.
"""

import ipaddress
import shlex
import subprocess
import sys
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000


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
