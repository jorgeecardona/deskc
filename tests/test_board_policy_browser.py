# pyright: basic
"""The policy of the board page blocks nothing the board does (23-12-2026 issue)."""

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


class App(BaseHTTPRequestHandler):
    """The running app of a url option."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<h1>the app</h1>")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        del format, args


@pytest.fixture
def board(tmp_path: Path) -> Iterator[str]:
    app = ThreadingHTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=app.serve_forever, daemon=True).start()
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    (root / "product" / "designs").mkdir(parents=True)
    (root / "product" / "docs" / "one.md").write_text(
        "# One\n\nwords\n\n```mermaid\ngraph TD; A-->B\n```\n"
    )
    (root / "product" / "designs" / "look.yaml").write_text(
        "view: Home\ntitle: Look\nchosen: null\noptions:\n"
        "- id: a\n  file: a.html\n  note: file\n"
        f"- id: b\n  url: http://127.0.0.1:{app.server_address[1]}/\n  note: app\n"
        "- id: c\n  url: https://evil.example/\n  note: refused\n"
    )
    (root / "product" / "designs" / "a.html").write_text("<h1>option</h1><script>1</script>")
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()
    app.shutdown()


def test_the_board_shows_a_document_an_option_an_app_and_an_error_with_no_violation(
    board: str,
) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        violations: list[str] = []
        tab.on(
            "console",
            lambda m: violations.append(m.text) if "Content Security Policy" in m.text else None,
        )
        for address in ("#doc/one", "#look/a", "#look/b", "#look/c"):
            tab.goto(board + address)
            tab.wait_for_timeout(1500)
        app = next((f for f in tab.frames if "127.0.0.1" in f.url), None)
        assert app is not None
        assert "the app" in app.inner_text("body")
        # the refused option: a srcdoc frame with the reason, and no address
        refused = tab.eval_on_selector_all("#ov-body iframe", "fs => fs.map(f => f.srcdoc)")
        assert any("cannot be shown" in text for text in refused)
        assert violations == [], violations
        browser.close()
