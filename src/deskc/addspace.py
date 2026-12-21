"""Add a folder to ``deskc.toml`` as a ``[[space]]`` (DK-24).

The block is appended to the text of the file. What is there, comments included, stays as it is.
A file that is not valid TOML is refused and left alone.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path, PurePosixPath

from deskc import discover
from deskc.kinds import SPACE_SUFFIXES
from deskc.spaces import (
    CONFIG_FILE,
    MAX_SPACES,
    NAME,
    ConfigError,
    Space,
    _relative,  # pyright: ignore[reportPrivateUsage]
    parse_settings,
)
from deskc.store import write_atomic

_lock = threading.Lock()


def _block(space: Space) -> str:
    include = [json.dumps(p) for p in space.include]
    shown = include[0] if len(include) == 1 else f"[{', '.join(include)}]"
    return (
        f"[[space]]\nname = {json.dumps(space.name)}\npath = {json.dumps(space.path)}\n"
        f"include = {shown}\n"
    )


def _documents(folder: Path) -> tuple[str, ...]:
    """One ``*.ext`` for each supported kind of file directly in ``folder``, sorted."""
    kinds = {
        p.suffix
        for p in folder.iterdir()
        if p.suffix in SPACE_SUFFIXES and p.is_file() and not p.is_symlink()
    }
    return tuple(f"*{s}" for s in sorted(kinds))


def _folder_inside(root: Path, path: str) -> str:
    """The clean relative path of a folder of the repository. Raise ``ConfigError`` otherwise."""
    clean = _relative("path", path).strip().strip("/")
    parts = PurePosixPath(clean).parts
    if not parts or parts == (".",):
        raise ConfigError("path is the repository root. Name a folder, such as docs/adr")
    if parts[0] == "product":
        raise ConfigError("product/ is read already. Point at another folder")
    clean = str(PurePosixPath(*parts))
    if any((root / PurePosixPath(*parts[: i + 1])).is_symlink() for i in range(len(parts))):
        raise ConfigError(f"{clean} goes through a symlink")
    folder = root / clean
    if not folder.is_dir():
        raise ConfigError(f"{clean} is not a folder of the repository")
    if not folder.resolve().is_relative_to(root.resolve()):
        raise ConfigError(f"{clean} is outside the repository")
    return clean


def add_space(
    root: Path, path: str, name: str | None = None, include: list[str] | None = None
) -> Space:
    """Append a ``[[space]]`` for the folder ``path`` to ``root/deskc.toml`` and return it.

    The file is created when it is missing. Raise ``ConfigError`` when the path is not a folder
    of the repository, holds no document, is ``product/`` or the root, when the name or the
    folder is already a space, or when ``deskc.toml`` is not valid TOML.
    """
    clean = _folder_inside(root, path)
    folder = root / clean
    patterns = tuple(include) if include else _documents(folder)
    if not patterns:
        raise ConfigError(f"{clean} holds no document (md, ipynb, pdf, csv, tsv, xlsx, jsonl)")
    chosen = name or discover.folder_name(clean)
    if not NAME.match(chosen):
        raise ConfigError("name must be lowercase letters, digits and dashes")
    space = Space(chosen, clean, patterns)
    target = root / CONFIG_FILE
    with _lock:
        try:
            old = ""
            if target.is_file():
                # newline="" keeps the line endings of the file as they are
                with target.open(encoding="utf-8", newline="") as handle:
                    old = handle.read()
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError(f"cannot read {CONFIG_FILE}: {exc}") from exc
        written = parse_settings(old).spaces
        if len(written) >= MAX_SPACES:
            raise ConfigError(f"{CONFIG_FILE} already has {MAX_SPACES} spaces")
        if any(s.path == clean for s in written):
            raise ConfigError(f"{clean} is already a space")
        if any(s.name == chosen for s in written):
            raise ConfigError(f"a space is already named {chosen}")
        gap = ""
        if old.strip():
            gap = "\n" if old.endswith("\n") else "\n\n"
        text = f"{old}{gap}{_block(space)}"
        parse_settings(text)  # a block that would break the file is never written
        write_atomic(target, text)
    discover.forget(root)
    return space
