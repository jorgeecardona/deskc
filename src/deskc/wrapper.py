"""The wrapper page: a frame that cannot move itself to another address (22-12-2026 issue).

A page of an agent runs in a sandboxed frame. A header on that frame cannot stop ``location = url``,
because ``frame-src`` is enforced by the parent of a frame. So the hub serves the page inside a
wrapper: the wrapper holds the page in a frame and carries ``frame-src`` with the exact address of
the page. It passes every message between the board and the page, in both directions.
"""

from __future__ import annotations

import re
from html import escape
from urllib.parse import quote, urlsplit

__all__ = ["INNER", "is_inner_request", "wrapper_page"]

INNER = "inner=1"  # the query that marks the request of the frame inside the wrapper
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


def is_inner_request(dest: str | None, query: str) -> bool:
    """Whether the request is the one the page serves itself for.

    A browser always sends ``Sec-Fetch-Dest``: the page is served only to a frame that carries the
    marker. A client with no such header (a script, a test) is not a browser that can be moved.
    """
    return dest is None or (dest == "iframe" and INNER in query.split("&"))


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
    query = "&".join(part for part in (parts.query, INNER) if part)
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
