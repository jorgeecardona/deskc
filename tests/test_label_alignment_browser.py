# pyright: basic
"""In a real browser: every written line has the id of the ticket on the screen at the key press.

Runs on a copy of the support tickets sample: fast keys, a press while the hub is still writing
the last one, Z then a key, S, and a reload half way.
"""

from __future__ import annotations

import json
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deskc.label_block import labels_folder
from deskc.labels import read_lines
from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")

SAMPLE = Path(__file__).parent / "label_sample"
TEXTS = {
    json.loads(x)["text"]: json.loads(x)["id"]
    for x in (SAMPLE / "support-tickets.jsonl").read_text().splitlines()
}
LABELS = ["billing", "bug", "how-to", "feature", "other"]  # keys 1 to 5
RECORD = """
window.__pressed = [];
addEventListener("keydown", (e) => {
  if (/^[1-5sz]$/i.test(e.key)) {
    window.__pressed.push([e.key.toLowerCase(), document.querySelector(".dl-item")?.textContent ?? null]);
  }
}, true);
"""  # registered first, so it sees the screen before the page reacts to the key


@pytest.fixture
def site(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    project = boards.add(root).project
    project.write_document("tickets", (SAMPLE / "doc.md").read_text())
    folder = project.data_folder("tickets")
    folder.mkdir(parents=True)
    for name in ("support-scheme.json", "support-tickets.jsonl"):
        shutil.copy(SAMPLE / name, folder / name)
    out = labels_folder(folder) / "support-tickets-labels.jsonl"
    yield f"http://{project.name}.localhost:{server.server_address[1]}/", out
    server.shutdown()
    server.server_close()


@pytest.fixture
def tab() -> Iterator[Any]:
    with sync_api.sync_playwright() as pw:
        try:
            chromium = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        page = chromium.new_page(viewport={"width": 1200, "height": 900})
        page.add_init_script(RECORD)
        yield page
        chromium.close()


def open_block(tab: Any, url: str) -> Any:
    tab.goto(f"{url}#doc/tickets")
    frame = tab.frame_locator("iframe").first.frame_locator("iframe").first
    frame.locator(".dl-item").click()  # the keys go to the block
    return frame


def pressed(tab: Any) -> list[list[str]]:
    for frame in tab.frames:
        found = frame.evaluate("window.__pressed ?? []")
        if found:
            return found
    return []


def written(out: Path) -> list[tuple[str, str | None]]:
    """The (id, label or answer) of each line: an undo line is shown as 'undo'."""
    return [(x.id, "undo" if x.undo else (x.label or x.answer)) for x in read_lines(out)]


def expected(keys: list[list[str]]) -> list[tuple[str, str | None]]:
    """What each key must write, from the ticket text that was on the screen at the press."""
    lines: list[tuple[str, str | None]] = []
    for key, text in keys:
        if key == "z":
            continue
        lines.append((TEXTS[text], "skip" if key == "s" else LABELS[int(key) - 1]))
    return lines


def test_five_fast_presses_each_save_the_ticket_on_the_screen(
    site: tuple[str, Path], tab: Any
) -> None:
    url, out = site
    frame = open_block(tab, url)
    for key in "23245":
        tab.keyboard.press(key)  # no wait between keys
    frame.get_by_text("5 done").wait_for()
    tab.wait_for_timeout(400)
    keys = pressed(tab)
    assert [t for _, t in keys] == list(TEXTS)[:5]  # each press saw the next ticket
    assert (
        written(out)
        == expected(keys)
        == [
            ("t01", "bug"),
            ("t02", "how-to"),
            ("t03", "bug"),
            ("t04", "feature"),
            ("t05", "other"),
        ]
    )


def test_presses_while_the_hub_is_still_writing_are_kept_in_order(
    site: tuple[str, Path], tab: Any
) -> None:
    url, out = site

    tab.add_init_script(
        """
        const send = window.fetch.bind(window);
        window.fetch = (url, ...rest) => String(url).includes("/api/label")
          ? new Promise((done) => setTimeout(done, 800)).then(() => send(url, ...rest))
          : send(url, ...rest);  // the hub's reply comes 800 ms late
        """
    )
    frame = open_block(tab, url)
    for key in "1234":
        tab.keyboard.press(key)
        tab.wait_for_timeout(100)
    for _ in range(50):  # the writes go one after the other, 800 ms each
        if len(read_lines(out)) >= 4:
            break
        tab.wait_for_timeout(200)
    keys = pressed(tab)
    assert [t for _, t in keys] == list(TEXTS)[:4]
    assert (
        written(out)
        == expected(keys)
        == [
            ("t01", "billing"),
            ("t02", "bug"),
            ("t03", "how-to"),
            ("t04", "feature"),
        ]
    )
    assert "4 done" in frame.locator(".dl-head").inner_text()


def test_z_then_a_key_rewrites_the_ticket_that_was_shown(site: tuple[str, Path], tab: Any) -> None:
    url, out = site
    frame = open_block(tab, url)
    tab.keyboard.press("1")
    tab.keyboard.press("2")
    frame.get_by_text("2 done").wait_for()
    tab.keyboard.press("z")  # t02 is on the screen again
    tab.keyboard.press("5")
    frame.get_by_text("2 done").wait_for()
    tab.wait_for_timeout(400)
    keys = pressed(tab)
    assert [t for _, t in keys][2:] == [list(TEXTS)[2], list(TEXTS)[1]]  # z saw t03, then 5 saw t02
    assert written(out) == [
        ("t01", "billing"),
        ("t02", "bug"),
        ("t02", "undo"),
        ("t02", "other"),
    ]


def test_s_skips_the_ticket_that_was_shown(site: tuple[str, Path], tab: Any) -> None:
    url, out = site
    frame = open_block(tab, url)
    tab.keyboard.press("s")
    tab.keyboard.press("3")
    tab.keyboard.press("s")
    frame.get_by_text("1 done, 2 skipped").wait_for()
    tab.wait_for_timeout(400)
    assert (
        written(out)
        == expected(pressed(tab))
        == [
            ("t01", "skip"),
            ("t02", "how-to"),
            ("t03", "skip"),
        ]
    )


def test_after_a_reload_the_next_key_saves_the_next_ticket(
    site: tuple[str, Path], tab: Any
) -> None:
    url, out = site
    frame = open_block(tab, url)
    tab.keyboard.press("1")
    tab.keyboard.press("2")
    frame.get_by_text("2 done").wait_for()
    tab.wait_for_timeout(400)
    tab.reload()
    frame = open_block(tab, url)
    assert list(TEXTS)[2] in frame.locator(".dl-item").inner_text()
    tab.keyboard.press("4")
    tab.wait_for_timeout(400)
    assert written(out) == [("t01", "billing"), ("t02", "bug"), ("t03", "feature")]
