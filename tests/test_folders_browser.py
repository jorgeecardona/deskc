# pyright: basic
"""A found folder shows with its mark, and Add folder works, in a real browser (DK-24)."""

from __future__ import annotations

import threading
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def board(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    for folder in ("docs/adr", "notes"):
        (root / folder).mkdir(parents=True)
    (root / "docs" / "adr" / "0001.md").write_text("# Use TOML\n\ntext\n")
    (root / "docs" / "adr" / "0002.md").write_text("# No database\n\ntext\n")
    (root / "notes" / "only.md").write_text("# Only one\n\ntext\n")
    (root / "deskc.toml").write_text("# keep me\n")
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/", root
    server.shutdown()
    server.server_close()


def test_a_found_folder_has_a_mark_and_add_folder_writes_deskc_toml(
    board: tuple[str, Path],
) -> None:
    url, root = board
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 900})
        tab.goto(url)
        tab.wait_for_selector("#side h3.group")
        assert "docs-adr · read-only · found" in tab.inner_text("#side")

        tab.click("#settings-open")
        assert "docs-adr" in tab.inner_text("#folder-list")
        tab.fill("#folder-path", "../outside")
        tab.click("#folder-go")
        tab.wait_for_function(
            "() => document.getElementById('folder-msg').classList.contains('bad')"
        )
        assert "inside the repository" in tab.inner_text("#folder-msg")

        tab.fill("#folder-path", "notes")
        tab.click("#folder-go")
        tab.wait_for_function(
            "() => document.getElementById('folder-msg').textContent.startsWith('Added')"
        )
        text = (root / "deskc.toml").read_text()
        assert text.startswith("# keep me\n")
        assert tomllib.loads(text)["space"] == [
            {"name": "notes", "path": "notes", "include": "*.md"}
        ]
        tab.wait_for_function(
            "() => document.getElementById('side').innerText.includes('notes · read-only')"
        )

        tab.click("#folder-list button")  # Pin the found docs-adr
        tab.wait_for_function(
            "() => !document.getElementById('side').innerText.includes('· found')"
        )
        assert [s["name"] for s in tomllib.loads((root / "deskc.toml").read_text())["space"]] == [
            "notes",
            "docs-adr",
        ]
        browser.close()
