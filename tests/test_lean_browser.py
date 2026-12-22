# pyright: basic
"""A ``lean`` block is coloured in a real browser (DK-27)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server

sync_api = pytest.importorskip("playwright.sync_api")

STATEMENT = """```lean
/-- A bound. -/
theorem Bessel.zf_sq {a : \u211d} (h : 0 < a) : ∀ x : \u211d, x ^ 2 ≥ 0 := by
  intro x -- the square
  exact sq_nonneg x
```

```lean4
def Real.set (n : \u2115) : \u2115 := 2 * n
```"""


@pytest.fixture
def board(tmp_path: Path) -> Iterator[tuple[int, str]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    docs = root / "product" / "docs"
    docs.mkdir(parents=True)
    (docs / "proof.md").write_text(f"# Proof\n\n{STATEMENT}\n")
    name = boards.add(root).project.name
    port = server.server_address[1]
    yield port, f"{name}.localhost:{port}"
    server.shutdown()
    server.server_close()


def test_a_lean_block_has_coloured_spans(board: tuple[int, str]) -> None:
    _port, host = board
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page()  # the resolver rule above: no DNS is needed for the project name
        tab.goto(f"http://{host}/docs/proof.html")
        page = tab.wait_for_selector("iframe").content_frame()  # the wrapper holds the page
        page.wait_for_selector("pre code.hljs")
        first, second = page.locator("pre code.hljs").all()
        classes = set(first.evaluate("e => [...e.querySelectorAll('span')].map(s => s.className)"))
        assert {
            "hljs-keyword",
            "hljs-title",
            "hljs-symbol",
            "hljs-number",
            "hljs-comment",
            "hljs-built_in",
        } <= classes
        assert second.locator("span.hljs-title").inner_text() == "Real.set"  # the alias works
        browser.close()
