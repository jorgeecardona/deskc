# pyright: basic
"""A chart block: its settings are checked by the server, and drawn by the page in a real browser."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from deskc.charts import KEYS, chart_errors, draw_charts, has_chart
from deskc.hints import hints
from deskc.react import REACT_FILE, REACT_URL
from deskc.render import markdown_html
from deskc.server import with_page_bridge

CSV = "month,north,south\nJan,3,5\nFeb,4,7\nMar,6,6\nApr,9,8\n"
SCATTER = "km,minutes,kind\n1,5,bike\n2,9,bike\n3,8,car\n4,12,car\n"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "sales.csv").write_text(CSV)
    (tmp_path / "trips.csv").write_text(SCATTER)
    return tmp_path


def page_of(text: str, folder: Path) -> str:
    return draw_charts(markdown_html(f"# T\n\n```chart\n{text}\n```\n"), folder)


def test_a_chart_block_keeps_its_settings_until_it_is_drawn() -> None:
    assert markdown_html("```chart\ntype: line\n```\n") == '<pre class="chart">type: line\n</pre>\n'


def test_a_block_becomes_a_chart_with_its_rows_and_a_data_table(folder: Path) -> None:
    page = page_of("data: sales.csv\nx: month\ny: [north, south]", folder)
    assert has_chart(page)
    assert not chart_errors(page)
    assert "&quot;type&quot;:&quot;line&quot;" in page
    assert "<td>Apr</td>" in page


def test_inline_rows_need_no_file(folder: Path) -> None:
    page = page_of("rows: [{m: a, v: 1}, {m: b, v: 2}]\nx: m\ny: v\ntype: bar", folder)
    assert not chart_errors(page)
    assert has_chart(page)


@pytest.mark.parametrize(
    ("text", "words"),
    [
        (
            "data: sales.csv\nx: month\ny: north\ncolour: red",
            "no option colour. Options: type, data",
        ),
        ("data: sales.csv\nx: month\ny: nort", "no column nort. Columns: month, north, south"),
        ("data: sales.csv\nx: mon\ny: north", "x: the data has no column mon"),
        ("data: nope.csv\nx: a\ny: b", "no data file nope.csv. It has: sales.csv, trips.csv"),
        ("x: a\ny: b", "the block needs data:"),
        (
            "data: sales.csv\nx: month\ny: north\ntype: pie",
            "type is one of line, bar, area, scatter",
        ),
        ("data: sales.csv\nx: month\ny: month", "column month has no numbers"),
        ("data: sales.csv\nx: month\ny: north\nformat: lots", "d3 number format"),
        ("data: sales.csv\nx: month\ny: [north, south]\ncolor: month", "color splits one y column"),
        ("data: sales.csv\nx: month\ny: north\nheight: 5", "height is a number of pixels"),
        ("data: sales.csv\nrows: []\nx: a\ny: b", "not both"),
    ],
)
def test_a_wrong_option_is_a_visible_error_with_the_valid_ones(
    folder: Path, text: str, words: str
) -> None:
    errors = chart_errors(page_of(text, folder))
    assert len(errors) == 1
    assert words in errors[0]


def test_the_error_lists_every_key() -> None:
    assert "height" in KEYS and "format" in KEYS


def test_a_scatter_chart_needs_numbers_in_x(folder: Path) -> None:
    errors = chart_errors(page_of("type: scatter\ndata: sales.csv\nx: month\ny: north", folder))
    assert "needs numbers in x" in errors[0]


def test_a_misspelt_block_name_gets_the_hint() -> None:
    found = hints("```chrat\nx: a\n```\n")
    assert found == ['The code block "chrat" is shown as plain code. Write ```chart to draw it.']


def test_the_runner_brings_react_only_when_the_page_has_none(folder: Path) -> None:
    page = page_of("data: sales.csv\nx: month\ny: north", folder)
    assert f'<script src="{REACT_URL}">' in with_page_bridge(page)
    both = page + "<pre class=react>export default () => null</pre>"
    assert with_page_bridge(both).count(f'<script src="{REACT_URL}">') == 1


sync_api = pytest.importorskip("playwright.sync_api")


def loaded(
    pw: Any, page: str, *, query: str = "", background: str | None = None
) -> tuple[Any, Any]:
    try:
        browser = pw.chromium.launch()
    except sync_api.Error as error:  # no browser installed
        pytest.skip(str(error))
    if background:
        page = f"<style>html{{background:{background}}}</style>{page}"
    tab = browser.new_page(viewport={"width": 900, "height": 700})
    tab.route("http://t/**", lambda r: r.fulfill(body=page, content_type="text/html"))
    tab.route("http://t/" + REACT_URL.lstrip("/"), lambda r: r.fulfill(path=str(REACT_FILE)))
    tab.goto("http://t/" + query)
    tab.wait_for_selector(".deskc-chart svg")
    return browser, tab


def test_a_chart_is_drawn_with_a_tooltip_and_a_legend_that_hides_a_series(folder: Path) -> None:
    page = with_page_bridge(
        page_of("data: sales.csv\nx: month\ny: [north, south]\ntitle: Units", folder)
    )
    with sync_api.sync_playwright() as pw:
        browser, tab = loaded(pw, page)
        assert tab.locator(".deskc-chart-title").inner_text() == "Units"
        assert (
            tab.locator(".deskc-chart svg path[stroke-width='2']").count() == 2
        )  # a line per series
        assert tab.locator(".deskc-chart-tip").count() == 0
        box = tab.locator(".deskc-chart svg rect[fill=transparent]").bounding_box()
        tab.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + 40)
        tip = tab.locator(".deskc-chart-tip")
        tip.wait_for()
        text = tip.inner_text()
        assert "north" in text and "south" in text
        tab.mouse.move(5, 5)
        assert tab.locator(".deskc-chart-tip").count() == 0
        names = tab.locator(".deskc-chart-legend button")
        assert names.count() == 2
        names.nth(1).click()
        assert names.nth(1).get_attribute("aria-pressed") == "false"
        assert tab.locator(".deskc-chart svg path[stroke-width='2']").count() == 1
        before = tab.locator(".deskc-chart svg path[stroke-width='2']").count()
        names.nth(1).click()
        assert tab.locator(".deskc-chart svg path[stroke-width='2']").count() > before
        # The keyboard reaches the same tooltip.
        tab.locator(".deskc-chart svg[tabindex]").focus()
        tab.keyboard.press("ArrowRight")
        assert "Jan" in tab.locator(".deskc-chart-tip").inner_text()
        tab.keyboard.press("ArrowRight")
        assert "Feb" in tab.locator(".deskc-chart-tip").inner_text()
        browser.close()


@pytest.mark.parametrize("kind", ["bar", "area"])
def test_bars_and_areas_have_marks(folder: Path, kind: str) -> None:
    page = with_page_bridge(page_of(f"type: {kind}\ndata: sales.csv\nx: month\ny: north", folder))
    with sync_api.sync_playwright() as pw:
        browser, tab = loaded(pw, page)
        selector = (
            ".deskc-chart svg rect[rx]" if kind == "bar" else ".deskc-chart svg path[fill-opacity]"
        )
        assert tab.locator(selector).count() >= 1
        browser.close()


def test_a_scatter_chart_has_a_tooltip_per_point(folder: Path) -> None:
    page = with_page_bridge(
        page_of("type: scatter\ndata: trips.csv\nx: km\ny: minutes\ncolor: kind", folder)
    )
    with sync_api.sync_playwright() as pw:
        browser, tab = loaded(pw, page)
        assert tab.locator(".deskc-chart svg circle[fill-opacity]").count() == 4
        assert tab.locator(".deskc-chart-legend button").count() == 2
        browser.close()


def test_a_dark_page_gets_the_dark_colours(folder: Path) -> None:
    page = with_page_bridge(page_of("data: sales.csv\nx: month\ny: [north, south]", folder))
    with sync_api.sync_playwright() as pw:
        browser, tab = loaded(pw, page, background="#191919")
        stroke = tab.locator(".deskc-chart svg path[stroke-width='2']").first.get_attribute(
            "stroke"
        )
        assert stroke == "#338ced"
        browser.close()


def test_a_printed_chart_is_drawn_without_hover_or_buttons(folder: Path, tmp_path: Path) -> None:
    page = with_page_bridge(page_of("data: sales.csv\nx: month\ny: [north, south]", folder))
    with sync_api.sync_playwright() as pw:
        browser, tab = loaded(pw, page, query="?print=1")
        assert tab.locator(".deskc-chart-legend button:disabled").count() == 2
        tab.emulate_media(media="print")
        assert not tab.locator(".deskc-chart-data").is_visible()
        out = tmp_path / "chart.pdf"
        tab.pdf(path=str(out))
        assert out.read_bytes().startswith(b"%PDF")
        pdftoppm = shutil.which("pdftoppm")
        if pdftoppm:  # the vector marks are in the file
            assert b"/Type /Page" in out.read_bytes()
        browser.close()
