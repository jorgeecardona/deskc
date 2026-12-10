"""Math: the markdown that makes a formula, what stays text, and the files that draw it."""

from pathlib import Path

import pytest

from deskc import mcp_server
from deskc.formulas import KATEX_FILES, KATEX_URL, has_math
from deskc.render import markdown_html
from deskc.reports import can_break
from deskc.server import with_page_bridge
from deskc.store import Project


def test_a_formula_in_a_line_and_a_block() -> None:
    assert '<span class="math inline">x^2</span>' in markdown_html("Area $x^2$ here")
    block = markdown_html("$$\n\\int_0^1 x\\,dx\n$$")
    assert block.startswith('<div class="math block">')
    assert "\\int_0^1 x\\,dx" in block


@pytest.mark.parametrize("text", ["Cost $5 and $10 total", "US$5 to US$10", "A $ b and c $ d"])
def test_money_stays_text(text: str) -> None:
    assert "math" not in markdown_html(text)


def test_a_dollar_can_be_escaped_next_to_a_formula() -> None:
    page = markdown_html("pay \\$5 for $x$")
    assert "pay $5 for" in page
    assert page.count('class="math inline"') == 1


def test_a_formula_in_a_table_cell_and_a_heading() -> None:
    assert 'class="math inline">x^2<' in markdown_html("| a |\n|---|\n| $x^2$ |")
    assert "<h2>Energy <span" in markdown_html("## Energy $E=mc^2$")


def test_the_runner_is_added_only_to_a_page_with_a_formula(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("m", "# M\n\n$a+b$")
    project.write_document("plain", "# Plain\n\nNothing, $5 and $10")
    assert "katex.render" in with_page_bridge(project.render_document("m"))
    assert "katex.render" not in with_page_bridge(project.render_document("plain"))
    assert has_math('<div class="math block">x</div>')
    assert not has_math('<code class="language-math">')


def test_a_page_with_a_formula_is_checked_for_errors() -> None:
    assert can_break('<span class="math inline">x</span>')


def test_katex_ships_with_its_fonts() -> None:
    assert f"{KATEX_URL}/katex.min.js" in KATEX_FILES
    assert f"{KATEX_URL}/katex.min.css" in KATEX_FILES
    assert sum(url.endswith(".woff2") for url in KATEX_FILES) == 20


def test_the_agent_is_told_how_to_write_math() -> None:
    assert "$x^2$" in mcp_server.INSTRUCTIONS
