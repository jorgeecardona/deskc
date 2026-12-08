"""A document shown as slides."""

from pathlib import Path

import pytest

from deskc.slides import deck_page, split_slides
from deskc.store import Project

DECK = "# Plan\n\n---\n\n## Cost\n\n<b>raw</b>\n\n```yaml\n---\nkey: 1\n```\n\n---\n"


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project("shop", tmp_path)


def test_a_line_of_dashes_starts_a_slide_but_not_in_a_code_block() -> None:
    assert split_slides(DECK) == ["# Plan", "## Cost\n\n<b>raw</b>\n\n```yaml\n---\nkey: 1\n```"]


def test_markdown_slides_are_sections_with_html_escaped(project: Project) -> None:
    project.write_document("plan", DECK, slides=True)
    (doc,) = project.load_documents()
    assert (doc.title, doc.slides) == ("Plan", True)
    page = project.render_document("plan")
    assert page.count("<section>") == 2
    assert "&lt;b&gt;raw" in page
    assert project.read_document("plan") == DECK


def test_a_rewrite_keeps_slides_until_told_otherwise(project: Project) -> None:
    project.write_document("plan", "# A", slides=True)
    project.write_document("plan", "# B")
    assert project.load_documents()[0].slides
    project.write_document("plan", "# C", slides=False)
    assert not project.load_documents()[0].slides
    assert "<section>" not in project.render_document("plan")


def test_html_slides_are_sections(project: Project) -> None:
    body = "<section><h1>One</h1></section>\n<section class='x'>Two</section>"
    project.write_document("deck", body, as_html=True, slides=True)
    page = project.render_document("deck")
    assert body in page
    assert page.count("<h1") == 1
    for bad in ("<h1>No section</h1>", "<!doctype html><section>x</section>"):
        with pytest.raises(ValueError, match="section"):
            project.write_document("deck", bad, as_html=True)
    assert project.read_document("deck") == body
    assert project.unread_version("deck") is None


def test_a_note_says_which_slide(project: Project) -> None:
    project.write_document("plan", DECK, slides=True)
    note = project.add_note("doc/plan", "person", "changes", "too small", slide=2)
    assert project.load_notes() == [note]
    assert project.event(note)["slide"] == 2
    plain = project.add_note("doc/plan", "person", "note", "ok")
    assert "slide" not in plain.as_event()
    assert '"slide"' not in project.notes_path.read_text().splitlines()[1]
    for bad in (0, 1001):
        with pytest.raises(ValueError, match="slide"):
            project.add_note("doc/plan", "person", "note", "x", slide=bad)


def test_a_deck_in_its_own_tab_does_not_talk_to_itself() -> None:
    page = deck_page("<section>a</section>")
    assert 'if (parent !== window) parent.postMessage({ deskc: "slide"' in page
    assert "if (parent === window || e.source !== parent" in page
