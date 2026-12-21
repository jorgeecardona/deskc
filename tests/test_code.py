"""Code blocks: when the colours and the Copy button are added, and that the colours can be read."""

from pathlib import Path

from deskc import mcp_server
from deskc.code import CODE_COLOURS, HIGHLIGHT_FILE, HIGHLIGHT_URL, has_code
from deskc.render import markdown_html
from deskc.server import VENDORED, with_page_bridge
from deskc.store import Project

PAGE_GREY = "#f4f6fa"
SLIDE_GREY = "#f0f2f6"
READABLE = 4.5


def luminance(colour: str) -> float:
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_a_fenced_block_with_a_language_is_found() -> None:
    page = markdown_html("```python\nx = 1\n```")
    assert 'class="language-python"' in page
    assert has_code(page)
    assert not has_code("<p>`x = 1` in a line</p>")
    assert not has_code(markdown_html("```mermaid\ngraph TD; A-->B\n```"))


def test_the_runner_is_added_only_to_a_page_with_code(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("c", "# C\n\n```python\nx = 1\n```")
    project.write_document("plain", "# Plain\n\nNo code here.")
    assert "hljs.highlightElement" in with_page_bridge(project.render_document("c"))
    assert "hljs.highlightElement" not in with_page_bridge(project.render_document("plain"))


def test_highlight_js_ships_and_is_served() -> None:
    assert HIGHLIGHT_URL in VENDORED
    assert HIGHLIGHT_FILE.stat().st_size > 100_000


def test_each_colour_is_readable_on_the_grey_of_a_code_block() -> None:
    for name, colour in CODE_COLOURS.items():
        assert contrast(colour, PAGE_GREY) >= READABLE, name
        assert contrast(colour, SLIDE_GREY) >= READABLE - 0.1, name


def test_the_agent_is_told_to_name_the_language() -> None:
    assert "language" in mcp_server.INSTRUCTIONS
    assert "```python" in mcp_server.INSTRUCTIONS


def test_a_lean_block_gets_the_lean_grammar_once() -> None:
    from deskc.code import CODE_RUNNER

    assert CODE_RUNNER.count('registerLanguage("lean"') == 1
    assert '"lean4"' in CODE_RUNNER  # the alias
    page = markdown_html(
        "```lean4\ntheorem t : 1 ≤ 2 := by norm_num\n```\n\n```lean\ndef x := 1\n```"
    )
    assert 'class="language-lean4"' in page
    assert 'class="language-lean"' in page


def test_the_lean_grammar_is_registered_before_the_blocks_are_coloured(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("l", "# L\n\n```lean\ntheorem t : 1 ≤ 2 := by norm_num\n```")
    page = with_page_bridge(project.render_document("l"))
    assert page.count('registerLanguage("lean"') == 1
    assert page.index('registerLanguage("lean"') < page.index("hljs.highlightElement")
