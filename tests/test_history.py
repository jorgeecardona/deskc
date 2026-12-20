"""The history of a document (DK-20): versions, names, comparing, restoring and retention."""

from pathlib import Path
from typing import Any

import pytest

from deskc import mcp_server
from deskc.history import KEEP_ALL_SECONDS, MAX_UNNAMED, WINDOW_SECONDS, History, diff_lines
from deskc.store import Project

DAY = 86400.0


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project("shop", tmp_path)


def test_every_write_and_patch_is_kept_under_its_author(project: Project) -> None:
    project.write_document("plan", "# Plan\n\nCost: 10\n", author="Claude")
    project.patch_document("plan", "Cost: 10", "Cost: 12", author="Claude")
    (version,) = project.list_versions("plan")
    assert (version.author, version.edits) == ("Claude", 2)
    assert project.read_version("plan", version.number) == "# Plan\n\nCost: 12\n"


def test_history_is_in_the_state_folder_not_the_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "elsewhere"
    monkeypatch.setenv("DESKC_STATE", str(state))
    project = Project("shop", tmp_path / "repo")
    project.write_document("plan", "# Plan\n")
    assert list(state.glob("history/shop-*/plan.json"))
    assert not list(project.root.rglob("*.json"))


def test_the_text_before_deskc_kept_history_is_the_first_version(project: Project) -> None:
    project.docs.mkdir(parents=True)
    (project.docs / "plan.md").write_text("# Old\n")
    project.write_document("plan", "# New\n")
    first, second = reversed(project.list_versions("plan"))
    assert (first.author, project.read_version("plan", first.number)) == ("earlier", "# Old\n")
    assert project.read_version("plan", second.number) == "# New\n"


def test_a_change_of_author_or_a_pause_starts_a_new_version(tmp_path: Path) -> None:
    history = History(tmp_path)
    history.record("d", "a", "agent", now=1000.0)
    history.record("d", "b", "agent", now=1000.0 + WINDOW_SECONDS - 1)
    history.record("d", "c", "person", now=1000.0 + WINDOW_SECONDS)
    history.record("d", "d", "person", now=1000.0 + 2 * WINDOW_SECONDS + 5)
    assert [(v.author, v.edits) for v in history.versions("d")] == [
        ("agent", 2),
        ("person", 1),
        ("person", 1),
    ]
    assert history.text("d", 1) == "b"  # the version holds the text at the end of the run


def test_the_same_text_is_not_a_new_version(tmp_path: Path) -> None:
    history = History(tmp_path)
    history.record("d", "a", "agent", now=1.0)
    assert history.record("d", "a", "person", now=2000.0) is None
    assert len(history.versions("d")) == 1


def test_a_named_version_keeps_its_text_and_ends_the_run(project: Project) -> None:
    project.write_document("plan", "one")
    (v,) = project.list_versions("plan")
    project.name_version("plan", v.number, "  Before   the review ")
    project.write_document("plan", "two")
    newest, named = project.list_versions("plan")
    assert named.name == "Before the review"
    assert project.read_version("plan", named.number) == "one"
    assert (newest.name, project.read_version("plan", newest.number)) == (None, "two")
    project.name_version("plan", named.number, "")
    assert project.list_versions("plan")[1].name is None


def test_a_name_must_be_short_and_the_version_must_exist(project: Project) -> None:
    project.write_document("plan", "one")
    with pytest.raises(ValueError, match="at most"):
        project.name_version("plan", 1, "x" * 81)
    with pytest.raises(KeyError):
        project.name_version("plan", 9, "x")


def test_compare_shows_added_and_removed_lines_with_a_little_context() -> None:
    before = "\n".join(f"line {n}" for n in range(1, 21))
    after = before.replace("line 10", "line ten")
    lines = diff_lines(before, after)
    assert [(x.op, x.text) for x in lines if x.op in "+-"] == [("-", "line 10"), ("+", "line ten")]
    assert lines[0].op == "~"
    assert lines[0].text == "6 unchanged lines"
    assert len(lines) == 1 + 3 + 2 + 3 + 1


def test_compare_two_versions_or_one_against_the_document_now(project: Project) -> None:
    project.write_document("plan", "a\nb\n", author="x")
    project.write_document("plan", "a\nc\n", author="y")
    versions = project.list_versions("plan")
    old = versions[1].number
    new = versions[0].number
    pair = [(x.op, x.text) for x in project.compare_versions("plan", old, new) if x.op != " "]
    assert pair == [("-", "b"), ("+", "c")]
    assert project.compare_versions("plan", old) == project.compare_versions("plan", old, new)


def test_restore_makes_a_new_version_and_loses_nothing(project: Project) -> None:
    project.write_document("plan", "one", author="agent")
    project.write_document("plan", "two", author="other")
    old = project.list_versions("plan")[1].number
    made = project.restore_version("plan", old, "person")
    assert project.read_document("plan") == "one"
    assert (made.kind, made.restored_from, made.author) == ("restore", old, "person")
    texts = [project.read_version("plan", v.number) for v in project.list_versions("plan")]
    assert texts == ["one", "two", "one"]


def test_restore_brings_back_html_as_html(project: Project) -> None:
    project.write_document("page", "<h1>A</h1>", as_html=True)
    project.write_document("page", "# B", author="other")
    first = project.list_versions("page")[1].number
    project.restore_version("page", first)
    assert project.doc_path("page").suffix == ".html"
    assert project.read_document("page") == "<h1>A</h1>"


def test_a_hand_edit_is_kept_as_a_file_version(project: Project) -> None:
    project.write_document("plan", "one")
    path = project.doc_path("plan")
    path.write_text(path.read_text().replace("one", "edited by hand"))
    project.note_file_edits(["docs/plan.md"])
    newest = project.list_versions("plan")[0]
    assert newest.author == "file"
    assert project.read_version("plan", newest.number) == "edited by hand"


def test_a_file_of_a_space_has_history_but_cannot_be_restored(tmp_path: Path) -> None:
    (tmp_path / "deskc.toml").write_text('[[space]]\nname = "adr"\npath = "adr"\n')
    (tmp_path / "adr").mkdir()
    note = tmp_path / "adr" / "one.md"
    note.write_text("# One\n")
    project = Project("shop", tmp_path)
    slug = next(iter(project.outside()))
    project.note_file_edits([f"space/{slug}"])
    note.write_text("# One\n\nMore\n")
    project.note_file_edits([f"space/{slug}"])
    assert len(project.list_versions(slug)) == 2
    with pytest.raises(ValueError, match="read-only"):
        project.restore_version(slug, 1)


def test_notebooks_and_tables_have_no_history(tmp_path: Path) -> None:
    (tmp_path / "deskc.toml").write_text('[[space]]\nname = "d"\npath = "d"\ninclude = "*.csv"\n')
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "t.csv").write_text("a,b\n1,2\n")
    project = Project("shop", tmp_path)
    slug = next(iter(project.outside()))
    assert not project.has_history(slug)
    assert project.list_versions(slug) == []


def test_old_unnamed_versions_fold_to_one_a_day_and_named_ones_stay(tmp_path: Path) -> None:
    history = History(tmp_path)
    start = 100 * DAY
    for n in range(6):  # three days, two versions each, long ago
        history.record("d", f"old {n}", f"a{n}", now=start + (n // 2) * DAY + (n % 2) * 3600)
    history.name("d", 1, "keep me")
    now = start + KEEP_ALL_SECONDS + 10 * DAY
    history.record("d", "fresh", "z", now=now)
    kept = {v.number: v.name for v in history.versions("d")}
    assert kept == {
        1: "keep me",
        2: None,
        4: None,
        6: None,
        7: None,
    }  # named, and newest of each day
    recent = start + KEEP_ALL_SECONDS + 10 * DAY
    history.record("d", "fresh 2", "y", now=recent + 100)
    history.record("d", "fresh 3", "x", now=recent + 200)
    assert (
        len(history.versions("d")) == 7
    )  # five kept, two new: younger than 30 days: every version stays


def test_there_is_a_cap_on_unnamed_versions(tmp_path: Path) -> None:
    history = History(tmp_path)
    for n in range(MAX_UNNAMED + 20):
        history.record("d", f"text {n}", f"author {n}", now=1000.0 + n)
    kept = history.versions("d")
    assert len(kept) == MAX_UNNAMED
    assert kept[-1].number == MAX_UNNAMED + 20


def test_a_bad_history_file_is_an_empty_history(tmp_path: Path) -> None:
    history = History(tmp_path)
    tmp_path.joinpath("d.json").write_text("not json")
    assert history.versions("d") == []
    history.record("d", "a", "x")
    assert len(history.versions("d")) == 1


def tool(tool_name: str, /, **arguments: Any) -> tuple[str, bool]:
    result: dict[str, Any] = mcp_server.call_tool(tool_name, arguments)
    return result["content"][0]["text"], result["isError"]


def test_the_agent_lists_reads_names_and_restores_versions(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    mcp_server.configure(project.root)
    monkeypatch.setitem(mcp_server.AUTHOR, "name", "first-client")
    tool("write_document", slug="plan", markdown="# Plan\n\nCost: 10\n")
    tool("patch_document", slug="plan", find="Cost: 10", replace="Cost: 12")
    monkeypatch.setitem(mcp_server.AUTHOR, "name", "other-client")
    tool("write_document", slug="plan", markdown="# Plan\n\nCost: 99\n")
    listing, error = tool("list_versions", slug="plan")
    assert not error
    assert listing.splitlines()[0].startswith("2: ")
    assert "other-client, 1 edit(s)" in listing.splitlines()[0]
    assert tool("read_document", slug="plan", version=1)[0] == "# Plan\n\nCost: 12\n"
    named, _ = tool("name_version", slug="plan", version=1, name="Before the review")
    assert "Before the review" in named
    assert '"Before the review"' in tool("list_versions", slug="plan")[0]
    text, error = tool("restore_version", slug="plan", version=1)
    assert not error
    assert "it is now version 3" in text
    assert tool("read_document", slug="plan")[0] == "# Plan\n\nCost: 12\n"
    assert "restored from 1" in tool("list_versions", slug="plan")[0]


def test_the_agent_gets_a_reason_for_a_wrong_version(project: Project) -> None:
    mcp_server.configure(project.root)
    tool("write_document", slug="plan", markdown="# Plan\n")
    assert tool("read_document", slug="plan", version=9)[1]
    assert tool("restore_version", slug="plan", version=9)[1]
    assert tool("list_versions", slug="nope")[1]
