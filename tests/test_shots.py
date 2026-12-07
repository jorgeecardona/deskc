"""A person pastes a screenshot: it is saved, logged for the agent, and can be pinned and removed."""

from pathlib import Path
from typing import Any

import pytest

from deskc.store import Pin, Project, image_extension

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project("shop", tmp_path)


@pytest.mark.parametrize(
    ("data", "extension"),
    [(PNG, "png"), (b"\xff\xd8\xff\xe0rest", "jpg"), (b"RIFF\0\0\0\0WEBPrest", "webp")],
)
def test_the_type_comes_from_the_first_bytes(data: bytes, extension: str) -> None:
    assert image_extension(data) == extension


@pytest.mark.parametrize("data", [b"<svg onload=alert(1)>", b"GIF89a", b"", b"RIFF\0\0\0\0WAVE"])
def test_other_files_are_refused(project: Project, data: bytes) -> None:
    with pytest.raises(ValueError, match="PNG, JPEG or WebP"):
        project.add_shot(data, 10, 10, 0, 0)
    assert not project.has_content()


def test_a_screenshot_is_an_event_with_the_path_of_the_file(project: Project) -> None:
    shot, note = project.add_shot(PNG, 800, 600, 5, 7)
    assert project.load_shots() == [shot]
    assert project.has_content()
    assert (note.kind, note.target) == ("image", f"shot/{shot.id}")
    assert Path(project.event(note)["path"]).read_bytes() == PNG
    assert [n.kind for n in project.unhandled()] == ["image"]


def test_screenshots_are_not_committed_by_default(project: Project) -> None:
    project.add_shot(PNG, 1, 1, 0, 0)
    assert (project.shots / ".gitignore").read_text().endswith("\n*\n")


def test_a_pin_on_a_screenshot_is_a_fraction_of_the_picture(project: Project) -> None:
    shot, _ = project.add_shot(PNG, 800, 600, 0, 0)
    pin = Pin("image", 0.5, 0.25, 800, 600)
    note = project.add_note(f"shot/{shot.id}", "person", "changes", "this", pin=pin)
    event: dict[str, Any] = project.event(note)
    assert event["pin"] == {"space": "image", "x": 0.5, "y": 0.25, "width": 800, "height": 600}
    assert event["path"].endswith(shot.file)


def test_an_image_pin_belongs_to_a_screenshot_only(project: Project) -> None:
    shot, _ = project.add_shot(PNG, 800, 600, 0, 0)
    project.propose_option("home", "a", "<!doctype html>x", "n", view="web:/")
    for target, space in (("home/a", "image"), (f"shot/{shot.id}", "frame")):
        with pytest.raises(ValueError, match="screenshot"):
            project.add_note(target, "person", "note", "x", pin=Pin(space, 0, 0, 1, 1))


def test_a_removed_screenshot_no_longer_waits_for_the_agent(project: Project) -> None:
    shot, _ = project.add_shot(PNG, 800, 600, 0, 0)
    project.add_note(f"shot/{shot.id}", "person", "note", "look")
    project.remove_shot(shot.id)
    assert project.load_shots() == []
    assert not (project.shots / shot.file).exists()
    assert project.unhandled() == []


def test_a_screenshot_can_be_moved(project: Project) -> None:
    shot, _ = project.add_shot(PNG, 800, 600, 0, 0)
    project.move_shot(shot.id, 40, 50)
    (moved,) = project.load_shots()
    assert (moved.x, moved.y) == (40, 50)


@pytest.mark.parametrize("slug", ["doc", "shot"])
def test_a_design_cannot_take_a_reserved_name(project: Project, slug: str) -> None:
    with pytest.raises(ValueError, match="cannot be named"):
        project.propose_option(slug, "a", "<!doctype html>x", "n", view="web:/")
