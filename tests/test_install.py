"""``deskc install`` adds the server to ``.mcp.json`` and keeps what is already there."""

import json
from pathlib import Path

import pytest

from deskc.cli import main
from deskc.install import SERVER, install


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
    main(["--root", str(tmp_path), "install"])
    assert "added deskc to" in capsys.readouterr().out
    main(["--root", str(tmp_path), "install"])
    assert "already in" in capsys.readouterr().out


def test_version_flag_prints_the_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.startswith("deskc 0.")
