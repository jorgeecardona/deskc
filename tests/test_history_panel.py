# pyright: basic
"""The History panel of a document, in a real browser. Skipped without Chromium (DK-20)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server
from deskc.store import Project

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def board(tmp_path: Path) -> Iterator[tuple[str, Project]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = tmp_path / "shop"
    project = Project("shop", folder)
    project.write_document("plan", "# Plan\n\nHotel: Alfama Inn\n", author="agent")
    project.write_document("plan", "# Plan\n\nHotel: Baixa Rooms\n", author="agent")
    project.write_document(
        "plan", "# Plan\n\nHotel: Baixa Rooms\n\nSunday: Sintra\n", author="Jorge"
    )
    name = boards.add(folder).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/", project
    server.shutdown()
    server.server_close()


def test_the_panel_groups_names_compares_and_restores(board: tuple[str, Project]) -> None:
    url, project = board
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        tab.goto(url + "#doc/plan")
        tab.click("#ov-history")
        rows = tab.locator("#ov-hist .row")
        rows.first.wait_for()
        assert rows.count() == 2  # two agent edits are one version, the person's is another
        assert "Current version" in rows.nth(0).inner_text()
        assert "2 edits" in rows.nth(1).inner_text()
        assert "today" in tab.locator("#ov-hist .day").first.inner_text().lower()

        rows.nth(0).click()  # the person's version, against the one before
        tab.locator("#hist-text .line.add", has_text="Sunday: Sintra").wait_for()
        assert tab.locator("#hist-text .line.del").count() == 0

        tab.locator("#hist-against").select_option("current")
        rows.nth(1).click()
        tab.locator("#hist-text .line.add", has_text="Sintra").wait_for()  # one against now

        tab.once("dialog", lambda d: d.accept("Before the review"))
        tab.click("#hist-name")
        tab.locator("#ov-hist .row", has_text="Before the review").wait_for()

        tab.click("#hist-restore")
        tab.locator("#ov-hist .row").nth(0).wait_for()
        tab.wait_for_function("document.querySelectorAll('#ov-hist .row').length === 3")
        assert "restored from" in tab.locator("#ov-hist .row").nth(0).inner_text()
        browser.close()
    assert project.read_document("plan") == "# Plan\n\nHotel: Baixa Rooms\n"
    assert [v.name for v in project.list_versions("plan")] == [None, None, "Before the review"]
