"""Links that go nowhere."""

from pathlib import Path

import pytest

from deskc import mcp_server
from deskc.links import broken_links
from deskc.render import markdown_html
from deskc.store import Project

GUIDE = markdown_html("# Guide\n\n## Set up: step 1\n\n## Set up: step 1\n")


def other(name: str) -> str | None:
    return GUIDE if name == "guide" else None


@pytest.mark.parametrize(
    "link",
    [
        "guide.md",
        "./guide.html",
        "#doc/guide",
        "#doc/guide/set-up-step-1-1",
        "guide.md#set-up-step-1",
        "guide.md#set-up-step-1-1",
        "#here",
        "#",
        "https://example.com/missing.md",
        "mailto:a@example.com",
    ],
)
def test_a_good_link_is_not_reported(link: str) -> None:
    assert broken_links(f'<h2>Here</h2><a href="{link}">x</a>', other) == []


@pytest.mark.parametrize(
    "link",
    ["nope.md", "#doc/nope", "#doc/guide/set-up-step-2", "guide.md#set-up-step-2", "#elsewhere"],
)
def test_a_link_to_nothing_is_reported_once(link: str) -> None:
    page = f'<h2>Here</h2><a href="{link}">x</a><a href="{link}">y</a>'
    assert broken_links(page, other) == [link]


def test_a_named_anchor_is_good() -> None:
    assert broken_links('<a name="old"></a><a href="#old">x</a>', other) == []


def test_a_script_may_add_the_part() -> None:
    assert broken_links('<a href="#later">x</a><script></script>', other) == []


def test_footnotes_are_good() -> None:
    assert broken_links(markdown_html("a[^1]\n\n[^1]: b\n"), other) == []


def test_the_write_tool_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = Project("shop", tmp_path)
    monkeypatch.setattr(mcp_server.SESSION, "project", project)
    monkeypatch.setattr(mcp_server.SESSION, "registration", None)
    out = mcp_server.write_document("plan", "# Plan\n\n[costs](costs.md)\n")
    assert "go nowhere: costs.md." in out
    mcp_server.write_document("costs", "# Costs\n")
    assert "nowhere" not in mcp_server.patch_document("plan", "[costs]", "[the costs]")
