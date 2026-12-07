"""A document is a page to read: markdown or HTML, with notes and pins."""

from pathlib import Path

import pytest

from deskc.store import Pin, Project

CHART = "<h1>Hours at the computer</h1>\n<svg width='10' height='10'></svg>"


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project("shop", tmp_path)


def test_an_html_document_reads_as_a_page_with_its_chart(project: Project) -> None:
    project.write_document("hours", CHART, as_html=True)
    (doc,) = project.load_documents()
    assert (doc.slug, doc.title, doc.format) == ("hours", "Hours at the computer", "html")
    page = project.render_document("hours")
    assert "<svg width='10'" in page
    assert "max-width:820px" in page
    assert page.count("<h1") == 1
    assert project.has_content()


def test_a_part_without_a_heading_gets_its_title(project: Project) -> None:
    project.write_document("hours", "<p>x</p>", "Hours <2026>", as_html=True)
    assert "<h1>Hours &lt;2026&gt;</h1>" in project.render_document("hours")


def test_a_complete_page_is_served_as_written(project: Project) -> None:
    page = "<!doctype html><style>body{margin:0}</style><h1>T</h1>"
    project.write_document("full", page, as_html=True)
    assert project.render_document("full") == page


def test_a_title_cannot_end_the_settings_comment(project: Project) -> None:
    project.write_document("hours", CHART, "a --> b", as_html=True)
    project.move_document("hours", 3, 4)
    (doc,) = project.load_documents()
    assert (doc.title, doc.x, doc.y) == ("a --> b", 3, 4)
    assert project.read_document("hours") == CHART


def test_a_slug_has_one_file_and_keeps_its_place(project: Project) -> None:
    project.write_document("hours", "# Text")
    project.move_document("hours", 10, 20)
    project.write_document("hours", CHART, as_html=True)
    assert sorted(p.name for p in project.docs.iterdir()) == ["hours.html"]
    (doc,) = project.load_documents()
    assert (doc.x, doc.y) == (10, 20)
    project.write_document("hours", "# Text again")
    assert sorted(p.name for p in project.docs.iterdir()) == ["hours.md"]
    assert project.load_documents()[0].x == 10


def test_a_document_takes_a_pin_on_its_page_only(project: Project) -> None:
    project.write_document("hours", CHART, as_html=True)
    page = Pin("page", 0.5, 20, 800, 600, "Hours", "h1")
    note = project.add_note("doc/hours", "person", "note", "this", pin=page)
    assert project.load_notes() == [note]
    with pytest.raises(ValueError, match="its page"):
        project.add_note("doc/hours", "person", "note", "x", pin=Pin("frame", 0, 0, 1, 1))
