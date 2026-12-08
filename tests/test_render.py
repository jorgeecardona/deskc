"""Markdown becomes HTML, and mermaid diagrams are drawn."""

from pathlib import Path

import pytest

from deskc.render import MERMAID_FILE, has_mermaid, markdown_html
from deskc.server import with_page_bridge
from deskc.store import Project


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Items:\n- one\n- two", "<li>one</li>"),
        ("- a\n  - b", "<li>a\n<ul>"),
        ("|a|b|\n|-|-|\n|1|2|", "<td>1</td>"),
        ("- [x] done", 'type="checkbox"'),
        ("~~old~~", "<s>old</s>"),
        ("see https://example.com", '<a href="https://example.com">'),
        ("text[^1]\n\n[^1]: note", 'class="footnotes"'),
        ("> [!WARNING]\n> hot", "markdown-alert-warning"),
        ("`a < b`", "<code>a &lt; b</code>"),
    ],
)
def test_github_markdown(source: str, expected: str) -> None:
    assert expected in markdown_html(source)


def test_html_and_script_links_are_not_live() -> None:
    page = markdown_html("<div onclick='x()'>hi</div>\n\n[x](javascript:alert(1))")
    assert "<div" not in page
    assert 'href="javascript' not in page


def test_a_mermaid_block_is_drawn_from_its_source() -> None:
    page = markdown_html("```mermaid\ngraph TD; A-->B\n```")
    assert page == '<pre class="mermaid">graph TD; A--&gt;B\n</pre>\n'
    assert "language-py" in markdown_html("```py\nx = 1\n```")


def test_mermaid_is_added_only_to_a_page_with_a_diagram(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("flow", "# Flow\n\n```mermaid\ngraph TD; A-->B\n```")
    project.write_document("plain", '# Plain\n\n`class="mermaid"` in code')
    assert "mermaid.render" in with_page_bridge(project.render_document("flow"))
    assert "mermaid.render" not in with_page_bridge(project.render_document("plain"))
    assert has_mermaid("<div class='big mermaid'>")
    assert not has_mermaid('<code class="language-mermaid">')
    assert MERMAID_FILE.stat().st_size > 1_000_000


def test_each_slide_has_its_own_footnote_ids(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    body = "a[^1]\n\n[^1]: x\n\n---\n\nb[^1]\n\n[^1]: y"
    project.write_document("deck", body, slides=True)
    page = project.render_document("deck")
    assert 'id="fn-s1-1"' in page
    assert 'id="fn-s2-1"' in page
