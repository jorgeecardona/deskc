"""Folders of documents that the repository holds, found by looking at its files (DK-24).

Inside a git repository the file list is ``git ls-files --cached --others --exclude-standard``,
so ``.gitignore`` is respected. Anywhere else the folders are walked with an ignore list.
The result is cached for ``TTL`` seconds, so the board refresh never waits for a scan.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from deskc.kinds import SPACE_SUFFIXES

SKIP_NAMES = frozenset(
    {
        "node_modules",
        ".venv",
        "venv",
        ".git",
        "dist",
        "build",
        "site-packages",
        "__pycache__",
        "target",
        "vendor",
    }
)
MAX_DEPTH = 6  # folders below the root that the walk enters
MAX_SEEN = 20_000  # files looked at before the scan stops
TTL = 30.0  # seconds a scan is kept
GIT_SECONDS = 10
GIT = "git"
LS_FILES = ("ls-files", "--cached", "--others", "--exclude-standard", "-z")
KEYS = ("enabled", "ignore")
NAME_CHARS = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class Discover:
    """The ``[discover]`` table of ``deskc.toml``."""

    enabled: bool = True
    ignore: tuple[str, ...] = ()


@dataclass(frozen=True)
class Folder:
    """A folder of the repository that holds documents, and what kinds."""

    path: str  # relative to the repository root, with ``/``
    include: tuple[str, ...]  # one ``*.ext`` for each kind of file in it, sorted
    count: int  # documents directly in it


def parse_discover(raw: object) -> Discover:
    """The ``[discover]`` table. Raise ``ValueError`` on an unknown key or a wrong value."""
    if not isinstance(raw, dict):
        raise ValueError("discover must be a table: write [discover]")  # noqa: TRY004 (config errors are ValueError)
    table: dict[str, object] = dict(raw)  # pyright: ignore[reportUnknownArgumentType]
    for key in table:
        if key not in KEYS:
            raise ValueError(f"discover: {key!r} is not a setting. Use {', '.join(KEYS)}")
    enabled = table.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("discover: enabled is true or false")  # noqa: TRY004 (config errors are ValueError)
    listed = table.get("ignore", [])
    if not isinstance(listed, list) or not all(isinstance(i, str) for i in listed):  # pyright: ignore[reportUnknownVariableType]
        raise ValueError('discover: ignore is a list of folders, such as ["docs/trees"]')
    ignore: list[str] = []
    for item in listed:  # pyright: ignore[reportUnknownVariableType]
        text = str(item).strip().strip("/")  # pyright: ignore[reportUnknownArgumentType]
        parts = PurePosixPath(text).parts
        if (
            not text
            or text.startswith(("~", "\\"))
            or "\\" in text
            or ".." in parts
            or PurePosixPath(text).is_absolute()
        ):
            raise ValueError(f"discover: ignore {item!r} must be a folder inside the repository")
        ignore.append(str(PurePosixPath(*parts)))
    return Discover(enabled, tuple(ignore))


def folder_name(path: str) -> str:
    """The name of a space for a folder: the path with dashes, such as ``docs-adr``. May be empty."""
    return NAME_CHARS.sub("-", path.lower()).strip("-")[:63].strip("-")


def _ignored(folder: str, ignore: tuple[str, ...]) -> bool:
    return any(folder == i or folder.startswith(f"{i}/") for i in ignore)


def _git_env() -> dict[str, str]:
    """The environment without ``GIT_*`` variables, so a git hook cannot point git elsewhere."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git_files(root: Path) -> list[str] | None:
    """The files git lists in ``root``, or None when it is not a git repository."""
    try:
        done = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
            [GIT, "-C", str(root), *LS_FILES],
            capture_output=True,
            cwd=root,
            env=_git_env(),
            timeout=GIT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    names = done.stdout.decode("utf-8", errors="replace").split("\0")
    return [n for n in names[:MAX_SEEN] if n]


def _walk_files(root: Path) -> list[str]:
    """The files under ``root``, skipping noise folders, hidden folders and symlinks."""
    found: list[str] = []
    pending = deque([(root, 0)])  # nearest folders first, so a cut loses the deepest ones
    while pending and len(found) < MAX_SEEN:
        folder, depth = pending.popleft()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    if depth < MAX_DEPTH and entry.name not in SKIP_NAMES and entry.name[0] != ".":
                        pending.append((Path(entry.path), depth + 1))
                elif entry.is_file() and len(found) < MAX_SEEN:
                    found.append(str(PurePosixPath(*Path(entry.path).relative_to(root).parts)))
            except OSError:
                continue
    return found


def _folders(root: Path, ignore: tuple[str, ...]) -> tuple[Folder, ...]:
    files = _git_files(root)
    if files is None:
        files = _walk_files(root)
    kinds: dict[str, Counter[str]] = {}
    for name in files:
        path = PurePosixPath(name)
        parent = path.parent
        if str(parent) == "." or parent.parts[0] == "product":
            continue
        if any(p.startswith(".") for p in parent.parts):
            continue
        suffix = path.suffix
        if suffix not in SPACE_SUFFIXES:
            continue
        folder = str(parent)
        if _ignored(folder, ignore):
            continue
        kinds.setdefault(folder, Counter())[suffix] += 1
    return tuple(
        Folder(f, tuple(f"*{s}" for s in sorted(c)), sum(c.values()))
        for f, c in sorted(kinds.items())
    )


_cache: dict[tuple[str, tuple[str, ...]], tuple[float, tuple[Folder, ...]]] = {}
_lock = threading.Lock()


def folders(root: Path, ignore: tuple[str, ...] = (), *, fresh: bool = False) -> tuple[Folder, ...]:
    """The folders of ``root`` that hold documents, by path.

    The answer is kept for ``TTL`` seconds. ``fresh`` scans again now. A folder with one
    document is listed too: the caller decides how many it takes to count as found.
    """
    key = (str(root), ignore)
    with _lock:
        hit = _cache.get(key)
        if hit and not fresh and time.monotonic() - hit[0] < TTL:
            return hit[1]
        result = _folders(root, ignore)
        _cache[key] = (time.monotonic(), result)
        return result


def forget(root: Path) -> None:
    """Drop what was scanned for ``root``, so the next call looks again."""
    with _lock:
        for key in [k for k in _cache if k[0] == str(root)]:
            del _cache[key]
