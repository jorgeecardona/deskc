# pyright: basic
"""Name chips: a page shows its own name and who else has the project open (DK-32)."""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")

NAMES = "() => [...document.querySelectorAll('#people .chip')].map(c => c.textContent)"


@pytest.fixture
def board(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    (root / "product" / "docs" / "one.md").write_text("# One\n")
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def chips(tab: Any, count: int) -> list[str]:
    """The names at the top right, once there are ``count`` of them."""
    tab.wait_for_function(
        "n => document.querySelectorAll('#people .chip').length === n", arg=count, timeout=15000
    )
    return tab.evaluate(NAMES)


def test_two_people_see_each_other_until_one_leaves(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        first = browser.new_context().new_page()
        first.goto(board)
        (mine,) = chips(first, 1)
        assert re.fullmatch(r"Guest-\w+ \(you\)", mine)

        other = browser.new_context()
        second = other.new_page()
        second.goto(board)
        here = chips(second, 2)
        assert here[1] == mine.removesuffix(" (you)")
        assert chips(first, 2) == [mine, here[0].removesuffix(" (you)")]

        other.close()
        assert chips(first, 1) == [mine]
        browser.close()
