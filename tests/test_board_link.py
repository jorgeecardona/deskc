"""The agent gets the board link after a write, and a project gets a board on its first write."""

from pathlib import Path

import pytest

from deskc import hub
from deskc.mcp_server import call_tool, configure, keep_board

PAGE = "<!doctype html><p>hello</p>"


@pytest.fixture
def registered(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Replace the hub call with one that records the roots it was asked to register."""
    roots: list[Path] = []

    def register(root: Path) -> hub.Registration:
        roots.append(root)
        return hub.Registration("shop", "http://shop.localhost:8765/", "http://localhost:8765/")

    monkeypatch.setattr(hub, "register", register)
    return roots


def test_reading_an_empty_project_does_not_start_a_board(
    tmp_path: Path, registered: list[Path]
) -> None:
    configure(tmp_path)
    keep = keep_board()
    keep("")
    keep("list_artifacts")
    keep("get_choices")
    assert registered == []


def test_the_first_write_adds_the_project(tmp_path: Path, registered: list[Path]) -> None:
    configure(tmp_path)
    keep_board()("propose_option")
    assert registered == [tmp_path.resolve()]


def test_a_project_with_content_gets_a_board_on_any_call(
    tmp_path: Path, registered: list[Path]
) -> None:
    (tmp_path / "product" / "docs").mkdir(parents=True)
    (tmp_path / "product" / "docs" / "plan.md").write_text("# Plan\n")
    configure(tmp_path)
    keep_board()("get_choices")
    assert registered == [tmp_path.resolve()]


def test_a_write_result_ends_with_the_board_link(tmp_path: Path, registered: list[Path]) -> None:
    configure(tmp_path)
    keep_board()("propose_option")
    result = call_tool(
        "propose_option",
        {"design": "home", "option_id": "a", "html": PAGE, "note": "n", "view": "web:/"},
    )
    text = result["content"][0]["text"]
    assert text.startswith("wrote option a of design home")
    assert "All options: http://shop.localhost:8765/#home " in text
    assert "Board:" not in text
    assert text.endswith("See it: http://shop.localhost:8765/#home/a")


def test_a_read_result_has_no_board_link(tmp_path: Path, registered: list[Path]) -> None:
    configure(tmp_path)
    keep_board()("propose_option")
    result = call_tool("get_choices", {})
    assert "Board:" not in result["content"][0]["text"]


def test_without_a_board_the_result_has_no_link(tmp_path: Path) -> None:
    configure(tmp_path)
    result = call_tool("write_document", {"slug": "plan", "markdown": "# Plan\n"})
    assert "Board:" not in result["content"][0]["text"]


def test_a_proposal_asks_the_hub_to_open_the_board(
    tmp_path: Path, registered: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[dict[str, object]] = []

    def tell(name: str, message: dict[str, object]) -> None:
        told.append(message)

    monkeypatch.setattr(hub, "tell", tell)
    configure(tmp_path)
    keep_board()("propose_option")
    call_tool(
        "propose_option",
        {"design": "home", "option_id": "a", "html": PAGE, "note": "n", "view": "web:/"},
    )
    call_tool("get_choices", {})
    assert [m["attention"] for m in told] == [True, False]
    assert told[0]["target"] == "home/a"


def test_a_document_result_links_to_the_page_to_read(
    tmp_path: Path, registered: list[Path]
) -> None:
    configure(tmp_path)
    keep_board()("write_document")
    result = call_tool("write_document", {"slug": "hours", "html": "<h1>Hours</h1>"})
    assert "Read it: http://shop.localhost:8765/#doc/hours" in result["content"][0]["text"]
    assert (tmp_path / "product" / "docs" / "hours.html").exists()
    for arguments in ({"slug": "x"}, {"slug": "x", "html": "<p>1</p>", "markdown": "# 1"}):
        assert call_tool("write_document", arguments)["isError"] is True
