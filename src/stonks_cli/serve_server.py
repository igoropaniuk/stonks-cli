"""textual-serve's server with the Host and Origin checks it lacks.

Kept apart from :mod:`stonks_cli.serve` because it imports textual-serve,
which is only installed with the ``serve`` extra.
"""

from typing import Any
from urllib.parse import urlsplit

from aiohttp import web
from textual_serve.server import Server

from stonks_cli.serve import host_allowed, origin_allowed, server_url


class StonksServer(Server):
    """A textual-serve ``Server`` that only answers its own page.

    Every request must name this server in ``Host`` (against DNS
    rebinding), and the WebSocket must come from this server's page
    (against other sites reading the dashboard).  The handlers overridden
    here are textual-serve's routes; the version is pinned in
    ``pyproject.toml`` because they are not a documented API.

    Without a public URL the page is served at one canonical address,
    ``server_url(host, port)``: a page opened as ``localhost`` would open
    its WebSocket at 127.0.0.1, whose origin check it would then fail.
    """

    def __init__(
        self, command: str, host: str, port: int, public_url: str | None = None
    ) -> None:
        self._behind_proxy = public_url is not None
        super().__init__(
            command,
            host=host,
            port=port,
            title="Stonks",
            # A trailing slash would make the WebSocket path "//ws".
            public_url=public_url.rstrip("/") if public_url else server_url(host, port),
        )

    def _check_host(self, request: web.Request) -> None:
        if not host_allowed(request.headers.get("Host"), self.host, self.public_url):
            raise web.HTTPForbidden(text="Unknown host")

    async def handle_index(self, request: web.Request) -> Any:
        self._check_host(request)
        canonical = urlsplit(self.public_url).netloc
        if not self._behind_proxy and request.host.lower() != canonical.lower():
            # Another name for this machine: move to the address the page's
            # WebSocket will use.  Behind a proxy Host may be rewritten, so
            # it is left alone there.
            raise web.HTTPFound(self.public_url + request.path_qs)
        return await super().handle_index(request)

    async def handle_download(self, request: web.Request) -> web.StreamResponse:
        self._check_host(request)
        return await super().handle_download(request)

    async def handle_websocket(self, request: web.Request) -> web.WebSocketResponse:
        self._check_host(request)
        if request.headers.get("Upgrade", "").lower() != "websocket":
            # A browser opening /ws as a page.  textual-serve would log the
            # failed handshake, and aiohttp would fail it again.
            raise web.HTTPBadRequest(text="This address is for the WebSocket")
        origin = request.headers.get("Origin")
        if not origin_allowed(origin, self.public_url):
            raise web.HTTPForbidden(text="Cross-origin WebSocket refused")
        return await super().handle_websocket(request)
