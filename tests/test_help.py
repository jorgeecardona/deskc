"""The ``help`` tool answers from the sections of README.md, through the MCP ``tools/call`` path."""

import re
import sys
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent

from deskc.help import TOPICS, readme_text, sections, summary, topic_text

NO_ARGS: dict[str, str] = {}


async def _call(root: Path, calls: list[dict[str, str]]) -> list[tuple[bool, str]]:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-c", "from deskc.cli import main; main()", "--root", str(root), "mcp", "--no-board"],
    )
    answers: list[tuple[bool, str]] = []
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        for arguments in calls:
            result = await session.call_tool("help", arguments)
            text = result.content[0]
            assert isinstance(text, TextContent)
            answers.append((bool(result.is_error), text.text))
    return answers


def test_help_lists_topics_and_gives_the_text_of_each(tmp_path: Path) -> None:
    [(error, listing)] = anyio.run(_call, tmp_path, [NO_ARGS])
    names = [line.split(":", 1)[0] for line in listing.splitlines()[1:]]
    assert not error
    assert names == list(TOPICS)  # every topic is listed, with a summary after the colon
    assert all(line.split(":", 1)[1].strip() for line in listing.splitlines()[1:])
    answers = anyio.run(_call, tmp_path, [{"topic": name} for name in names])
    assert all(not error and len(text) > 40 for error, text in answers)


def test_the_spaces_topic_says_how_notebooks_show(tmp_path: Path) -> None:
    [(error, text)] = anyio.run(_call, tmp_path, [{"topic": "spaces"}])
    assert not error
    assert "*.ipynb" in text
    assert "deskc.toml" in text


def test_an_unknown_topic_is_an_error_that_lists_the_topics(tmp_path: Path) -> None:
    [(error, text)] = anyio.run(_call, tmp_path, [{"topic": "nothing"}])
    assert error
    assert "unknown topic 'nothing'" in text
    assert all(name in text for name in TOPICS)


def test_every_topic_is_a_heading_of_the_readme() -> None:
    titles = {s.title for s in sections(readme_text())}
    assert [h for h in TOPICS.values() if h not in titles] == []


def test_a_line_that_starts_with_a_hash_in_a_code_block_is_not_a_heading() -> None:
    readme = "## One\n\ntext\n\n````md\n```py\n## not a heading\n```\n## nor this\n````\n\n## Two\n"
    assert [s.title for s in sections(readme)] == ["One", "Two"]


def test_a_section_holds_the_sections_below_it() -> None:
    readme = "## A\n\nfirst\n\n### B\n\nsecond\n\n## C\n\nthird\n"
    by = {s.title: s.text for s in sections(readme)}
    assert "second" in by["A"]
    assert by["B"] == "second"
    assert "third" not in by["A"]


def test_the_topic_text_is_the_readme_section() -> None:
    assert "A `table` block draws a data file" in topic_text("Tables")
    assert topic_text("tables", "## Tables\n\nbody\n") == "# Tables\n\nbody"


def test_a_summary_is_the_first_sentence_as_plain_text() -> None:
    assert summary("A `react` block shows a **live** component. More text.") == (
        "A react block shows a live component."
    )
    assert len(summary("word " * 80)) <= 110


def test_the_block_names_of_help_are_those_the_renderer_draws() -> None:
    """``help("documents")`` and the renderer read ``BLOCK_NAMES``: one list (DK-21)."""
    from deskc.render import BLOCK_NAMES, markdown_html

    line = next(
        row for row in topic_text("documents").splitlines() if row.startswith("Blocks that deskc")
    )
    listed = tuple(re.findall(r"`(\w+)`", line))
    assert listed == BLOCK_NAMES
    for name in ("mermaid", "react", "table", "chart", "ask", "text", "python", "toml", "mermaidd"):
        drawn = f'<pre class="{name}">' in markdown_html(f"```{name}\nx\n```\n")
        assert drawn == (name in listed), name
