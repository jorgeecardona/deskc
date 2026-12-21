# pyright: basic
"""A typo in the search box finds the right document first, in a real browser (DK-26)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def board(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    docs = root / "product" / "docs"
    docs.mkdir(parents=True)
    (docs / "trip.md").write_text("# Lisbon trip\n\nWe fly on Monday.\n")
    (docs / "budget.md").write_text("# Budget\n\nRent, food and a day in Lisbon.\n")
    (docs / "other.md").write_text("# Other\n\nNothing about it.\n")
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def test_a_typo_in_the_search_box_finds_the_document_first(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 900})
        tab.goto(board)
        tab.wait_for_selector("#side-find")
        tab.fill("#side-find", "lisbn")
        tab.wait_for_selector("#side-docs mark")
        rows = tab.locator("#side-docs .item")
        assert "Lisbon trip" in rows.nth(0).inner_text()
        assert tab.locator("#side-docs mark").first.inner_text() == "Lisbon"
        assert "Other" not in tab.inner_text("#side-docs")
        browser.close()
