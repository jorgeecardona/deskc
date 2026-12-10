"""A document is a page to read: markdown or HTML, with notes and pins."""

import os
from pathlib import Path

import pytest

from deskc.store import Pin, Project, parse_pin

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
    assert "max-width:var(--measure)" in page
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
    assert sorted(p.name for p in project.docs.iterdir() if p.is_file()) == ["hours.html"]
    (doc,) = project.load_documents()
    assert (doc.x, doc.y) == (10, 20)
    project.write_document("hours", "# Text again")
    assert sorted(p.name for p in project.docs.iterdir() if p.is_file()) == ["hours.md"]
    assert project.load_documents()[0].x == 10


def test_a_document_takes_a_pin_on_its_page_only(project: Project) -> None:
    project.write_document("hours", CHART, as_html=True)
    page = Pin("page", 0.5, 20, 800, 600, "Hours", "h1")
    note = project.add_note("doc/hours", "person", "note", "this", pin=page)
    assert project.load_notes() == [note]
    with pytest.raises(ValueError, match="its page"):
        project.add_note("doc/hours", "person", "note", "x", pin=Pin("frame", 0, 0, 1, 1))


def test_a_comment_on_selected_text_gives_the_agent_the_words(project: Project) -> None:
    project.write_document("brief", "# Brief\n\nShip it on Friday.")
    pin = parse_pin(
        {
            "space": "page",
            "x": 0.1,
            "y": 40,
            "width": 800,
            "height": 600,
            "quote": "on Friday",
            "prefix": "Ship it ",
            "suffix": ".",
        }
    )
    note = project.add_note("doc/brief", "person", "changes", "Monday", pin=pin)
    (saved,) = project.load_notes()
    assert saved == note
    event = project.event(saved)["pin"]
    assert (event["quote"], event["prefix"], event["suffix"]) == ("on Friday", "Ship it ", ".")


def test_a_long_quote_is_cut_and_a_frame_pin_has_none() -> None:
    base = {"x": 0.1, "y": 0.5, "width": 800, "height": 600, "quote": "x" * 900}
    assert parse_pin({**base, "space": "page"}).quote == "x" * 500
    assert parse_pin({**base, "space": "frame"}).quote is None


def test_a_pin_without_a_quote_shows_no_quote_keys(project: Project) -> None:
    project.write_document("brief", "# Brief")
    pin = Pin("page", 0.5, 20, 800, 600, "Brief", "h1")
    note = project.add_note("doc/brief", "person", "note", "x", pin=pin)
    assert "quote" not in project.event(note)["pin"]


def test_a_rewrite_keeps_what_the_person_last_read(project: Project) -> None:
    project.write_document("brief", "# Brief\n\nfirst")
    assert project.load_documents()[0].changed is False
    project.write_document("brief", "# Brief\n\nsecond")
    project.write_document("brief", "# Brief\n\nthird")
    before = project.unread_version("brief")
    assert before is not None
    assert "first" in before.read_text()
    assert project.load_documents()[0].changed is True
    assert [d.slug for d in project.load_documents()] == ["brief"]
    assert not any(".before" in name for name in project.snapshot())
    project.mark_read("brief")
    assert project.load_documents()[0].changed is False


def test_the_same_text_again_is_not_a_change(project: Project) -> None:
    project.write_document("brief", "# Brief")
    project.write_document("brief", "# Brief", "New title")
    assert project.unread_version("brief") is None


def test_a_removed_document_goes_to_the_trash_with_its_events(project: Project) -> None:
    project.write_document("brief", "# Brief\n\none")
    project.write_document("brief", "# Brief\n\ntwo")
    project.add_note("doc/brief", "person", "note", "hm")
    kept = project.remove_document("brief")
    assert kept.parent.name == ".trash"
    assert "two" in kept.read_text()
    assert project.load_documents() == []
    assert project.unhandled() == []
    assert project.unread_version("brief") is None
    with pytest.raises(KeyError):
        project.remove_document("brief")


def test_a_picture_is_copied_in_and_addressed_relative_to_the_document(
    project: Project, tmp_path: Path
) -> None:
    source = tmp_path / "My Chart (v2).PNG"
    source.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x")
    address = project.add_image("brief", source)
    assert address == "assets/brief/my-chart-v2.png"
    assert (project.docs / address).read_bytes() == source.read_bytes()
    project.write_document("brief", f"# Brief\n\n![chart]({address})")
    assert f'src="{address}"' in project.render_document("brief")
    assert [d.slug for d in project.load_documents()] == ["brief"]


def test_only_pictures_are_copied_in(project: Project, tmp_path: Path) -> None:
    secret = tmp_path / "id_rsa.png"
    secret.write_text("-----BEGIN KEY-----")
    with pytest.raises(ValueError, match="PNG, JPEG or WebP"):
        project.add_image("brief", secret)
    with pytest.raises(ValueError, match="lowercase"):
        project.add_image("../x", secret)


def test_moving_a_card_does_not_make_a_document_newer(project: Project) -> None:
    project.write_document("plan", "# Plan")
    path = project.doc_path("plan")
    os.utime(path, (1_000_000.0, 1_000_000.0))
    project.move_document("plan", 5, 6)
    (doc,) = project.load_documents()
    assert 1_000_000 < doc.updated < 1_000_001
    assert path.stat().st_mtime != 1_000_000.0


def test_a_document_joins_a_group_and_keeps_it(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("one", "# One\n", group="launch-plan")
    project.write_document("one", "# One again\n")
    project.patch_document("one", "again", "twice")
    assert project.load_documents()[0].group == "launch-plan"
    project.write_document("one", "# One\n", group="")
    assert project.load_documents()[0].group is None


def test_an_html_document_has_a_group_too(tmp_path: Path) -> None:
    project = Project("shop", tmp_path)
    project.write_document("page", "<h1>Page</h1>", as_html=True, group="launch-plan")
    project.write_document("page", "<h1>Page 2</h1>", as_html=True)
    assert project.load_documents()[0].group == "launch-plan"


@pytest.mark.parametrize("name", ["Launch Plan", "../x", "a/b"])
def test_a_group_name_is_plain(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="group"):
        Project("shop", tmp_path).write_document("one", "# One\n", group=name)


def test_the_text_width_is_a_setting_of_the_document(project: Project) -> None:
    project.write_document("note", "# Note\n\nwords\n")
    assert "html{--measure" not in project.render_document("note")
    project.write_document("note", "# Note\n\nwords\n", width="wide")
    assert "html{--measure:980px}" in project.render_document("note")
    project.write_document("note", "# Note\n\nmore words\n")
    assert "html{--measure:980px}" in project.render_document("note")  # kept
    project.write_document("note", "# Note\n\nmore words\n", width="")
    assert "html{--measure" not in project.render_document("note")
    with pytest.raises(ValueError, match="width is one of"):
        project.write_document("note", "# Note\n\nwords\n", width="huge")


def test_a_width_that_is_not_known_is_ignored_in_a_file(project: Project) -> None:
    project.docs.mkdir(parents=True, exist_ok=True)
    (project.docs / "odd.md").write_text("---\nwidth: huge\n---\n# Odd\n\nwords\n")
    assert "html{--measure" not in project.render_document("odd")
