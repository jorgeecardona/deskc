# pyright: basic
"""Only the board frames a page of the hub: a site on another port cannot (23-12-2026 issue)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")

BLOCKED = "chrome-error://chromewebdata/"


class Foreign(BaseHTTPRequestHandler):
    """A site of another origin: it frames the address in its query."""

    def do_GET(self) -> None:
        target = self.path.split("?target=", 1)[1]
        body = f'<!doctype html><iframe id="f" src="{target}" width="600" height="400"></iframe>'
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        del format, args


@pytest.fixture
def sites(tmp_path: Path) -> Iterator[tuple[str, str]]:
    """The board address and the address of a foreign site."""
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    (root / "product" / "docs" / "one.md").write_text("# One\n\nwords of the page\n")
    name = boards.add(root).project.name
    foreign = ThreadingHTTPServer(("127.0.0.1", 0), Foreign)
    threading.Thread(target=foreign.serve_forever, daemon=True).start()
    yield (
        f"http://{name}.localhost:{server.server_address[1]}",
        f"http://127.0.0.1:{foreign.server_address[1]}",
    )
    foreign.shutdown()
    server.shutdown()
    server.server_close()


def framed_url(tab: Any, foreign: str, target: str) -> str:
    """The address the foreign site's frame ends up with."""
    tab.goto(f"{foreign}/?target={target}")
    tab.wait_for_timeout(1500)
    return next(f.url for f in tab.frames if f != tab.main_frame)


def test_a_foreign_site_cannot_frame_the_board_or_a_page(sites: tuple[str, str]) -> None:
    board, foreign = sites
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page()
        assert framed_url(tab, foreign, board + "/") == BLOCKED
        assert framed_url(tab, foreign, board + "/docs/one.html") == BLOCKED
        assert framed_url(tab, foreign, board + "/docs/one.html?inner=1") == BLOCKED
        assert framed_url(tab, foreign, board + "/docs/one.html?ht=" + "0" * 32) == BLOCKED
        browser.close()


def test_the_board_still_frames_its_document_inside_the_wrapper(sites: tuple[str, str]) -> None:
    board, _foreign = sites
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page()
        tab.goto(f"{board}/#doc/one")
        tab.wait_for_function(
            "() => [...document.querySelectorAll('iframe')].some(f => f.getAttribute('src'))"
        )
        tab.wait_for_timeout(1500)
        urls = [f.url for f in tab.frames]
        assert BLOCKED not in urls
        assert any("ht=" in u for u in urls), urls
        inner = next(
            f
            for f in tab.frames
            if "ht=" in f.url and "docs/" in f.url and f.parent_frame != tab.main_frame
        )
        assert "words of the page" in inner.inner_text("body")
        browser.close()
