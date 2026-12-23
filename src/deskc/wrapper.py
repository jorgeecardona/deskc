"""The wrapper page: a frame that cannot move itself to another address (22-12-2026 issue).

A page of an agent runs in a sandboxed frame. A header on that frame cannot stop ``location = url``,
because ``frame-src`` is enforced by the parent of a frame. So the hub serves the page inside a
wrapper: the wrapper holds the page in a frame and carries ``frame-src`` with the exact address of
the page. It passes every message between the board and the page, in both directions.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from html import escape
from urllib.parse import quote, urlsplit

__all__ = [
    "TOKEN",
    "ancestors",
    "hub_token",
    "token_ok",
    "wrapper_page",
]

TOKEN = "ht"  # noqa: S105 (the query that carries a ``hub_token``)
_SECRET = secrets.token_bytes(16)  # new on every start of the hub
HOST = re.compile(r"^[A-Za-z0-9.\-]+(:[0-9]{1,5})?$")
RELAY = """
const frame = document.getElementById("page");
addEventListener("message", (e) => {
  if (e.source === frame.contentWindow) {
    if (parent !== window) parent.postMessage(e.data, "*");
  } else if (e.source === parent) {
    frame.contentWindow?.postMessage(e.data, "*");
  }
});
"""


def hub_token(path: str) -> str:
    """The token that lets a request for ``path`` get the page itself, until the hub stops."""
    return hmac.new(_SECRET, f"page:{path}".encode(), hashlib.sha256).hexdigest()[:32]


def token_ok(path: str, given: str) -> bool:
    """Whether ``given`` is the ``hub_token`` of ``path``."""
    return hmac.compare_digest(hub_token(path), given)


def ancestors(host: str | None) -> str:
    """The ``frame-ancestors`` directive: only the board's own address may frame a page.

    The address is exact (scheme, name and port of the request). It is ``'none'`` when ``host``
    is not a plain host name.
    """
    if host is None or not HOST.match(host):
        return "frame-ancestors 'none'"
    return f"frame-ancestors http://{host}"


def wrapper_page(
    host: str | None, target: str, *, printing: bool = False
) -> tuple[str, dict[str, str]] | None:
    """The wrapper for the page at ``target`` (a path and a query), and its headers.

    Returns ``None`` when ``host`` is not a plain host name, so the caller refuses the request.
    """
    if host is None or not HOST.match(host):
        return None
    parts = urlsplit(target)
    path = quote(parts.path, safe="/%~._-")
    given = [q for q in parts.query.split("&") if q and q.split("=")[0] != TOKEN]
    query = "&".join([*given, f"{TOKEN}={hub_token(path)}"])
    flags = "allow-scripts allow-modals" if printing else "allow-scripts"
    policy = "; ".join(
        (
            f"sandbox {flags}",
            "default-src 'none'",
            "script-src 'unsafe-inline'",
            "style-src 'unsafe-inline'",
            f"frame-src http://{host}{path}",
            "connect-src 'none'",
            "form-action 'none'",
            "base-uri 'none'",
            ancestors(host),
        )
    )
    src = escape(f"{path}?{query}", quote=True)
    page = (
        '<!doctype html><meta charset="utf-8">'
        "<style>html,body{margin:0;height:100%;overflow:hidden}"
        "iframe{border:0;width:100%;height:100%;display:block}</style>"
        f'<iframe id="page" sandbox="{flags}" src="{src}"></iframe>'
        f"<script>{RELAY}</script>"
    )
    return page, {"Content-Security-Policy": policy}
