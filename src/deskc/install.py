"""Add the ``deskc`` MCP server to a project's ``.mcp.json``."""

from __future__ import annotations

import json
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


def install(folder: Path) -> tuple[Path, bool]:
    """Write ``deskc`` into ``folder/.mcp.json``.

    Returns the file and whether it changed. Raises ``ValueError`` when the file is not a JSON
    object, so a broken file is never overwritten.
    """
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
