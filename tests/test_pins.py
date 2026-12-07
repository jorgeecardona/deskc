"""A note can point at a spot: the pin is stored, checked and handed to the agent."""

import json
from pathlib import Path
from typing import Any

import pytest

from deskc.mcp_server import SESSION, get_feedback, wait_for_feedback
from deskc.store import Project, parse_pin

PAGE = "<!doctype html><button>Save</button>"
PAGE_PIN: dict[str, Any] = {
    "space": "page",
    "x": 0.5,
    "y": 900,
    "width": 1280,
    "height": 800,
    "text": "Save",
    "selector": "body > button:nth-of-type(1)",
    "ex": 0.25,
    "ey": 0.75,
}
FRAME_PIN: dict[str, Any] = {"space": "frame", "x": 0.1, "y": 0.9, "width": 1280, "height": 700}


@pytest.fixture
def project(tmp_path: Path) -> Project:
    project = Project("test", tmp_path)
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    return project


def test_a_pin_is_written_with_the_note_and_read_back(project: Project) -> None:
    pin = parse_pin(PAGE_PIN)
    project.add_note("home/a", "person", "changes", "bigger", pin=pin)
    (note,) = project.load_notes()
    assert note.pin == pin


def test_a_note_without_a_pin_has_no_pin_key_so_an_older_deskc_reads_it(project: Project) -> None:
    project.add_note("home/a", "person", "note", "plain")
    assert "pin" not in json.loads(project.notes_path.read_text())


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"space": "screen"}, "space"),
        ({"x": 2}, "pin x"),
        ({"x": "left"}, "pin x"),
        ({"x": float("nan")}, "pin x"),
        ({"y": -1}, "pin y"),
        ({"width": 0}, "pin width"),
        ({"text": 3}, "pin text"),
    ],
)
def test_a_bad_pin_is_refused(change: dict[str, Any], reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        parse_pin({**PAGE_PIN, **change})


def test_the_y_of_a_frame_pin_is_a_fraction() -> None:
    with pytest.raises(ValueError, match="pin y"):
        parse_pin({**FRAME_PIN, "y": 900})


def test_long_text_is_cut_and_a_long_selector_is_dropped() -> None:
    pin = parse_pin({**PAGE_PIN, "text": "x" * 200, "selector": "div " * 200})
    assert pin.text == "x" * 80
    assert pin.selector is None


def test_half_of_an_emoji_does_not_stop_the_note(project: Project) -> None:
    pin = parse_pin({**PAGE_PIN, "text": "ok \ud83d"})
    project.add_note("home/a", "person", "note", "x", pin=pin)
    assert project.load_notes()[0].pin == pin


def test_only_a_note_on_an_option_can_have_a_pin(project: Project) -> None:
    project.write_document("brief", "# Brief")
    for target, author, kind in (("doc/brief", "person", "note"), ("home/a", "person", "choice")):
        with pytest.raises(ValueError, match="pin"):
            project.add_note(target, author, kind, "x", pin=parse_pin(PAGE_PIN))


def test_the_agent_reads_the_element_of_a_page_pin_and_a_warning_on_a_frame_pin(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(SESSION, "project", project)
    project.add_note("home/a", "person", "note", "plain")
    project.add_note("home/a", "person", "note", "one", pin=parse_pin(PAGE_PIN))
    project.add_note("home/a", "person", "note", "two", pin=parse_pin(FRAME_PIN))
    plain, page, frame = get_feedback()
    assert "pin" not in plain
    assert (page["pin"]["text"], page["pin"]["selector"]) == ("Save", PAGE_PIN["selector"])
    assert "accuracy" in frame["pin"]
    assert "selector" not in frame["pin"]
    assert wait_for_feedback(timeout=1) == [plain, page, frame]
