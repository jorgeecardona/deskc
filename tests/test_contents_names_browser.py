# pyright: basic
"""The contents list shows short names, full on hover, and wraps a long one, in a real browser."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")

LONG = "Bessel.Bracket." + "averyveryverylongnamewithoutanybreak" * 2


@pytest.fixture
def board(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    docs = root / "product" / "docs"
    docs.mkdir(parents=True)
    names = ["Bessel.Bracket.fpv", "Bessel.Bracket.fpv_zero", LONG]
    (docs / "one.md").write_text(
        "# Notes\n\n" + "\n\n".join(f"## {n}\n\ntext" for n in names) + "\n"
    )
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def test_the_contents_list_shortens_and_wraps(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1600, "height": 800})
        tab.goto(f"{board}#doc/one")
        selector = "iframe:not(.check)[src*='/docs/one.html']"
        tab.wait_for_selector(selector, state="attached")
        page = tab.query_selector(selector).content_frame().child_frames[0]
        buttons = page.locator("[data-deskc=contents] button")
        buttons.first.wait_for()
        assert buttons.first.inner_text().replace("\u200b", "") == "fpv"
        assert buttons.first.get_attribute("title") == "Bessel.Bracket.fpv"
        nav = page.locator("[data-deskc=contents]")
        assert nav.evaluate("n => n.scrollWidth <= n.clientWidth")
        assert page.locator("h2").first.inner_text() == "Bessel.Bracket.fpv"
        browser.close()
