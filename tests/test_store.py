"""The store reads and writes the files the board shows."""

from pathlib import Path

import pytest

from deskc import store

PAGE = "<!doctype html><p>hello</p>"


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(store, "DESIGNS", tmp_path / "designs")
    monkeypatch.setattr(store, "DOCS", tmp_path / "docs")
    return tmp_path


def test_propose_creates_design_with_state_proposed() -> None:
    store.propose_option("home", "a", PAGE, "first", view="web:/", title="Home")
    (design,) = store.load_designs()
    assert design.chosen is None
    assert [(o.id, o.state) for o in design.options] == [("a", "proposed")]


def test_propose_without_view_fails_for_unknown_design() -> None:
    with pytest.raises(ValueError, match="does not exist"):
        store.propose_option("home", "a", PAGE, "first")


def test_propose_rejects_text_that_is_not_html() -> None:
    with pytest.raises(ValueError, match="must be HTML"):
        store.propose_option("home", "a", "plain", "n", view="web:/")


@pytest.mark.parametrize("name", ["../evil", "A", "", "a/b", "-a"])
def test_names_are_checked(name: str) -> None:
    with pytest.raises(ValueError, match="lowercase"):
        store.propose_option(name, "a", PAGE, "n", view="web:/")


def test_choose_marks_the_others_rejected() -> None:
    store.propose_option("home", "a", PAGE, "first", view="web:/")
    store.propose_option("home", "b", PAGE, "second")
    store.choose("home", "b")
    (design,) = store.load_designs()
    assert design.chosen == "b"
    assert {o.id: o.state for o in design.options} == {"a": "rejected", "b": "chosen"}


def test_replacing_an_option_keeps_its_position_and_state() -> None:
    store.propose_option("home", "a", PAGE, "first", view="web:/")
    store.move_option("home", "a", 10, 20)
    store.choose("home", "a")
    store.propose_option("home", "a", PAGE + "<b>", "second")
    (option,) = store.load_designs()[0].options
    assert (option.x, option.y, option.state, option.note) == (10, 20, "chosen", "second")


def test_document_keeps_position_when_rewritten() -> None:
    store.write_document("brief", "# Brief\n\nv1")
    store.move_document("brief", 5, 6)
    store.write_document("brief", "# Brief\n\nv2")
    (doc,) = store.load_documents()
    assert (doc.title, doc.x, doc.y) == ("Brief", 5, 6)
    assert store.read_document("brief") == "# Brief\n\nv2"


def test_document_html_is_escaped() -> None:
    store.write_document("brief", "# Brief\n\n<script>alert(1)</script>")
    assert "<script>" not in store.render_document("brief")


def test_snapshot_lists_files_without_dotfiles() -> None:
    store.propose_option("home", "a", PAGE, "first", view="web:/")
    names = set(store.snapshot())
    assert names == {"designs/home.yaml", "designs/home/a.html"}
