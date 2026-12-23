# pyright: basic
"""The declaration cards in a real browser (DK-27)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc.projects import Registry
from deskc.server import Boards, make_server
from deskc.wrapper import hub_token

sync_api = pytest.importorskip("playwright.sync_api")

USES = ", ".join(f"[use_{n}](m-mod.md#modthe_theorem)" for n in range(12))
DOCUMENT = f"""# Pkg.Mod

## Mod.the\\_theorem

kind: theorem, Pkg/Mod.lean:9

Explanation (agent-written, not checked): {"Words that fill lines. " * 30}zanzibar

```lean
∀ n, n = n
```

```lean
by rfl
```

Uses: {USES}

## Mod.b $x^2$

kind: def, Pkg/Mod.lean:20

Explanation (agent-written, not checked): With $c=(1-\\alpha)^{{\\kappa}}$ and $N=n+1$, {"words fill lines. " * 12}

$$
{" + ".join(f"a_{{{{{n}}}}}" for n in range(60))}
$$

A caveat after the formula.

```lean
Nat
```

## Mod.c

kind: def, Pkg/Mod.lean:30
"""


@pytest.fixture
def address(tmp_path: Path) -> Iterator[str]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "lean").mkdir(parents=True)
    (root / "lean" / "mod.md").write_text(DOCUMENT)
    (root / "deskc.toml").write_text(
        '[[space]]\nname = "m"\npath = "lean"\nlook = "declarations"\n'
    )
    name = boards.add(root).project.name
    yield f"http://{name}.localhost:{server.server_address[1]}/docs/m-mod.html"
    server.shutdown()
    server.server_close()


def test_folds_open_on_click_search_and_print(address: str) -> None:
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=["--host-resolver-rules=MAP *.localhost 127.0.0.1"])
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page(viewport={"width": 1280, "height": 900})
        tab.goto(address)
        page = tab.wait_for_selector("iframe").content_frame()  # the wrapper holds the page
        explanation = page.locator("details.deskc-expl").first
        text = explanation.locator(".deskc-lead")
        clamped = text.bounding_box()["height"]
        explanation.locator("b").click()
        assert text.bounding_box()["height"] > clamped * 2
        explanation.locator("b").click()

        second = page.locator("details.deskc-expl").nth(1)
        formula = second.locator(".deskc-lead .katex-html").first
        wide = second.locator(".math.block")
        for state in ("closed", "open"):
            page.wait_for_function("document.querySelector('.math .katex')")
            # One line: every piece of the formula overlaps the middle of its box.
            assert formula.evaluate(
                """f => { const all = f.getBoundingClientRect(), y = all.y + all.height / 2;
                  return all.height < 40 && [...f.querySelectorAll('.mord,.mrel,.mbin')]
                    .every((s) => { const r = s.getBoundingClientRect(); return r.top < y + 8 && r.bottom > y - 8; }); }"""
            ), state
            if state == "closed":
                assert not wide.is_visible()
                second.locator(".deskc-label").click()
        card = second.locator("xpath=..").bounding_box()
        box = wide.bounding_box()
        assert box["x"] + box["width"] <= card["x"] + card["width"]
        assert wide.evaluate("e => e.scrollWidth > e.clientWidth")
        heading = page.locator("[data-deskc=contents] button").nth(1)
        assert heading.locator(".katex").count() == 1

        assert not page.locator("details.deskc-more a").first.is_visible()
        page.locator("details.deskc-more summary").click()
        assert page.locator("details.deskc-more a").first.is_visible()

        contents = page.locator("[data-deskc=contents] button").first
        assert contents.inner_text().replace("\u200b", "") == "the_theorem"

        tab.evaluate(  # from the wrapper, the parent of the page, as the board does
            "document.querySelector('iframe').contentWindow"
            ".postMessage({ deskc: 'find', words: ['zanzibar'] }, '*')"
        )
        page.wait_for_function("document.querySelector('details.deskc-expl').open")

        assert not page.locator("details.deskc-proof").evaluate("d => d.open")
        tab.goto(address + "?print=1&export=1&paper=A4&ht=" + hub_token("/docs/m-mod.html"))
        assert tab.locator("details.deskc-fold:not([open])").count() == 0
        browser.close()
