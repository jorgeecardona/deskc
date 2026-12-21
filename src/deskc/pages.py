"""A page of the running app as an option: which addresses are allowed, and why one may not load.

An option with a ``url`` is a frame that points at the app. The frame gets ``allow-same-origin``
so the app's own scripts and cookies work, which is safe only when the app is another origin than
the board. So the address must be on this computer and must not use the hub's port.
"""

from __future__ import annotations

from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from deskc import hub

LOOPBACK = ("localhost", "127.0.0.1", "::1")
MAX_URL = 2000
PROBE_SECONDS = 3


def check_page_url(url: str) -> str:
    """Return ``url`` if a frame may show it. Raise ``ValueError`` if not."""
    if len(url) > MAX_URL:
        raise ValueError(f"url is longer than {MAX_URL} characters")
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not (
        host in LOOPBACK or host.endswith(".localhost")
    ):
        raise ValueError(
            f"url must be http on this computer (localhost, 127.0.0.1, [::1] or a name ending "
            f"in .localhost): {url!r}"
        )
    if parts.port == hub.port():
        raise ValueError(f"url must not use the hub's port ({hub.port()}): {url!r}")
    return url


def probe(url: str, board_name: str | None = None) -> list[str]:
    """Return what is wrong with showing ``url`` in a frame, as short sentences. Empty if fine.

    It reads only the headers of one request. It checks that something answers, that the app does
    not forbid framing (``X-Frame-Options``, ``frame-ancestors``), and warns about cookies when
    the app runs on ``localhost`` while the board runs on ``<name>.localhost``.
    """
    problems: list[str] = []
    try:
        request = Request(url, headers={"User-Agent": "deskc"})  # noqa: S310
        with urlopen(request, timeout=PROBE_SECONDS) as resp:  # noqa: S310
            headers = resp.headers
    except HTTPError as exc:
        headers = exc.headers
    except (URLError, OSError, ValueError) as exc:
        return [f"nothing answers at {url} ({exc}): start the app, then check the option"]
    if headers.get("X-Frame-Options"):
        problems.append(
            "the app sends X-Frame-Options, so a frame cannot show it: turn it off for local "
            "development, or put a screenshot on the board instead"
        )
    policy = headers.get("Content-Security-Policy", "")
    if "frame-ancestors" in policy.lower():
        problems.append(
            "the app sends a Content-Security-Policy with frame-ancestors, which may refuse the "
            "frame: allow the board's address in it for local development"
        )
    host = urlsplit(url).hostname or ""
    if board_name and host in ("localhost", "127.0.0.1", "::1"):
        problems.append(
            f"cookies of the app are not sent to a frame at {host}. If the option shows a login "
            f"page, open the app as {board_name}.localhost:<port> instead (same site as the board)"
        )
    return problems
