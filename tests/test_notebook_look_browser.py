# pyright: basic
"""Pick a notebook theme in Settings, in a real browser. Skipped without Chromium (DK-23)."""

from __future__ import annotations

import base64
import json
import struct
import threading
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")


def png() -> str:
    """A 40 by 20 picture, for the output of a cell that plots."""
    row = b"\x00" + b"\x1f\x6f\xb5" * 40
    raw = zlib.compress(row * 20)

    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    head = struct.pack(">IIBBBBB", 40, 20, 8, 2, 0, 0, 0)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")
    return base64.b64encode(data).decode()


def cell(source: str, *outputs: dict[str, Any]) -> dict[str, Any]:
    return {
        "cell_type": "code",
        "execution_count": 1,
        "metadata": {},
        "source": source,
        "outputs": list(outputs),
    }


@pytest.fixture
def board(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "space"
    (root / "nb").mkdir(parents=True)
    table = "<table><thead><tr><th>day</th><th>n</th></tr></thead><tbody><tr><td>Mon</td><td>3</td></tr></tbody></table>"
    book = {
        "nbformat": 4,
        "metadata": {},
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": "# Rentals\n\nWeekly demand."},
            cell(
                "import pandas as pd\nprint('hi')  # say it\n",
                {"output_type": "stream", "name": "stdout", "text": "hi\n"},
            ),
            cell("df.head()", {"output_type": "display_data", "data": {"text/html": table}}),
            cell("plot()", {"output_type": "display_data", "data": {"image/png": png()}}),
        ],
    }
    (root / "nb" / "sales.ipynb").write_text(json.dumps(book))
    (root / "deskc.toml").write_text('[[space]]\nname = "nb"\npath = "nb"\ninclude = "*.ipynb"\n')
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/#doc/nb-sales"
    server.shutdown()
    server.server_close()


def notebook_frame(tab: Any) -> Any:
    """The frame of the notebook page, once the board has finished loading it."""
    tab.wait_for_selector("iframe")
    tab.wait_for_timeout(1500)  # the board loads the page a second time at the start
    page = next(f for f in tab.frames if "/docs/nb-sales.html" in f.url and "inner=1" in f.url)
    page.wait_for_selector(".nb-row.in")
    return page


def test_picking_a_theme_changes_the_open_notebook_with_no_reload(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 900})
        tab.goto(board)
        page = notebook_frame(tab)
        page.evaluate("window.sameLoad = 1")  # gone if the page loads again

        def css(selector: str, prop: str) -> str:
            """The style of the page, after the board's message has arrived."""
            tab.wait_for_timeout(250)
            return page.eval_on_selector(selector, f"e => getComputedStyle(e).{prop}")

        assert css(".nb-row.in", "backgroundColor") == "rgb(240, 237, 232)"  # warm, the default
        assert css(".nb-prompt", "color") == "rgb(26, 104, 173)"

        tab.click("#settings-open")
        tab.click('.nbp[data-theme="dark"]')
        assert css(".nb-row.in", "backgroundColor") == "rgb(30, 30, 30)"
        assert page.evaluate("window.sameLoad") == 1  # no reload
        for selector in (".nb-box pre", ".nb-body pre", ".nb-prompt"):
            assert "monospace" in css(selector, "fontFamily")

        tab.fill("#nb-accent", "#ff0000")
        assert css(".nb-prompt", "color") == "rgb(255, 0, 0)"
        tab.select_option("#nb-size", "xl")
        assert css(".nb-cell", "fontSize") == "22.1px"

        tab.reload()  # the choice is kept in the browser
        page = notebook_frame(tab)
        assert page.eval_on_selector(".nb-row.in", "e => getComputedStyle(e).backgroundColor") == (
            "rgb(30, 30, 30)"
        )

        tab.click("#settings-open")
        tab.click("#nb-reset")
        assert css(".nb-row.in", "backgroundColor") == "rgb(240, 237, 232)"
        assert css(".nb-prompt", "color") == "rgb(26, 104, 173)"
        assert css(".nb-cell", "fontSize") == "17px"

        tab.click('.nbp[data-theme="dark"]')
        tab.emulate_media(media="print")  # a dark cell prints light
        assert css(".nb-row.in", "backgroundColor") == "rgb(240, 237, 232)"
        browser.close()
