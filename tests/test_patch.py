"""Change part of a document, and survive odd input."""

from pathlib import Path
from typing import Any

import pytest

from deskc import mcp_server
from deskc.store import Project


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project("shop", tmp_path)


def test_one_part_changes_and_is_marked_as_new(project: Project) -> None:
    project.write_document("plan", "# Plan\n\nCost: 10\n", slides=True)
    project.move_document("plan", 3, 4)
    project.patch_document("plan", "Cost: 10", "Cost: 12")
    (doc,) = project.load_documents()
    assert (doc.x, doc.y, doc.slides, doc.changed) == (3, 4, True, True)
    assert project.read_document("plan") == "# Plan\n\nCost: 12\n"


@pytest.mark.parametrize(("find", "times"), [("a", 2), ("zz", 0), ("", 0)])
def test_the_part_must_be_there_once(project: Project, find: str, times: int) -> None:
    project.write_document("plan", "a a")
    with pytest.raises(ValueError, match=f"matches {times} times"):
        project.patch_document("plan", find, "b")
    assert project.read_document("plan") == "a a"


def test_a_missing_document_is_named(project: Project) -> None:
    with pytest.raises(ValueError, match="no document"):
        project.patch_document("nope", "a", "b")


@pytest.mark.parametrize(
    "body", ["---\n\nText\n\n---\nMore", "---\nNote: x\n---\nMore", "---\n[:\n---\n"]
)
def test_a_document_that_starts_with_a_rule_keeps_its_text(project: Project, body: str) -> None:
    project.write_document("odd", body)
    assert project.read_document("odd") == body
    assert [d.slug for d in project.load_documents()] == ["odd"]


def test_a_hand_written_file_with_a_rule_at_the_top_is_listed(project: Project) -> None:
    project.docs.mkdir(parents=True)
    (project.docs / "hand.md").write_text("---\njust words\n---\n# T\n")
    assert [d.title for d in project.load_documents()] == ["T"]


def test_any_tool_error_is_an_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server.SESSION, "project", Project("shop", tmp_path))
    (tmp_path / "folder").mkdir()
    result: dict[str, Any] = mcp_server.call_tool(
        "add_image", {"document": "a", "path": str(tmp_path / "folder")}
    )
    assert result["isError"]
    assert "Error" in result["content"][0]["text"]


def test_two_matches_are_listed_with_their_lines(project: Project) -> None:
    """The error says where each match is, so the agent can add words to ``find`` (DK-22)."""
    project.write_document("plan", "# Plan\n\n| a | Cost: 10 |\n\nText\n\n| b | Cost: 10 |\n")
    with pytest.raises(ValueError, match="matches") as error:
        project.patch_document("plan", "Cost: 10", "Cost: 12")
    message = str(error.value)
    assert "matches 2 times" in message
    assert "line 3: | a | Cost: 10 |" in message
    assert "line 7: | b | Cost: 10 |" in message


def test_one_match_and_no_match_list_no_lines(project: Project) -> None:
    project.write_document("plan", "# Plan\n\nCost: 10\n")
    with pytest.raises(ValueError, match="matches 0 times") as none:
        project.patch_document("plan", "Cost: 99", "x")
    assert "line" not in str(none.value).split("matches 0 times")[1]
    project.patch_document("plan", "Cost: 10", "Cost: 12")
    assert "Cost: 12" in project.read_document("plan")


def test_many_matches_are_cut_after_ten(project: Project) -> None:
    project.write_document("plan", "# Plan\n\n" + "x\n" * 12)
    with pytest.raises(ValueError, match="and 2 more"):
        project.patch_document("plan", "x", "y")


def test_an_option_patch_lists_its_matches(project: Project) -> None:
    project.propose_option("home", "a", "<p>x</p>\n<p>x</p>", "n", view="web:/")
    with pytest.raises(ValueError, match="matches") as error:
        project.patch_option("home", "a", "<p>x</p>", "y")
    assert "line 1: <p>x</p>" in str(error.value)
    assert "line 2: <p>x</p>" in str(error.value)
