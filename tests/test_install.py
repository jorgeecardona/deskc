"""``deskc install``: for the user through ``claude``, or into a project's ``.mcp.json``."""

import json
import sys
from pathlib import Path

import pytest

from deskc.cli import main
from deskc.install import SERVER, install, project_files


def test_creates_the_file(tmp_path: Path) -> None:
    path, changed = install(tmp_path)
    assert changed
    assert json.loads(path.read_text()) == {"mcpServers": {"deskc": SERVER}}


def test_keeps_other_servers_and_is_idempotent(tmp_path: Path) -> None:
    (tmp_path / ".mcp.json").write_text(json.dumps({"mcpServers": {"x": {"command": "x"}}, "a": 1}))
    _, first = install(tmp_path)
    _, second = install(tmp_path)
    assert (first, second) == (True, False)
    data = json.loads((tmp_path / ".mcp.json").read_text())
    assert data["a"] == 1
    assert set(data["mcpServers"]) == {"x", "deskc"}


def test_refuses_a_broken_file(tmp_path: Path) -> None:
    (tmp_path / ".mcp.json").write_text("{nope")
    with pytest.raises(ValueError, match="not valid JSON"):
        install(tmp_path)
    assert (tmp_path / ".mcp.json").read_text() == "{nope"


def test_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--root", str(tmp_path), "install", "--project"])
    assert "added deskc to" in capsys.readouterr().out
    main(["--root", str(tmp_path), "install", "--project"])
    assert "already in" in capsys.readouterr().out


def fake_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_code: int) -> Path:
    """A ``claude`` command on PATH that records its arguments."""
    calls = tmp_path / "calls"
    command = tmp_path / "bin" / "claude"
    command.parent.mkdir()
    command.write_text(f'#!/bin/sh\necho "$@" >> {calls}\necho broken >&2\nexit {exit_code}\n')
    command.chmod(0o755)
    monkeypatch.setenv("PATH", str(command.parent))
    return calls


@pytest.mark.skipif(sys.platform == "win32", reason="the fake command is a shell script")
def test_install_is_for_the_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = fake_claude(tmp_path, monkeypatch, 0)
    main(["--root", str(tmp_path), "install"])
    assert calls.read_text().splitlines() == [
        "mcp remove --scope user deskc",
        "mcp add --scope user deskc -- uvx deskc@latest mcp",
    ]
    assert "for all your projects" in capsys.readouterr().out
    assert not (tmp_path / ".mcp.json").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="the fake command is a shell script")
def test_a_failing_claude_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_claude(tmp_path, monkeypatch, 1)
    with pytest.raises(SystemExit):
        main(["--root", str(tmp_path), "install"])
    assert "claude mcp add failed: broken" in capsys.readouterr().err


def test_without_claude_it_says_what_to_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(SystemExit):
        main(["--root", str(tmp_path), "install"])
    assert "--project" in capsys.readouterr().err


def test_the_project_files_that_list_deskc_are_found(tmp_path: Path) -> None:
    inner = tmp_path / "a" / "b"
    inner.mkdir(parents=True)
    install(tmp_path)
    (tmp_path / "a" / ".mcp.json").write_text("{nope")
    assert project_files(inner)[0] == tmp_path.resolve() / ".mcp.json"


def test_refuses_the_home_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    with pytest.raises(ValueError, match="home folder"):
        install(tmp_path)
    assert not (tmp_path / ".mcp.json").exists()


def test_version_flag_prints_the_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.startswith("deskc 0.")
