# pyright: basic
"""In a real browser: a scheme with more than 9 labels opens a search box, fast with 10,000."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deskc.label_block import labels_folder
from deskc.labels import read_lines
from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")

DOC = "# Shop\n\n```label\ndata: items.jsonl\nscheme: scheme.json\nlabels: out.jsonl\n```\n"
ITEMS = [{"id": f"p{n}", "text": f"product number {n}"} for n in range(1, 6)]
REAL = [
    {"id": "kitchen", "name": "Kitchen"},
    {"id": "drinkware", "name": "Drinkware", "parent": "kitchen"},
    {
        "id": "water-bottles", "name": "Water bottles", "parent": "drinkware",
        "aliases": ["flask", "canteen", "hydration"],
    },
    {"id": "wine-glasses", "name": "Wine glasses", "parent": "drinkware", "aliases": ["stemware"]},
    {"id": "cables", "name": "Cables"},
    {"id": "usb-cables", "name": "USB cables", "parent": "cables", "aliases": ["usb-c lead"]},
    {"id": "old-bottles", "name": "Water bottles old", "parent": "drinkware", "deprecated": True},
]  # fmt: skip


def scheme(extra: int) -> dict[str, Any]:
    """The real labels plus ``extra`` generated ones: department, family, type."""
    labels = list(REAL)
    n = 0
    while n < extra:
        d, f, t = n // 400, (n // 20) % 20, n % 20
        labels.append({"id": f"dept-{d}", "name": f"Department {d}"}) if f == t == 0 else None
        if t == 0:
            labels.append({"id": f"fam-{d}-{f}", "name": f"Family {d} {f}", "parent": f"dept-{d}"})
        labels.append(
            {
                "id": f"type-{d}-{f}-{t}", "name": f"Gadget {d} {f} {t}",
                "parent": f"fam-{d}-{f}", "aliases": [f"widget {d} {f} {t}", f"thing {t}"],
            }
        )  # fmt: skip
        n += 1
    return {"version": 1, "task": "category", "labels": labels, "guidelines": "Pick one."}


@pytest.fixture(params=[10, 10_000], ids=["small", "10k"])
def site(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[tuple[str, Path]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    project = boards.add(root).project
    project.write_document("shop", DOC)
    folder = project.data_folder("shop")
    folder.mkdir(parents=True)
    (folder / "items.jsonl").write_text("\n".join(json.dumps(i) for i in ITEMS) + "\n")
    (folder / "scheme.json").write_text(json.dumps(scheme(request.param)))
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
        yield chromium.new_page(viewport={"width": 1200, "height": 800})
        chromium.close()


def first_result(frame: Any) -> str:
    return frame.locator(".dl-results li[role=option]").first.inner_text()


def test_search_ranks_and_keys_save_how_the_label_was_found(
    site: tuple[str, Path], tab: Any
) -> None:
    url, out = site
    tab.goto(f"{url}#doc/shop")
    frame = tab.frame_locator("iframe").first.frame_locator("iframe").first
    box = frame.locator(".dl-search")
    box.wait_for()
    assert frame.locator(".dl-buttons").count() == 0
    box.type("flask")  # an alias: the result shows the path and the alias
    assert "Water bottles" in first_result(frame)
    assert "Kitchen > Drinkware" in first_result(frame)
    assert "also called: flask" in first_result(frame)
    box.fill("water bottles")
    assert "Water bottles" in first_result(frame)
    assert "Water bottles old" not in frame.locator(".dl-results").inner_text()  # deprecated
    box.fill("watr botles")  # two small typos
    assert "Water bottles" in first_result(frame)
    box.fill("usb")
    tab.keyboard.press("Enter")  # the first result, a prefix of the name
    frame.get_by_text("product number 2").wait_for()
    box.type("3")  # a bare digit is part of the text
    assert box.input_value() == "3"
    box.fill("stemware")
    tab.keyboard.press("Escape")
    assert box.input_value() == ""
    box.type("canteen")
    tab.keyboard.press("Alt+1")
    frame.get_by_text("product number 3").wait_for()
    shown = frame.locator(".dl-results li[role=option]").all_inner_texts()
    assert "Water bottles" in shown[0] and "USB cables" in shown[1]  # recent, newest first
    tab.keyboard.press("ArrowDown")
    tab.keyboard.press("Enter")
    frame.get_by_text("product number 4").wait_for()
    tab.wait_for_timeout(300)
    lines = read_lines(out)
    assert [(x.id, x.label, x.source, x.query, x.rank) for x in lines] == [
        ("p1", "usb-cables", "search", "usb", 1),
        ("p2", "water-bottles", "search", "canteen", 1),
        ("p3", "usb-cables", "recent", None, None),
    ]


def test_search_is_fast_and_the_page_loads_fast(site: tuple[str, Path], tab: Any) -> None:
    url, _ = site
    start = time.perf_counter()
    tab.goto(f"{url}#doc/shop")
    frame = tab.frame_locator("iframe").first.frame_locator("iframe").first
    frame.locator(".dl-search").wait_for()
    load = time.perf_counter() - start
    slowest = frame.locator("body").evaluate(
        """() => {
          const box = document.querySelector('.dl-search');
          let worst = 0;
          for (const q of ['g', 'a', 'gadget 3', 'widget 12 7', 'thing 9', 'gadjet 4 5 6', 'zzzz']) {
            const t = performance.now();
            box.value = q;
            box.dispatchEvent(new Event('input'));
            worst = Math.max(worst, performance.now() - t);
          }
          return worst;
        }"""
    )
    print(f"load {load:.2f} s, slowest search {slowest:.1f} ms")  # noqa: T201
    assert slowest < 50
    assert load < 1.0
