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


def test_a_formula_written_with_backslash_brackets_is_drawn_like_one_with_dollars() -> None:
    page = markdown_html("Inline \\(x_i^2\\) and \\(\\alpha\\).\n\n\\[\n\\sum_i i\n\\]\n")
    assert page.count('<span class="math inline">') == 2
    assert 'class="math inline">x_i^2<' in page
    assert '<div class="math block">\n\\sum_i i\n</div>' in page


def test_a_formula_with_brackets_on_one_line_is_a_block_and_inside_a_line_stays_in_it() -> None:
    assert '<div class="math block">' in markdown_html("\\[ a = b \\]\n")
    inside = markdown_html("See \\[ a = b \\] here.\n")
    assert '<span class="math inline display">a = b</span>' in inside


def test_dollars_twice_inside_a_line_is_a_formula_in_the_line_with_the_big_forms() -> None:
    page = markdown_html("Here $$\\sum_{i} i$$ is the sum.\n")
    assert '<span class="math inline display">\\sum_{i} i</span>' in page
    assert "<div" not in page  # a block inside a paragraph would split it


def test_an_environment_of_amsmath_is_a_block_with_no_dollars() -> None:
    page = markdown_html("Before.\n\n\\begin{align}\na &= b \\\\\nc &= d\n\\end{align}\n\nAfter.\n")
    assert '<div class="math amsmath">' in page
    assert "a &amp;= b" in page
    assert has_math(page)


def test_code_keeps_its_backslash_brackets() -> None:
    page = markdown_html("Use `\\(x\\)` in text.\n\n```latex\n\\[ y \\]\n\\(z\\)\n```\n")
    assert "<code>\\(x\\)</code>" in page
    assert "\\[ y \\]" in page
    assert 'class="math' not in page


def test_money_and_escaped_brackets_stay_text() -> None:
    page = markdown_html("It costs $5 and $10, and \\\\(text\\\\).\n")
    assert 'class="math' not in page


def test_no_line_is_added_or_lost_by_the_brackets() -> None:
    from deskc.render import markdown_headings

    text = "# One\n\n\\[\nx\n\\]\n\n## Two\n"
    assert [(level, words, line) for level, words, line in markdown_headings(text)] == [
        (1, "One", 0),
        (2, "Two", 6),
    ]
    assert markdown_html(text).count("<h") == 2


def test_the_script_draws_a_formula_in_a_line_with_the_big_forms() -> None:
    from deskc.formulas import MATH_RUNNER

    assert '"\\\\displaystyle "' in MATH_RUNNER  # one backslash in the script's text
