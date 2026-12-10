"""Find the root of a project and give it a stable name on the hub.

The hub keeps a registry in ``projects.json`` (name to root). A name never changes once given, so
``<name>.localhost`` keeps working.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from deskc.store import Project

MAX_NAME = 63


def find_root(start: Path) -> Path:
    """Return the project root for ``start``.

    It is the nearest folder above ``start`` (or ``start`` itself) that holds ``deskc.toml``,
    else ``product/``. If there is none, the nearest one that holds ``.git``. If there is none, ``start``.
    """
    here = start.resolve()
    for marker in ("deskc.toml", "product", ".git"):
        for folder in (here, *here.parents):
            if (folder / marker).exists():
                return folder
    return here


def slugify(text: str) -> str:
    """Return ``text`` as a host label: lowercase letters, digits and dashes, at most 63."""
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:MAX_NAME].strip("-")
    return slug or "project"


class Registry:
    """The projects the hub serves. The hub is the only writer of its file."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._roots: dict[str, Path] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self._path.read_text())
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            self._roots = {str(k): Path(str(v)) for k, v in raw.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: str(v) for k, v in sorted(self._roots.items())}, indent=2))
        tmp.replace(self._path)

    def projects(self) -> list[Project]:
        """Every registered project, by name."""
        with self._lock:
            return [Project(n, r) for n, r in sorted(self._roots.items())]

    def get(self, name: str) -> Project | None:
        """The project called ``name``, or None."""
        with self._lock:
            root = self._roots.get(name)
        return Project(name, root) if root is not None else None

    def register(self, root: Path) -> Project:
        """Return the project for ``root``, adding it if it is new.

        The name is the folder name. When another folder has it, the name is ``parent-name``,
        then that with ``-2``, ``-3`` and so on.
        """
        root = root.resolve()
        with self._lock:
            for name, known in self._roots.items():
                if known == root:
                    return Project(name, known)
            name = self._free_name(root)
            self._roots[name] = root
            self._save()
            return Project(name, root)

    def _free_name(self, root: Path) -> str:
        first = slugify(root.name)
        if first not in self._roots:
            return first
        second = slugify(f"{root.parent.name}-{root.name}")
        if second not in self._roots:
            return second
        n = 2
        while f"{second}-{n}" in self._roots:
            n += 1
        return f"{second}-{n}"

    def prune(self) -> list[str]:
        """Drop every project whose folder is gone or that has no design and no document.

        Returns the names it dropped. The files of a project are never touched.
        """
        with self._lock:
            gone = sorted(
                name
                for name, root in self._roots.items()
                if not root.is_dir() or not Project(name, root).has_content()
            )
            for name in gone:
                del self._roots[name]
            if gone:
                self._save()
            return gone

    def forget(self, name: str) -> bool:
        """Remove a project from the list. Its files stay. Returns whether it was there."""
        with self._lock:
            if name not in self._roots:
                return False
            del self._roots[name]
            self._save()
            return True
