# pyright: basic
"""No canvas: designs and screenshots open in the pane, and unopened options are checked (DK-31)."""

from __future__ import annotations

import struct
import threading
import time
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deskc.projects import Registry
from deskc.reports import version_of
from deskc.server import Boards, ProjectBoard, make_server, publish_file_changes
from deskc.store import Project

sync_api = pytest.importorskip("playwright.sync_api")

BROKEN = "<h1>Page</h1><script>missingThing()</script>"


def png(width: int, height: int) -> bytes:
    """A grey picture of this size."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    head = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    rows = (b"\x00" + b"\x99" * width) * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


@pytest.fixture
def site(tmp_path: Path) -> Iterator[tuple[str, Project, ProjectBoard]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    (root / "product" / "docs" / "one.md").write_text("# One\n")
    project = Project("repo", root)
    project.propose_option("look", "a", "<h1>Page a</h1>", "note of a", ("DK-31",), view="web:/")
    board = boards.add(root)
    yield f"http://{board.project.name}.localhost:{server.server_address[1]}/", project, board
    server.shutdown()
    server.server_close()


@pytest.fixture
def browser() -> Iterator[Any]:
    with sync_api.sync_playwright() as pw:
        try:
            chromium = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        yield chromium
        chromium.close()


def reported(tab: Any, board: ProjectBoard, target: str, source: str) -> list[str]:
    """The problems the page reports for this version of ``target``. Waits for the report."""
    end = time.monotonic() + 8
    while time.monotonic() < end:
        report = board.reports.get(target)
        if report and report.version == version_of(source):
            return [p.message for p in report.problems]
        tab.wait_for_timeout(100)
    raise AssertionError(f"no report for {target}")


def home(tab: Any) -> str:
    """Wait for the empty page and return its words."""
    tab.wait_for_function("document.getElementById('overlay').hidden")
    return tab.inner_text("#home")


@pytest.mark.parametrize("other", ["#doc/one", "#look/a", "#board"])
def test_a_broken_option_that_is_not_on_show_is_reported(
    site: tuple[str, Project, ProjectBoard], browser: Any, other: str
) -> None:
    url, project, board = site
    tab = browser.new_page()
    tab.goto(f"{url}{other}")
    tab.wait_for_function("document.getElementById('live').className === 'on'")
    end = time.monotonic() + 5
    while not board.feed.count() and time.monotonic() < end:
        tab.wait_for_timeout(50)
    publish_file_changes(board)  # the first look only remembers the files
    project.propose_option("look", "b", BROKEN, "broken")
    publish_file_changes(board)
    assert any("missingThing" in m for m in reported(tab, board, "look/b", BROKEN))
    assert tab.evaluate("location.hash") == other


def test_a_broken_option_written_before_the_page_opened_is_reported(
    site: tuple[str, Project, ProjectBoard], browser: Any
) -> None:
    url, project, board = site
    project.propose_option("look", "b", BROKEN, "broken")
    tab = browser.new_page()
    tab.goto(f"{url}#doc/one")
    assert any("missingThing" in m for m in reported(tab, board, "look/b", BROKEN))


def test_closing_shows_an_empty_page_and_every_path_opens_the_pane(
    site: tuple[str, Project, ProjectBoard], browser: Any
) -> None:
    url, _, board = site
    tab = browser.new_page(viewport={"width": 1280, "height": 800})

    def shows(title: str) -> None:
        tab.wait_for_function(
            "t => !document.getElementById('overlay').hidden"
            " && document.getElementById('ov-title').textContent === t",
            arg=title,
        )

    tab.goto(f"{url}#look")
    shows("look")
    assert tab.inner_text("#ov-serves") == "serves DK-31"
    tab.click("#ov-close")
    assert "Nothing is open" in home(tab)
    assert tab.evaluate("location.hash") == "#board"
    assert not tab.locator("#viewport, #fit, #hint").count()
    assert not tab.get_by_role("button", name="Board").count()

    tab.goto(f"{url}#board")
    tab.reload()
    home(tab)
    for query in ("?focus=look/a", "?embed=1&focus=look/a", "?embed=1"):
        fresh = browser.new_page()
        fresh.goto(f"{url}{query}")
        fresh.wait_for_selector("#overlay:not([hidden])")
        fresh.close()

    tab.evaluate(
        "() => onAgent({ id: 'x', name: 'Agent', color: '#000', action: 'looking', target: 'look/a' })"
    )
    tab.click("#side details.agents summary")
    tab.click("#side .agent")
    shows("look")

    # A screenshot: paste it, pin a note on it, remove it.
    tab.evaluate(
        """async bytes => {
          const data = new DataTransfer();
          data.items.add(new File([new Uint8Array(bytes)], "x.png", { type: "image/png" }));
          window.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data }));
        }""",
        list(png(300, 200)),
    )
    shows("Screenshot")
    tab.click("#ov-pin")
    tab.click(".ov-shot img")
    tab.fill("#ov-text", "this corner")
    publish_file_changes(board)  # the first look only remembers the files
    with tab.expect_response("**/api/note"):
        tab.click("#ov-add")
    with tab.expect_response("**/api/notes"):
        publish_file_changes(board)
    tab.wait_for_selector("#ov-thread .pin-n")
    tab.wait_for_selector(".ov-shot .marker")
    tab.click("#ov-close")
    tab.click("#side-docs button:has(small:text('.png'))")
    shows("Screenshot")
    tab.once("dialog", lambda dialog: dialog.accept())
    tab.click("#ov-remove")
    home(tab)
    tab.wait_for_selector("#side-docs button:has(small:text('.png'))", state="detached")
    assert not list(board.project.shots.glob("*.png"))
