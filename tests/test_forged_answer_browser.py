# pyright: basic
"""A document's own code cannot record an answer or a label for the person (23-12-2026 issue)."""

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

ASK = "```ask\nquestion: Which?\nid: pick\noptions: [A, B]\n```\n"
FORGE = """```react
export default function Forge() {
  const send = () => parent.postMessage({ deskc: "answer", ask: "pick", choices: ["A"] }, "*");
  const label = () => parent.postMessage(
    { deskc: "label", block: "x", item: "1", answer: "accept", label: "pos" }, "*");
  return <div><button id="forge" onClick={send}>forge</button>
    <button id="forge-label" onClick={label}>label</button></div>;
}
```
"""


@pytest.fixture
def board(tmp_path: Path) -> Iterator[tuple[str, Project]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    board = boards.add(root)
    board.project.write_document("forged", f"# Forged\n\n{ASK}\n{FORGE}")
    board.project.write_document("plain", f"# Plain\n\n{ASK}")
    yield f"http://{board.project.name}.localhost:{server.server_address[1]}/", board.project
    server.shutdown()
    server.server_close()


def page_frame(tab: Any, name: str) -> Any:
    """The frame of the page of a document: the one the wrapper holds."""
    tab.wait_for_function(
        "n => [...document.querySelectorAll('iframe')].length > 0 && n.length > 0", arg=[name]
    )
    for _ in range(60):
        found = [f for f in tab.frames if f"/docs/{name}.html" in f.url and "ht=" in f.url]
        if found:
            return found[0]
        tab.wait_for_timeout(250)
    raise AssertionError("the page did not load")


def test_a_forged_answer_waits_for_the_person_and_a_forged_label_is_refused(
    board: tuple[str, Project],
) -> None:
    address, project = board
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        tab.goto(f"{address}#doc/forged")
        frame = page_frame(tab, "forged")
        frame.wait_for_selector("#forge")

        frame.click("#forge")
        tab.wait_for_selector("#confirm-bar:not([hidden])")
        assert "code of this document" in tab.inner_text("#confirm-bar")
        assert project.load_notes() == []  # nothing is written before the person presses
        tab.click("#confirm-bar >> text=Cancel")
        tab.wait_for_selector("#confirm-bar", state="hidden")
        assert project.load_notes() == []

        frame.click("#forge-label")
        tab.wait_for_timeout(800)
        assert project.load_notes() == []
        assert tab.locator("#confirm-bar").is_hidden()  # a label gets no bar: it is refused

        frame.click("#forge")
        tab.wait_for_selector("#confirm-bar:not([hidden])")
        tab.click("#confirm-bar >> text=Confirm")
        tab.wait_for_function("() => document.getElementById('confirm-bar').hidden")
        for _ in range(40):
            if project.load_notes():
                break
            tab.wait_for_timeout(250)
        assert [n.kind for n in project.load_notes()] == ["answer"]
        browser.close()


def test_a_press_in_a_page_without_author_code_is_sent_without_a_bar(
    board: tuple[str, Project],
) -> None:
    address, project = board
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        tab.goto(f"{address}#doc/plain")
        frame = page_frame(tab, "plain")
        frame.click("label:has-text('A')")
        frame.click("button:has-text('Send')")
        for _ in range(40):
            if project.load_notes():
                break
            tab.wait_for_timeout(250)
        assert [n.kind for n in project.load_notes()] == ["answer"]
        assert tab.locator("#confirm-bar").is_hidden()
        browser.close()
