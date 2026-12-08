"""Read one part of a document."""

from pathlib import Path

import pytest

from deskc import mcp_server
from deskc.sections import part_of
from deskc.store import Project

PLAN = """# Plan

intro

## The **cost**

ten

```text
## not a heading
```

### Detail

more

## The cost

again

## Risks
none
"""


def test_a_heading_gives_its_text_and_its_subheadings() -> None:
    part = part_of(PLAN, "the cost", as_html=False, slides=False)
    assert part.startswith("## The **cost**")
    assert part.endswith("### Detail\n\nmore")


def test_a_second_heading_of_the_same_name_has_a_number() -> None:
    assert part_of(PLAN, "#the-cost-1", as_html=False, slides=False) == "## The cost\n\nagain"


def test_the_last_part_runs_to_the_end() -> None:
    assert part_of(PLAN, "Risks", as_html=False, slides=False) == "## Risks\nnone"


def test_a_wrong_name_lists_the_headings() -> None:
    with pytest.raises(ValueError, match="Plan; The cost; Detail; The cost; Risks"):
        part_of(PLAN, "nope", as_html=False, slides=False)


def test_html_headings() -> None:
    page = "<h1>A</h1><h2 id=x>B &amp; <em>C</em></h2><p>one</p><h2>D</h2>"
    assert part_of(page, "B & C", as_html=True, slides=False) == page[10 : page.index("<h2>D")]


@pytest.mark.parametrize(
    ("body", "as_html", "second"),
    [
        ("# A\n\n---\n\n## B\n", False, "## B"),
        ("<section>A</section><section>B</section>", True, "<section>B</section>"),
    ],
)
def test_one_slide(body: str, *, as_html: bool, second: str) -> None:
    assert part_of(body, "2", as_html=as_html, slides=True) == second
    with pytest.raises(ValueError, match="has 2"):
        part_of(body, "3", as_html=as_html, slides=True)


def test_a_slide_break_is_not_a_heading() -> None:
    deck = "# One\n## Sub\nx\nlast\n---\n# Two\n"
    assert part_of(deck, "Sub", as_html=False, slides=True) == "## Sub\nx\nlast"
    with pytest.raises(ValueError, match="One; Sub; Two"):
        part_of(deck, "last", as_html=False, slides=True)


def test_a_part_of_a_deck_stays_on_its_slide() -> None:
    deck = "## A\na\n\n---\n\nno heading\n\n---\n\n## 2024\nyear\n"
    assert part_of(deck, "A", as_html=False, slides=True) == "## A\na"
    assert part_of(deck, "2024", as_html=False, slides=True) == "## 2024\nyear"
    assert part_of(deck, "2", as_html=False, slides=True) == "no heading"
    page = "<section><h2>A</h2>a</section>\n<section>b</section>"
    assert part_of(page, "A", as_html=True, slides=True) == "<h2>A</h2>a"


def test_a_data_id_is_not_the_id() -> None:
    page = '<h2 data-id="x">One</h2><h2 id="x">Two</h2>'
    assert part_of(page, "x", as_html=True, slides=False) == '<h2 id="x">Two</h2>'


def test_the_exact_title_wins() -> None:
    body = "## C++\n\none\n\n## C\n\ntwo"
    assert part_of(body, "C", as_html=False, slides=False) == "## C\n\ntwo"


def test_a_line_separator_inside_a_line_moves_nothing() -> None:
    body = "# A\nfoo\u2028bar\n## B\ntext"
    assert part_of(body, "B", as_html=False, slides=False) == "## B\ntext"


def test_html_ids_and_comments() -> None:
    page = '<!-- <h2>Old</h2> --><h2 id="x">New</h2><p>a</p>'
    assert part_of(page, "x", as_html=True, slides=False) == page[page.index("<h2 id") :]
    with pytest.raises(ValueError, match=r"The headings: New$"):
        part_of(page, "Old", as_html=True, slides=False)


def test_the_tool_reads_one_part(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = Project("shop", tmp_path)
    project.write_document("plan", PLAN)
    monkeypatch.setattr(mcp_server.SESSION, "project", project)
    monkeypatch.setattr(mcp_server.SESSION, "registration", None)
    assert mcp_server.read_document("plan", "Risks") == "## Risks\nnone"
    assert mcp_server.read_document("plan") == PLAN
