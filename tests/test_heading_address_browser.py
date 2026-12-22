# pyright: basic
"""The address of a document carries its heading: #doc/slug/heading (DK-29)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")

FILLER = "\n\n".join(f"Paragraph {n} of filler text for the page." for n in range(120))
HEADING = "Bessel_lemma: zero two"
ANCHOR = "bessel_lemma-zero-two"


@pytest.fixture
def board(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    docs = root / "product" / "docs"
    docs.mkdir(parents=True)
    (docs / "one.md").write_text(f"# One\n\n[go]({'two.md'}#{ANCHOR})\n\n{FILLER}\n")
    (docs / "two.md").write_text(f"# Two\n\n{FILLER}\n\n## {HEADING}\n\ntarget text\n\n{FILLER}\n")
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def frame_of(tab: Any, slug: str) -> Any:
    """The frame of the document on show (not the hidden one that only checks it)."""
    selector = f"iframe:not(.check)[src*='/docs/{slug}.html']"
    tab.wait_for_selector(selector, state="attached")
    page = tab.query_selector(selector).content_frame().child_frames[0]
    page.wait_for_selector("h1")
    return page


def heading_in_view(page: Any) -> bool:
    """Wait for the board to scroll to the heading: it does so once the page is ready."""
    page.wait_for_function(
        "n => { const h = [...document.querySelectorAll('h2')].find(e => e.textContent.includes(n));"
        " const r = h.getBoundingClientRect(); return r.top > -5 && r.top < innerHeight / 2; }",
        arg="zero two",
    )
    return True


def test_the_address_carries_the_heading(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        tab.goto(f"{board}#doc/one")
        frame_of(tab, "one").click("a")
        two = frame_of(tab, "two")
        assert heading_in_view(two)
        assert tab.evaluate("location.hash") == f"#doc/two/{ANCHOR}"
        assert tab.inner_text("#ov-back").startswith("Back to One")

        fresh = browser.new_page(viewport={"width": 1280, "height": 800})
        fresh.goto(f"{board}#doc/two/{ANCHOR}")
        assert heading_in_view(frame_of(fresh, "two"))

        # Back returns to the first document, and the old address still opens a document.
        tab.go_back()
        frame_of(tab, "one")
        assert tab.evaluate("location.hash") == "#doc/one"
        old = browser.new_page()
        old.goto(f"{board}#doc/two")
        assert frame_of(old, "two").is_visible("h1")
        browser.close()


def test_pressing_a_heading_sets_the_address(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        tab.goto(f"{board}#doc/two")
        two = frame_of(tab, "two")
        two.click("h2")
        tab.wait_for_function(f"location.hash === '#doc/two/{ANCHOR}'")
        tab.go_back()
        tab.wait_for_function("location.hash === '#doc/two'")
        browser.close()


# A page that draws slowly, as a long Lean file does while its code is coloured.
SLOW_DRAWING = "window.deskcReady = new Promise((done) => setTimeout(done, 2500));"


def test_a_slow_space_page_still_goes_to_the_heading_on_the_first_load(tmp_path: Path) -> None:
    """The page of a space file is loaded again when the board connects, before it is drawn."""
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "lean").mkdir(parents=True)
    (root / "lean" / "mod.md").write_text(f"# Mod\n\n{FILLER}\n\n## {HEADING}\n\n{FILLER}\n")
    (root / "deskc.toml").write_text('[[space]]\nname = "m"\npath = "lean"\n')
    url = f"http://{boards.add(root).project.name}.localhost:{server.server_address[1]}/"
    try:
        with sync_api.sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(
                    args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"]
                )
            except sync_api.Error as error:  # no browser installed
                pytest.skip(str(error))
            tab = browser.new_page(viewport={"width": 1280, "height": 800})
            tab.add_init_script(SLOW_DRAWING)
            loads: list[str] = []
            tab.on(
                "request", lambda r: loads.append(r.url) if "/docs/m-mod.html" in r.url else None
            )
            tab.goto(f"{url}#doc/m-mod/{ANCHOR}")
            tab.wait_for_timeout(1500)
            assert len(loads) > 1, "the page was not loaded again: this test proves nothing"
            assert heading_in_view(frame_of(tab, "m-mod"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
