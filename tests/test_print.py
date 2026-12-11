"""How a document prints: breaks, page numbers and a title in place of the address."""

import pytest

from deskc.server import with_title
from deskc.store import PAGE_CSS


def print_css() -> str:
    return PAGE_CSS[PAGE_CSS.index("@page") :]


def test_a_long_table_may_split_and_repeats_its_header() -> None:
    css = print_css()
    assert "table-header-group" in css
    assert "break-inside:auto" in css.split("table{", 1)[1].split("}", 1)[0]
    assert "tr,li,blockquote{break-inside:avoid}" in css


def test_a_figure_stays_whole_and_a_heading_stays_with_its_text() -> None:
    css = print_css()
    assert "figure{break-inside:avoid}" in css
    assert "h1,h2,h3,h4{break-after:avoid}" in css


def test_the_pages_are_numbered() -> None:
    assert 'content:counter(page) " / " counter(pages)' in print_css()


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        (
            '<!doctype html><meta charset="utf-8"><h1>A</h1>',
            '<meta charset="utf-8"><title>A &amp; B</title>',
        ),
        ("<html><head><style></style></head>", "<head><title>A &amp; B</title><style>"),
        ("<title>Mine</title><h1>A</h1>", "<title>Mine</title>"),
        ("<h1>A</h1>", "<h1>A</h1>"),
    ],
)
def test_the_print_page_gets_the_title_where_there_is_room(page: str, expected: str) -> None:
    assert expected in with_title(page, "A & B")
    assert with_title(page, "A & B").count("<title") <= 1


def test_the_doctype_stays_first() -> None:
    page = with_title('<!doctype html><meta charset="utf-8"><h1>A</h1>', "A")
    assert page.startswith("<!doctype html>")


def test_the_paper_is_white_and_the_lines_keep_a_reading_width() -> None:
    css = print_css()
    assert "html,body{background:#fff}" in css
    # Margins of 27 mm leave about 85 characters a line at 11 pt.
    assert "@page{margin:20mm 27mm 22mm" in css
