# pyright: basic
"""The Designs list: designs with no choice first with a mark, then the rest, with ages (DK-25)."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server
from deskc.store import Project

sync_api = pytest.importorskip("playwright.sync_api")

HOUR = 3600
DAY = 24 * HOUR
# slug, chosen option or None, age of the last change in seconds
DESIGNS = [
    ("alpha", "a", 30 * DAY),
    ("bravo", None, 6 * DAY),
    ("charlie", "b", 2 * DAY),
    ("delta", None, 2 * HOUR),
    ("echo", "a", 5 * HOUR),
]
FORBIDDEN = ("decided", "chosen", "waiting for a choice")


def write_designs(root: Path) -> None:
    """Write ``DESIGNS`` with their YAML and option files aged as listed."""
    folder = root / "product" / "designs"
    (folder / "x").mkdir(parents=True)
    now = time.time()
    for slug, chosen, age in DESIGNS:
        page = folder / "x" / f"{slug}.html"
        page.write_text("<h1>x</h1>")
        yaml_file = folder / f"{slug}.yaml"
        yaml_file.write_text(
            f"view: board:/side/{slug}\ntitle: {slug.title()}\nchosen: {chosen or 'null'}\n"
            f"options:\n- id: a\n  file: x/{slug}.html\n  note: n\n- id: b\n  file: x/{slug}.html\n"
            "  note: n\n"
        )
        for f in (page, yaml_file):
            os.utime(f, (now - age, now - age))


def test_updated_is_the_newest_change_of_the_yaml_or_an_option_file(tmp_path: Path) -> None:
    write_designs(tmp_path)
    now = time.time()
    page = tmp_path / "product" / "designs" / "x" / "bravo.html"
    os.utime(page, (now - 60, now - 60))  # the option file is newer than the YAML file
    found = {d.slug: d.updated for d in Project("p", tmp_path).load_designs()}
    assert found["bravo"] == pytest.approx(now - 60, abs=2)
    assert found["delta"] == pytest.approx(now - 2 * HOUR, abs=2)
    assert found["alpha"] == pytest.approx(now - 30 * DAY, abs=2)


@pytest.fixture
def board(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    write_designs(root)
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def test_untouched_designs_come_first_with_a_mark_and_every_design_has_an_age(board: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 900})
        tab.goto(board)
        tab.wait_for_selector("#side button.design")
        rows = tab.eval_on_selector_all(
            "#side button.design",
            "els => els.map(e => [e.querySelector('.t').textContent,"
            " e.querySelector('time').textContent, e.classList.contains('fresh'),"
            " getComputedStyle(e.querySelector('.t'), '::before').content])",
        )
        assert [r[0] for r in rows] == ["Delta", "Bravo", "Echo", "Charlie", "Alpha"]
        assert [r[1] for r in rows[:4]] == ["2 h ago", "6 d ago", "5 h ago", "2 d ago"]
        assert not rows[4][1].endswith("ago")  # older than a week: the day, as in the document list
        assert [r[2] for r in rows] == [True, True, False, False, False]
        assert all(r[3] == '""' for r in rows[:2])
        assert all(r[3] != '""' for r in rows[2:])
        headings = tab.eval_on_selector_all(
            "#side h3.new-heading", "els => els.map(e => e.innerText)"
        )
        assert [h.split()[0] for h in headings] == ["New", "Earlier"]
        text = tab.inner_text("#side").lower()
        for word in FORBIDDEN:
            assert word not in text
        browser.close()
