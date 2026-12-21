# pyright: basic
"""A space with ``recent = false`` is not in "Recent", in a real browser."""

from __future__ import annotations

import os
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
    (root / "product" / "docs").mkdir(parents=True)
    for folder, count in (("mine", 6), ("proofs", 3)):
        (root / folder).mkdir()
        for n in range(count):
            path = root / folder / f"{folder}{n}.md"
            path.write_text(f"# {folder} {n}\n")
            if folder == "proofs":  # the newest files of all
                os.utime(path, (4_000_000_000, 4_000_000_000))
    (root / "deskc.toml").write_text(
        '[[space]]\nname = "mine"\npath = "mine"\n'
        '[[space]]\nname = "proofs"\npath = "proofs"\nrecent = false\n'
    )
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def test_the_quiet_space_is_not_in_recent(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 900})
        tab.goto(board)
        recent = tab.locator('#side-docs [data-key^="recent:"]')
        recent.first.wait_for()
        keys = recent.evaluate_all("rows => rows.map(r => r.dataset.key)")
        assert len(keys) == 5
        assert all(key.startswith("recent:mine") for key in keys)
        assert tab.locator('#side-docs [data-key^="doc:proofs"]').count() == 3
        browser.close()
