# pyright: basic
"""What a person reads when a react block is broken. Runs a real browser; skipped without one."""

from __future__ import annotations

import pytest

from deskc.react import REACT_FILE, REACT_URL
from deskc.render import markdown_html
from deskc.server import with_page_bridge

sync_api = pytest.importorskip("playwright.sync_api")

SYNTAX = 'export default () => (\n  <svg>\n    <use xlink:href="#a" />\n  </svg>\n);\n'
SYNTAX_PLAIN = "export default function C() {\n  const a = ;\n  return <p>hi</p>;\n}\n"
RUNTIME = (
    "export default function Chart() {\n  const rows = [];\n  return <p>{rows[3].name}</p>;\n}\n"
)


def broken_text(source: str) -> str:
    """The ``data-deskc-broken`` text of the one block, as the browser draws it."""
    page = with_page_bridge(markdown_html(f"# T\n\n```react\n{source}```\n"))
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except sync_api.Error as error:  # no browser installed
            pytest.skip(str(error))
        tab = browser.new_page()
        tab.route("http://t/" + REACT_URL.lstrip("/"), lambda r: r.fulfill(path=str(REACT_FILE)))
        tab.route("http://t/", lambda r: r.fulfill(body=page, content_type="text/html"))
        tab.goto("http://t/")
        tab.wait_for_selector(".deskc-react[data-deskc-broken]")
        text = tab.get_attribute(".deskc-react", "data-deskc-broken") or ""
        browser.close()
    return text


def test_a_syntax_error_shows_the_line_and_a_caret() -> None:
    text = broken_text(SYNTAX_PLAIN)
    assert "line 2" in text
    assert "  const a = ;" in text
    assert "\n" + " " * 13 + "^" in text
    assert "export default function C() {" in text


def test_xlink_href_says_what_to_write() -> None:
    text = broken_text(SYNTAX)
    assert 'JSX has no "xlink:href". Write href (or xlinkHref).' in text
    assert 'line 3: <use xlink:href="#a" />' in text


def test_a_runtime_error_shows_the_line() -> None:
    text = broken_text(RUNTIME)
    assert "line 3: return <p>{rows[3].name}</p>;" in text
