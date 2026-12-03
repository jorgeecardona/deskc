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
