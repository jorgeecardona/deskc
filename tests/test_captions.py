"""Captions for tables and figures, and the reader's style."""

from pathlib import Path

from deskc.fonts import FONTS_CSS
from deskc.render import captions, markdown_html
from deskc.store import PAGE_CSS, WIDTHS, Project

TABLE = "| a | b |\n|---|---|\n| 1 | 2 |\n"


def test_a_table_paragraph_above_a_table_is_its_caption() -> None:
    html = markdown_html(f"Table: Rates **by month**\n\n{TABLE}")
    assert '<caption class="numbered">Rates <strong>by month</strong></caption>' in html
    assert "Table:" not in html
    assert html.index("<caption") > html.index("<table>")


def test_a_table_paragraph_away_from_a_table_stays_text() -> None:
    html = markdown_html(f"Table: not a caption\n\nSome text.\n\n{TABLE}")
    assert "<caption" not in html
    assert "<p>Table: not a caption</p>" in html


def test_a_figure_paragraph_below_a_picture_or_a_diagram_is_its_caption() -> None:
    picture = markdown_html("![chart](assets/x/chart.png)\n\nFigure: Failures by month")
    assert picture.startswith("<figure><img ")
    assert '<figcaption class="numbered">Failures by month</figcaption></figure>' in picture
    diagram = markdown_html("```mermaid\nflowchart LR\n  a --> b\n```\n\nFigure: The flow")
    assert '<figure><pre class="mermaid">' in diagram
    assert '<figcaption class="numbered">The flow</figcaption>' in diagram


def test_captions_leave_other_pages_alone() -> None:
    page = "<p>Table: x</p><p>no table here</p>"
    assert captions(page) == page


def test_the_page_numbers_its_captions_and_loads_the_fonts() -> None:
    assert 'caption.numbered::before{counter-increment:table;content:"Table "' in PAGE_CSS
    assert "figcaption.numbered::before{counter-increment:figure" in PAGE_CSS


def test_a_page_links_the_fonts_and_has_three_styles(tmp_path: Path) -> None:
    page = Project("shop", tmp_path)
    page.write_document("plain", "# Plain\n\nwords")
    html = page.render_document("plain")
    assert f'href="{FONTS_CSS}"' in html
    assert "html[data-style=editorial]" in html
    assert "html[data-style=serif]" in html


def test_the_reading_widths_are_in_pixels() -> None:
    assert WIDTHS == {"narrow": "580px", "normal": "700px", "wide": "980px", "full": "none"}


def test_relation_lines_are_marked_and_the_empty_one_is_hidden() -> None:
    page = markdown_html(
        "Uses: [a](a.md), [b](b.md)\n\nUsed by: nothing in this project\n\n"
        "Used by: [c](c.md) and more\n\nUses: [d](d.md)\n"
    )
    assert '<p class="deskc-relation">Uses: <a href="a.md">a</a>, <a href="b.md">b</a></p>' in page
    assert '<p class="deskc-relation deskc-nothing">Used by: nothing in this project</p>' in page
    assert "<p>Used by: <a" in page  # other words after the links: left as it is
    assert '<p class="deskc-relation">Uses: <a href="d.md">d</a></p>' in page


def test_a_later_h2_has_a_thin_rule_above_it_and_more_room_above_than_below() -> None:
    assert ":is(h1,h2,h3,h4,h5,h6)~h2:not(.deskc-head){border-top:1px solid" in PAGE_CSS
    assert "h2{font-size:1.3em;margin-top:2.2em}" in PAGE_CSS
