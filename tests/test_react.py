"""React blocks: what runs, and what the agent is told."""

from pathlib import Path

import pytest

from deskc.links import broken_links
from deskc.react import REACT_FILE, REACT_URL, has_react
from deskc.render import markdown_html
from deskc.reports import can_break, parse_report
from deskc.server import VENDORED, with_page_bridge
from deskc.store import Project

BLOCK = "```react\nexport default () => <p>hi</p>;\n```\n"


def test_a_react_block_keeps_its_source() -> None:
    assert markdown_html(BLOCK) == (
        '<pre class="react">export default () =&gt; &lt;p&gt;hi&lt;/p&gt;;\n</pre>\n'
    )


@pytest.mark.parametrize(
    "page",
    [
        markdown_html(BLOCK),
        '<script type="text/react">export default null</script>',
        "<script data-x type=text/react></script>",
        "<pre class='wide react'>x</pre>",
    ],
)
def test_react_is_added_to_a_page_that_has_a_block(page: str) -> None:
    assert has_react(page)
    assert can_break(page)
    assert REACT_URL in with_page_bridge(page)


@pytest.mark.parametrize(
    "page",
    [
        markdown_html('```jsx\nexport default () => <script type="text/react" />;\n```\n'),
        markdown_html("react `<pre class=react>`"),
        '<pre class="reaction">x</pre>',
        "<script>const type = 'text/react'</script>",
    ],
)
def test_a_page_without_a_block_gets_no_react(page: str) -> None:
    assert not has_react(page)
    assert REACT_URL not in with_page_bridge(page)


def test_the_slides_of_a_deck_can_have_a_block(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("deck", f"# One\n\n---\n\n{BLOCK}", slides=True)
    assert has_react(project.render_document("deck"))


def test_the_report_keeps_a_react_error() -> None:
    raw = {"version": "v", "problems": [{"kind": "react", "number": 2, "message": "boom"}]}
    assert [(p.kind, p.number, p.message) for p in parse_report(raw).problems] == [
        ("react", 2, "boom")
    ]


def test_a_link_to_what_a_component_draws_is_not_judged() -> None:
    page = markdown_html(f"[x](#later)\n\n{BLOCK}")
    assert broken_links(page, lambda _: None) == []


def test_the_built_file_ships_with_its_licences() -> None:
    assert VENDORED[REACT_URL] == REACT_FILE
    assert "window.deskcReact" in REACT_FILE.read_text()
    licences = (REACT_FILE.parent / "react-LICENSE.txt").read_text()
    for name in ("react ", "react-dom ", "@visx/shape ", "sucrase ", "d3-array "):
        assert f"\n{name}" in f"\n{licences}"
