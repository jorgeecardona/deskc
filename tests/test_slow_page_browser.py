# pyright: basic
"""A page that is slow or does not load never leaves the reading pane blank."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def site(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    (root / "product" / "docs" / "one.md").write_text("# One\n\nwords\n")
    board = boards.add(root)
    yield f"http://{board.project.name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


@pytest.fixture
def tab() -> Iterator[Any]:
    with sync_api.sync_playwright() as pw:
        try:
            chromium = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        page = chromium.new_page()
        page.add_init_script("window.deskcSlowMs = 300; window.deskcGiveUpMs = 1500;")
        yield page
        chromium.close()


def test_a_slow_page_says_loading_then_shows(site: str, tab: Any) -> None:
    held: list[Any] = []

    def hold_the_first(route: Any) -> None:
        held.append(route)
        if len(held) > 1:  # the page inside the wrapper
            route.continue_()

    tab.route("**/docs/one.html*", hold_the_first)
    tab.goto(f"{site}#doc/one")
    tab.wait_for_function("() => document.getElementById('ov-status')?.hidden === false")
    assert "Loading" in tab.inner_text("#ov-status")
    held[0].continue_()
    tab.wait_for_function("() => document.getElementById('ov-status').hidden")


def test_a_page_that_does_not_load_has_a_retry(site: str, tab: Any) -> None:
    asked: list[Any] = []

    def never_answer_the_first(route: Any) -> None:
        asked.append(route)
        if len(asked) > 1:
            route.continue_()

    tab.route("**/docs/one.html*", never_answer_the_first)
    tab.goto(f"{site}#doc/one")
    tab.wait_for_function(
        "() => document.getElementById('ov-status')?.textContent.includes('Retry')"
    )
    assert "did not load" in tab.inner_text("#ov-status")
    tab.click("#ov-status button")
    tab.wait_for_function("() => document.getElementById('ov-status').hidden")
    assert len(asked) == 2
