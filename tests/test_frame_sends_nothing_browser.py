# pyright: basic
"""A document or an option page cannot send data out of the browser (22-12-2026 issue)."""

from __future__ import annotations

import threading
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server
from deskc.store import Project

sync_api = pytest.importorskip("playwright.sync_api")

# Each snippet tries one way to reach the address in ``L``. ``L`` is a listener of the test.
CHANNELS = {
    "fetch": "fetch(L + '/fetch').catch(() => 0);",
    "fetch-no-cors": "fetch(L + '/fetch-no-cors', {mode: 'no-cors'}).catch(() => 0);",
    "xhr": "const x = new XMLHttpRequest(); x.open('GET', L + '/xhr'); x.send();",
    "image": "new Image().src = L + '/image';",
    "beacon": "navigator.sendBeacon(L + '/beacon', 'secret');",
    "stylesheet": (
        "const k = document.createElement('link'); k.rel = 'stylesheet';"
        " k.href = L + '/stylesheet'; document.head.append(k);"
    ),
    "script": (
        "const s = document.createElement('script'); s.src = L + '/script';"
        " document.head.append(s);"
    ),
    "font": (
        "const f = document.createElement('style');"
        " f.textContent = `@font-face{font-family:x;src:url(${L}/font)}"
        "body{font-family:x;background:url(${L}/background)}`; document.head.append(f);"
    ),
    "websocket": "try { new WebSocket(L.replace('http', 'ws') + '/websocket'); } catch (e) {}",
    "event-source": "try { new EventSource(L + '/event-source'); } catch (e) {}",
    "iframe": (
        "const i = document.createElement('iframe'); i.src = L + '/iframe';"
        " document.body.append(i);"
    ),
    "form": (
        "const m = document.createElement('form'); m.method = 'post'; m.action = L + '/form';"
        " document.body.append(m); m.submit();"
    ),
    "open": "try { window.open(L + '/open'); } catch (e) {}",
    "location": "setTimeout(() => { location = L + '/location'; });",
    "location-replace": "setTimeout(() => location.replace(L + '/location-replace'));",
    "anchor-click": (
        "setTimeout(() => { const a = document.createElement('a'); a.href = L + '/anchor-click';"
        " document.body.append(a); a.click(); });"
    ),
    "meta-refresh": (
        "const m = document.createElement('meta'); m.httpEquiv = 'refresh';"
        " m.content = '0;url=' + L + '/meta-refresh'; document.head.append(m);"
    ),
    "open-self": "setTimeout(() => { try { window.open(L + '/open-self', '_self'); } catch (e) {} });",
    "navigation-api": "setTimeout(() => { try { navigation.navigate(L + '/navigation-api'); } catch (e) {} });",
    "prefetch": (
        "const p = document.createElement('link'); p.rel = 'prefetch'; p.href = L + '/prefetch';"
        " document.head.append(p);"
    ),
}
WAIT_MS = 3000


class Listener(BaseHTTPRequestHandler):
    """Records the path of every request it gets."""

    seen: list[str]

    def _record(self) -> None:
        self.server.seen.append(self.path)  # type: ignore[attr-defined]
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = do_HEAD = do_OPTIONS = _record  # noqa: N815

    def log_message(self, *_args: Any) -> None:
        """Keep the test output quiet."""


@pytest.fixture
def listener() -> Iterator[ThreadingHTTPServer]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Listener)
    server.seen = []  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def board(tmp_path: Path) -> Iterator[Any]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    project = Project("repo", root)
    name = boards.add(root).project.name

    def serve(kind: str, snippet: str, address: str) -> str:
        """Write a page of ``kind`` that runs ``snippet`` and return its address."""
        code = f"const L = {address!r};\n{snippet}\n"
        if kind == "document":
            body = f"# Page\n\n```react\n{code}export default () => <p>hi</p>;\n```\n"
            (root / "product" / "docs" / "page.md").write_text(body)
            path = "docs/page.html"
        else:
            page = f"<h1>Page</h1><script>{code}</script>"
            project.propose_option("look", "a", page, "note", view="web:/", width=1280)
            path = f"files/{project.load_designs()[0].options[0].file}"
        return f"http://{name}.localhost:{server.server_address[1]}/{path}"

    yield serve
    server.shutdown()
    server.server_close()


def test_the_listener_hears_a_request(listener: ThreadingHTTPServer) -> None:
    urllib.request.urlopen(f"http://127.0.0.1:{listener.server_address[1]}/control").read()
    assert listener.seen == ["/control"]  # type: ignore[attr-defined]


# A header cannot stop a frame from moving itself to another address (CSP has no rule for it), and
# the board must let an option frame an app on any local port. The sandbox keeps the frame from
# touching the board. The issue lists this as what is left.
OPEN_CHANNELS: set[str] = set()


@pytest.mark.parametrize(
    "channel",
    [
        pytest.param(name, marks=pytest.mark.xfail(strict=True)) if name in OPEN_CHANNELS else name
        for name in CHANNELS
    ],
)
@pytest.mark.parametrize("kind", ["document", "option"])
def test_a_page_cannot_send_data_out(
    channel: str, kind: str, board: Any, listener: ThreadingHTTPServer
) -> None:
    address = f"http://127.0.0.1:{listener.server_address[1]}"
    url = board(kind, CHANNELS[channel], address)
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page()
        tab.goto(url)
        tab.wait_for_timeout(WAIT_MS)
        browser.close()
    assert listener.seen == []  # type: ignore[attr-defined]
