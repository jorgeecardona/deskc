# pyright: basic
"""A link to a design opens it in the reading pane, with its options in tabs (DK-30)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server
from deskc.store import Project

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def board(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    (root / "product" / "docs" / "one.md").write_text("# One\n")
    project = Project("repo", root)
    for option in ("a", "b", "c"):
        project.propose_option(
            "look", option, f"<h1>Page {option}</h1>", f"note of {option}", view="web:/", width=1280
        )
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def selected(tab: Any, option: str) -> None:
    """Wait for the reading pane to show ``option`` and its address."""
    tab.wait_for_function(
        "o => !document.getElementById('overlay').hidden && location.hash === '#look/' + o"
        " && document.querySelector('#ov-tabs [aria-selected=true] b').textContent.split(' ')[0]"
        " === o.toUpperCase()",
        arg=option,
    )


def test_a_design_link_opens_the_reading_pane(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        tab.goto(f"{board}#look")
        selected(tab, "a")
        notes = tab.locator("#ov-tabs small").all_inner_texts()
        assert notes == ["note of a", "note of b", "note of c"]

        tab.click("#ov-tabs button >> nth=2")
        selected(tab, "c")
        tab.go_back()
        selected(tab, "a")

        tab.goto(f"{board}#look/b")
        selected(tab, "b")
        with tab.expect_response("**/api/choose"):
            tab.click("#ov-choose")
        tab.reload()  # this server has no file watcher to tell the page
        tab.wait_for_selector("#ov-tabs button.chosen.current")

        # A press in the list opens the chosen option, and Back returns to the document.
        tab.goto(f"{board}#doc/one")
        tab.click("#side .item.design")
        selected(tab, "b")
        tab.go_back()
        tab.wait_for_function("location.hash === '#doc/one'")

        # An option that is gone falls back, and Close leaves nothing open.
        tab.goto(f"{board}#look/gone")
        selected(tab, "b")
        tab.click("#ov-close")
        tab.wait_for_function("document.getElementById('overlay').hidden")
        browser.close()
