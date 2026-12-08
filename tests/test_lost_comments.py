"""A comment on words that a rewrite took away."""

from pathlib import Path

import pytest

from deskc import mcp_server
from deskc.store import Pin, Project


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project("shop", tmp_path)


def comment(project: Project, target: str, quote: str) -> None:
    pin = Pin(space="page", x=0, y=0, width=800, height=600, quote=quote)
    project.add_note(target, "person", "note", "why?", pin=pin)


def test_words_that_stay_are_not_reported(project: Project) -> None:
    project.write_document("plan", "# Plan\n\nThe **cost** is\n10 & rising\n")
    comment(project, "doc/plan", "cost is 10 & rising")
    (note,) = project.unhandled()
    assert "quote_found" not in project.event(note)


def test_words_that_go_are_reported(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    project.write_document("plan", "# Plan\n\nCost is 10\n")
    comment(project, "doc/plan", "Cost is 10")
    monkeypatch.setattr(mcp_server.SESSION, "project", project)
    monkeypatch.setattr(mcp_server.SESSION, "registration", None)
    out = mcp_server.write_document("plan", "# Plan\n\nCost is 12\n")
    (note,) = project.unhandled()
    assert note.id in out
    assert project.event(note)["quote_found"] is False
    assert note.id not in mcp_server.patch_document("plan", "Cost is 12", "Cost is 10")


def test_a_page_that_writes_with_a_script_is_not_judged(project: Project) -> None:
    project.write_document("live", "<h1>Live</h1><script>1</script>", as_html=True)
    comment(project, "doc/live", "drawn later")
    (note,) = project.unhandled()
    assert not project.quote_lost(note)


def test_words_the_source_never_had_are_not_judged(project: Project) -> None:
    project.write_document(
        "flow", "# Flow\n\n```mermaid\nflowchart TD\n A[Hi<br/>all] --> B\n```\n"
    )
    comment(project, "doc/flow", "Hiall")
    (note,) = project.unhandled()
    assert not project.quote_lost(note)
    assert "unfindable" not in project.event(note)


def test_slides_are_searched(project: Project) -> None:
    project.write_document("deck", "# One\n\n---\n\nSecond slide\n", slides=True)
    comment(project, "doc/deck", "Second slide")
    (note,) = project.unhandled()
    assert not project.quote_lost(note)
