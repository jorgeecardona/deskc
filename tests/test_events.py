"""The ``on_event`` command: it comes from the user's file and gets the person's events."""

import json
import sys
import time
from pathlib import Path

import pytest

from deskc.events import Notifier, config_path, load_command, run_command
from deskc.store import Project

APPEND = "import sys; open(sys.argv[1], 'a').write(sys.stdin.read() + '\\n')"


def settings(text: str) -> None:
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text(text)


@pytest.fixture
def project(tmp_path: Path) -> Project:
    project = Project("shop", tmp_path / "shop")
    project.propose_option("home", "a", "<!doctype html><p>x</p>", "first", view="web:/")
    return project


def test_the_command_gets_each_event_as_json_in_order(project: Project, tmp_path: Path) -> None:
    seen = tmp_path / "seen"
    settings(json.dumps({"on_event": [sys.executable, "-c", APPEND, str(seen)]}))
    notifier = Notifier()
    notifier.send(project, project.add_note("home/a", "person", "changes", "use blue"))
    notifier.send(project, project.choose("home", "a"))
    notifier.drain()
    first, second = (json.loads(line) for line in seen.read_text().splitlines())
    assert (first["project"], first["root"]) == ("shop", str(project.root))
    assert (first["kind"], first["text"], first["target"]) == ("changes", "use blue", "home/a")
    assert second["kind"] == "choice"


def test_a_command_in_the_project_folder_is_not_read(project: Project) -> None:
    (project.root / "product" / "deskc.yaml").write_text("on_event: [touch, ran]\n")
    assert load_command() is None


@pytest.mark.parametrize("text", ["on_event: notify-send", "on_event: []", "on_event: [1]"])
def test_a_command_that_is_not_a_list_of_strings_is_refused(text: str) -> None:
    settings(text)
    with pytest.raises(ValueError, match="list of strings"):
        load_command()


def test_a_bad_settings_file_does_not_stop_later_events(project: Project, tmp_path: Path) -> None:
    notifier = Notifier()
    settings("on_event: [unclosed")
    notifier.send(project, project.add_note("home/a", "person", "note", "one"))
    notifier.drain()
    seen = tmp_path / "seen"
    settings(json.dumps({"on_event": [sys.executable, "-c", APPEND, str(seen)]}))
    notifier.send(project, project.add_note("home/a", "person", "note", "two"))
    notifier.drain()
    assert json.loads(seen.read_text())["text"] == "two"


def test_a_failure_is_reported_with_the_end_of_stderr() -> None:
    problem = run_command((sys.executable, "-c", "raise SystemExit('no bus')"), "{}", 5)
    assert problem == "exit 1: no bus"
    assert "cannot start" in str(run_command(("/nonexistent",), "{}", 5))


def test_a_slow_command_is_killed_with_its_children() -> None:
    slow = "import subprocess, time; subprocess.Popen(['sleep', '30']); time.sleep(30)"
    started = time.monotonic()
    assert run_command((sys.executable, "-c", slow), "{}", 0.5) == "killed after 0.5 s"
    assert time.monotonic() - started < 5
