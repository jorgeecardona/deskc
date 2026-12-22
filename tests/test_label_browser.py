# pyright: basic
"""In a real browser: number keys save at once, Z undoes, and the board keys stay out."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deskc.label_block import labels_folder
from deskc.labels import current
from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")

DOC = "# Tweets\n\n```label\ndata: tweets.jsonl\nscheme: scheme.json\nlabels: out.jsonl\n```\n"
ITEMS = [{"id": f"t{n}", "text": f"item number {n}"} for n in range(1, 5)]
SCHEME = {
    "version": 1,
    "task": "sentiment",
    "labels": [{"id": "pos", "name": "Positive"}, {"id": "neg", "name": "Negative"}],
    "guidelines": "Label the feeling of the writer.",
}


@pytest.fixture
def site(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    board = boards.add(root)
    project = board.project
    project.write_document("tweets", DOC)
    folder = project.data_folder("tweets")
    folder.mkdir(parents=True)
    (folder / "tweets.jsonl").write_text("\n".join(json.dumps(i) for i in ITEMS) + "\n")
    (folder / "scheme.json").write_text(json.dumps(SCHEME))
    out = labels_folder(folder) / "out.jsonl"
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
        yield chromium.new_page(viewport={"width": 1200, "height": 700})
        chromium.close()


def test_number_keys_save_at_once_and_z_undoes(site: tuple[str, Path], tab: Any) -> None:
    url, out = site
    tab.goto(f"{url}#doc/tweets")
    frame = tab.frame_locator("iframe").first.frame_locator("iframe").first
    frame.locator(".dl-item").wait_for()
    assert "item number 1" in frame.locator(".dl-item").inner_text()
    assert "Label the feeling" in frame.locator(".dl-guide").inner_text()
    frame.locator(".dl-item").click()
    tab.keyboard.press("1")
    frame.get_by_text("item number 2").wait_for()
    tab.keyboard.press("2")
    frame.get_by_text("item number 3").wait_for()
    tab.wait_for_timeout(300)
    assert {k: v.label for k, v in current(out).items()} == {"t1": "pos", "t2": "neg"}
    assert "2 done, 0 skipped, 2 left" in frame.locator(".dl-head").inner_text()
    tab.keyboard.press("z")
    frame.get_by_text("item number 2").wait_for()
    tab.wait_for_timeout(300)
    assert list(current(out)) == ["t1"]
    tab.reload()  # resume at the first item with no answer
    tab.frame_locator("iframe").first.frame_locator("iframe").first.get_by_text(
        "item number 2"
    ).wait_for()


def test_a_key_with_the_focus_on_the_board_goes_to_the_block(
    site: tuple[str, Path], tab: Any
) -> None:
    url, out = site
    tab.goto(f"{url}#doc/tweets")
    frame = tab.frame_locator("iframe").first.frame_locator("iframe").first
    frame.locator(".dl-item").wait_for()
    tab.evaluate("document.activeElement?.blur(); document.body.focus()")
    tab.keyboard.press("2")
    frame.get_by_text("item number 2").wait_for()
    tab.wait_for_timeout(300)
    assert {k: v.label for k, v in current(out).items()} == {"t1": "neg"}


def test_s_skips_and_the_bar_and_the_stop_button_work(site: tuple[str, Path], tab: Any) -> None:
    url, out = site
    tab.goto(f"{url}#doc/tweets")
    frame = tab.frame_locator("iframe").first.frame_locator("iframe").first
    frame.locator(".dl-item").click()
    tab.keyboard.press("s")
    frame.get_by_text("item number 2").wait_for()
    tab.keyboard.press("1")
    frame.get_by_text("item number 3").wait_for()
    assert "1 done, 1 skipped, 2 left" in frame.locator(".dl-head").inner_text()
    assert frame.locator(".dl-bar").get_attribute("aria-valuenow") == "2"
    tab.keyboard.press("g")
    assert frame.locator(".dl-guide").get_attribute("open") is None
    frame.get_by_role("button", name="Done for now").click()
    frame.get_by_text("Saved.").wait_for()
    tab.wait_for_timeout(300)
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert [(x["id"], x["answer"], x["label"]) for x in lines] == [
        ("t1", "skip", None),
        ("t2", "accept", "pos"),
    ]


def test_ms_counts_from_when_the_item_was_shown(site: tuple[str, Path], tab: Any) -> None:
    url, out = site
    tab.goto(f"{url}#doc/tweets")
    frame = tab.frame_locator("iframe").first.frame_locator("iframe").first
    frame.locator(".dl-item").click()
    tab.keyboard.press("1")
    frame.get_by_text("item number 2").wait_for()
    tab.wait_for_timeout(600)
    tab.keyboard.press("g")  # a redraw of the same item must not restart the clock
    tab.wait_for_timeout(600)
    tab.keyboard.press("2")
    frame.get_by_text("item number 3").wait_for()
    tab.wait_for_timeout(300)
    assert 1100 <= current(out)["t2"].ms <= 3000


def test_a_hidden_tab_pauses_the_clock(site: tuple[str, Path], tab: Any) -> None:
    url, out = site
    tab.goto(f"{url}#doc/tweets")
    frame = tab.frame_locator("iframe").first.frame_locator("iframe").first
    frame.locator(".dl-item").click()
    tab.keyboard.press("1")
    frame.get_by_text("item number 2").wait_for()
    flip = (
        "state => { Object.defineProperty(document, 'visibilityState',"
        " {value: state, configurable: true}); document.dispatchEvent(new Event('visibilitychange')) }"
    )
    frame.locator("body").evaluate(f"(_, s) => ({flip})(s)", "hidden")
    tab.wait_for_timeout(1500)
    frame.locator("body").evaluate(f"(_, s) => ({flip})(s)", "visible")
    tab.keyboard.press("2")
    frame.get_by_text("item number 3").wait_for()
    tab.wait_for_timeout(300)
    assert current(out)["t2"].ms < 1000
