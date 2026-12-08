"""Add the ``deskc`` MCP server to Claude Code, for the user or in a project's ``.mcp.json``.

Claude Code asks the person before it starts a server listed in a ``.mcp.json`` file. It does not
ask for one set up for the user.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

# ``@latest`` makes uvx check for a newer deskc at each start. Without it uvx keeps the first
# version it cached, and an agent keeps running old code.
SERVER: dict[str, Any] = {"command": "uvx", "args": ["deskc@latest", "mcp"]}


def merged(existing: dict[str, Any]) -> dict[str, Any]:
    """Return ``existing`` with the ``deskc`` server added. Other servers are kept."""
    servers = dict(existing.get("mcpServers", {}))
    servers["deskc"] = SERVER
    return {**existing, "mcpServers": servers}


def install_user() -> None:
    """Add ``deskc`` for the user, with the ``claude`` command: every project, no question.

    An earlier user entry is replaced. Raises ``ValueError`` when ``claude`` is not there or fails.
    """
    claude = shutil.which("claude")
    if claude is None:
        msg = "the claude command was not found. Use: deskc install --project"
        raise ValueError(msg)
    scope = ["--scope", "user", "deskc"]
    # Fails when there is no entry yet, which is fine.
    subprocess.run([claude, "mcp", "remove", *scope], capture_output=True, check=False)  # noqa: S603
    add = [claude, "mcp", "add", *scope, "--", SERVER["command"], *SERVER["args"]]
    done = subprocess.run(add, capture_output=True, text=True, check=False)  # noqa: S603 (no input)
    if done.returncode:
        msg = f"claude mcp add failed: {(done.stderr or done.stdout).strip()}"
        raise ValueError(msg)


def project_files(folder: Path) -> list[Path]:
    """The ``.mcp.json`` files at or above ``folder`` that list ``deskc``.

    Claude Code uses such an entry instead of the user one, and asks about it.
    """
    found: list[Path] = []
    for here in (folder.resolve(), *folder.resolve().parents):
        path = here / ".mcp.json"
        try:
            servers: Any = json.loads(path.read_text()).get("mcpServers", {})
        except (OSError, ValueError, AttributeError):
            continue
        if "deskc" in servers:
            found.append(path)
    return found


def install(folder: Path) -> tuple[Path, bool]:
    """Write ``deskc`` into ``folder/.mcp.json``.

    Returns the file and whether it changed. Raises ``ValueError`` when the file is not a JSON
    object, so a broken file is never overwritten.
    """
    if folder.resolve() == Path.home().resolve():
        msg = (
            "a .mcp.json in your home folder applies to every folder under it, and Claude Code "
            "asks about it at each start. Use: deskc install"
        )
        raise ValueError(msg)
    path = folder / ".mcp.json"
    existing: dict[str, Any] = {}
    if path.exists():
        try:
            loaded: Any = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            msg = f"{path} is not valid JSON: {exc}"
            raise ValueError(msg) from exc
        if not isinstance(loaded, dict):
            msg = f"{path} is not a JSON object"
            raise ValueError(msg)
        existing = cast("dict[str, Any]", loaded)
    result = merged(existing)
    if result == existing:
        return path, False
    path.write_text(json.dumps(result, indent=2) + "\n")
    return path, True
