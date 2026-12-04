"""The store reads and writes the files the board shows."""

from pathlib import Path

import pytest

from deskc.store import Project

PAGE = "<!doctype html><p>hello</p>"


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project("test", tmp_path)


def test_propose_creates_design_with_state_proposed(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/", title="Home")
    (design,) = project.load_designs()
    assert design.chosen is None
    assert [(o.id, o.state) for o in design.options] == [("a", "proposed")]


def test_propose_without_view_fails_for_unknown_design(project: Project) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        project.propose_option("home", "a", PAGE, "first")


def test_propose_rejects_text_that_is_not_html(project: Project) -> None:
    with pytest.raises(ValueError, match="must be HTML"):
        project.propose_option("home", "a", "plain", "n", view="web:/")


@pytest.mark.parametrize("name", ["../evil", "A", "", "a/b", "-a"])
def test_names_are_checked(project: Project, name: str) -> None:
    with pytest.raises(ValueError, match="lowercase"):
        project.propose_option(name, "a", PAGE, "n", view="web:/")


def test_choose_marks_the_others_rejected(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    project.propose_option("home", "b", PAGE, "second")
    project.choose("home", "b")
    (design,) = project.load_designs()
    assert design.chosen == "b"
    assert {o.id: o.state for o in design.options} == {"a": "rejected", "b": "chosen"}


def test_replacing_an_option_keeps_its_position_and_state(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    project.move_option("home", "a", 10, 20)
    project.choose("home", "a")
    project.propose_option("home", "a", PAGE + "<b>", "second")
    (option,) = project.load_designs()[0].options
    assert (option.x, option.y, option.state, option.note) == (10, 20, "chosen", "second")


def test_document_keeps_position_when_rewritten(project: Project) -> None:
    project.write_document("brief", "# Brief\n\nv1")
    project.move_document("brief", 5, 6)
    project.write_document("brief", "# Brief\n\nv2")
    (doc,) = project.load_documents()
    assert (doc.title, doc.x, doc.y) == ("Brief", 5, 6)
    assert project.read_document("brief") == "# Brief\n\nv2"


def test_document_html_is_escaped(project: Project) -> None:
    project.write_document("brief", "# Brief\n\n<script>alert(1)</script>")
    assert "<script>" not in project.render_document("brief")


def test_snapshot_lists_files_without_dotfiles(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    names = set(project.snapshot())
    assert names == {"designs/home.yaml", "designs/home/a.html"}


def test_width_is_saved_and_kept_when_the_option_is_replaced(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/", width=1280)
    project.propose_option("home", "a", PAGE + "<b>", "second")
    assert project.load_designs()[0].options[0].width == 1280
    project.propose_option("home", "a", PAGE, "third", width=390)
    assert project.load_designs()[0].options[0].width == 390


@pytest.mark.parametrize("width", [319, 2561, 0, -5, True])
def test_a_bad_width_is_refused_and_nothing_is_written(project: Project, width: int) -> None:
    with pytest.raises(ValueError, match="width must be"):
        project.propose_option("home", "a", PAGE, "n", view="web:/", width=width)
    assert not project.design_path("home").exists()


def test_the_shared_css_is_written_inside_the_design_folder(project: Project) -> None:
    project.write_design_css("home", "body { margin: 0 }")
    assert (project.designs / "home" / "shared.css").read_text() == "body { margin: 0 }"


@pytest.mark.parametrize("css", ["", "  \n", "</style><script>x</script>"])
def test_bad_css_is_refused(project: Project, css: str) -> None:
    with pytest.raises(ValueError, match="css"):
        project.write_design_css("home", css)


def test_a_patch_changes_only_the_matching_piece(project: Project) -> None:
    project.propose_option("home", "a", "<h1>One</h1><p>two</p>", "n", view="web:/")
    project.patch_option("home", "a", "<h1>One</h1>", "<h1>Uno</h1>")
    assert (project.designs / "home" / "a.html").read_text() == "<h1>Uno</h1><p>two</p>"


@pytest.mark.parametrize(
    ("find", "reason"), [("<div>", "0 times"), ("<", "4 times"), ("", "empty")]
)
def test_a_patch_must_match_exactly_once(project: Project, find: str, reason: str) -> None:
    project.propose_option("home", "a", "<h1>One</h1><p>two</p>", "n", view="web:/")
    with pytest.raises(ValueError, match=reason):
        project.patch_option("home", "a", find, "x")
    assert (project.designs / "home" / "a.html").read_text() == "<h1>One</h1><p>two</p>"


def test_patching_an_unknown_option_is_a_key_error(project: Project) -> None:
    project.propose_option("home", "a", "<p>x</p>", "n", view="web:/")
    with pytest.raises(KeyError):
        project.patch_option("home", "zzz", "x", "y")


def test_a_choice_and_a_note_are_events_the_agent_has_not_handled(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    project.propose_option("home", "b", PAGE, "second")
    project.add_note("home/a", "person", "note", "make the header smaller")
    project.choose("home", "b")
    pending = project.unhandled()
    assert [(n.kind, n.target) for n in pending] == [("note", "home/a"), ("choice", "home/b")]


def test_the_agent_handles_an_event_with_a_reply(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    note = project.add_note("home/a", "person", "changes", "use blue")
    project.handle_note(note.id, "done: blue now")
    assert project.unhandled() == []
    kinds = [(n.author, n.kind, n.ref) for n in project.load_notes()]
    assert kinds == [
        ("person", "changes", None),
        ("agent", "reply", note.id),
        ("agent", "handled", note.id),
    ]


def test_a_reply_alone_keeps_the_event_open(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    note = project.add_note("home/a", "person", "note", "why this grid?")
    project.handle_note(note.id, "because of the table", handled=False)
    assert [n.id for n in project.unhandled()] == [note.id]


@pytest.mark.parametrize(
    ("author", "kind", "target", "text", "reason"),
    [
        ("person", "note", "home/a", "  ", "text is empty"),
        ("person", "reply", "home/a", "x", "cannot write"),
        ("agent", "note", "home/a", "x", "cannot write"),
        ("person", "note", "home/zzz", "x", "unknown target"),
        ("person", "note", "../x", "x", "unknown target"),
        ("person", "note", "home/a", "x" * 2001, "longer than"),
    ],
)
def test_a_bad_note_is_refused(  # noqa: PLR0913, PLR0917
    project: Project, author: str, kind: str, target: str, text: str, reason: str
) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    with pytest.raises(ValueError, match=reason):
        project.add_note(target, author, kind, text)
    assert project.load_notes() == []


def test_a_damaged_line_in_the_log_is_skipped(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    project.add_note("home/a", "person", "note", "one")
    with project.notes_path.open("a") as log:
        log.write("{not json\n")
    project.add_note("home/a", "person", "note", "two")
    assert [n.text for n in project.load_notes()] == ["one", "two"]


def test_the_notes_file_is_in_the_snapshot(project: Project) -> None:
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    project.add_note("home/a", "person", "note", "x")
    assert "notes.jsonl" in project.snapshot()
