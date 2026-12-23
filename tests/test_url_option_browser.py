# pyright: basic
"""An option with a bad url shows its error and no frame address (23-12-2026 issue)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")

DESIGN = """view: Home
title: Links
chosen: null
options:
- id: a
  url: https://evil.example/x
  note: not on this computer
- id: b
  url: http://127.0.0.1:9/
  note: on this computer
"""


@pytest.fixture
def board(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "designs").mkdir(parents=True)
    (root / "product" / "designs" / "links.yaml").write_text(DESIGN)
    (root / "product" / "designs" / "noview.yaml").write_text("title: no view\noptions: []\n")
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def test_a_bad_url_option_has_no_address_and_a_good_one_has_no_forms(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        tab.goto(f"{board}#links/a")
        tab.wait_for_selector("#ov-body iframe")
        frames = tab.eval_on_selector_all(
            "#ov-body iframe",
            "fs => fs.map(f => ({src: f.getAttribute('src'), doc: f.getAttribute('srcdoc'),"
            " sandbox: f.getAttribute('sandbox')}))",
        )
        bad, good = frames
        assert bad["src"] is None
        assert "cannot be shown" in bad["doc"]
        assert bad["sandbox"] == ""
        assert good["src"] == "http://127.0.0.1:9/"
        assert "allow-forms" not in good["sandbox"]
        problems = tab.inner_text("#side-docs")
        assert "designs/noview.yaml" in problems
        browser.close()
