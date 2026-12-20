"""The repository's ``deskc.toml``: folders of documents that deskc reads in place.

```toml
[[space]]
name = "decisions"    # the heading in the list; lowercase letters, digits and dashes
path = "docs/adr"     # a folder of the repository
include = "*.md"      # which files: *.md, *.ipynb, *.pdf, *.csv, *.tsv, *.xlsx, *.jsonl or *.ndjson; "**/*.md" reads the folders below
order = "name"        # "name" or "updated"
```

A file of a space is shown and searched, and a person can comment on it. Markdown, Jupyter
notebooks (``.ipynb``), PDF files, and tables (``.csv``, ``.tsv``, ``.xlsx``, ``.jsonl``, ``.ndjson``) are read. The agent cannot change
it. The file holds no command: ``on_event`` stays in the user's own file, because a cloned
repository must not run anything on this computer. Any mistake refuses the whole file.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Any, cast

from deskc.kinds import SPACE_SUFFIXES, space_limit
from deskc.lint import parse_levels

CONFIG_FILE = "deskc.toml"
MAX_SPACES = 20
MAX_FILES = 500  # per space
LOOKED_AT = 5000  # files a pattern may name before the count is cut, so ** cannot hang the hub
ORDERS = ("name", "updated")
SPACE_KEYS = ("name", "path", "include", "order")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
DRIVE = re.compile(r"^[A-Za-z]:")


class ConfigError(ValueError):
    """``deskc.toml`` is not valid. The message says what to change."""


@dataclass(frozen=True)
class Space:
    """A folder of documents, and how to list them."""

    name: str
    path: str
    include: str = "*.md"
    order: str = "name"


@dataclass(frozen=True)
class Outside:
    """A file of the repository shown as a document: its id, its space and where it is."""

    id: str
    space: str
    path: Path


def _relative(kind: str, value: object) -> str:
    """Return ``value`` if it is a relative path inside the repository. Raise otherwise."""
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{kind} must be a non-empty text")
    if (
        value.startswith(("/", "~"))
        or "\\" in value
        or DRIVE.match(value)
        or ".." in PurePosixPath(value).parts
    ):
        raise ConfigError(
            f"{kind} {value!r} must be a path inside the repository, such as docs/adr"
        )
    return value


def _space(raw: object, index: int) -> Space:
    if not isinstance(raw, dict):
        raise ConfigError(f"space {index} must be a table")
    table = cast("dict[str, Any]", raw)
    for key in table:
        if key not in SPACE_KEYS:
            raise ConfigError(
                f"space {index}: {key!r} is not a setting. Use {', '.join(SPACE_KEYS)}"
            )
    name = table.get("name")
    if not isinstance(name, str) or not NAME.match(name):
        raise ConfigError(f"space {index}: name must be lowercase letters, digits and dashes")
    folder = _relative(f"space {name}: path", table.get("path"))
    include = _relative(f"space {name}: include", table.get("include", "*.md"))
    if not include.endswith(SPACE_SUFFIXES):
        raise ConfigError(f"space {name}: include must end in {', '.join(SPACE_SUFFIXES)}")
    order = table.get("order", "name")
    if order not in ORDERS:
        raise ConfigError(f"space {name}: order is {' or '.join(ORDERS)}")
    if PurePosixPath(folder).parts[:1] == ("product",):
        raise ConfigError(f"space {name}: product/ is read already. Point at another folder")
    return Space(name, folder, include, order)


def parse_config(text: str) -> tuple[Space, ...]:
    """The spaces in the text of a ``deskc.toml``. Raise ``ConfigError`` on any mistake."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{CONFIG_FILE} is not valid TOML: {exc}") from exc
    for key in raw:
        if key == "on_event":
            raise ConfigError(
                "on_event cannot be set in a repository. Put it in ~/.config/deskc/config.yaml"
            )
        if key == "lint":
            try:
                parse_levels(raw["lint"])
            except ValueError as exc:
                raise ConfigError(str(exc)) from exc
        elif key != "space":
            raise ConfigError(f"{key!r} is not a setting of {CONFIG_FILE}. Use [[space]] or [lint]")
    tables: object = raw.get("space", [])
    if not isinstance(tables, list):
        raise ConfigError("space must be written [[space]]")
    tables = cast("list[object]", tables)
    if len(tables) > MAX_SPACES:
        raise ConfigError(f"at most {MAX_SPACES} spaces")
    spaces = tuple(_space(t, i) for i, t in enumerate(tables, 1))
    names = [s.name for s in spaces]
    if len(set(names)) != len(names):
        raise ConfigError("two spaces have the same name")
    return spaces


def load_config(root: Path) -> tuple[Space, ...]:
    """The spaces of the repository at ``root``. None if there is no ``deskc.toml``."""
    path = root / CONFIG_FILE
    if not path.is_file():
        return ()
    try:
        return parse_config(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {CONFIG_FILE}: {exc}") from exc


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0  # gone since it was listed: whoever reads it leaves it out


def _id(space: Space, below: PurePosixPath, taken: set[str]) -> str:
    """The document id of a file: its space and path as a name, with a hash if it is not free."""
    words = re.sub(r"[^a-z0-9]+", "-", f"{space.name}/{below.with_suffix('')}".lower()).strip("-")
    words = words[:63].strip("-") or space.name
    if words not in taken:
        return words
    tag = hashlib.sha256(f"{space.name}/{below}".encode()).hexdigest()[:6]
    return f"{words[:56].rstrip('-')}-{tag}"


def _linked(root: Path, path: Path) -> bool:
    """Whether ``path``, or a folder above it inside ``root``, is a symlink."""
    below = path.relative_to(root)
    return any((root / p).is_symlink() for p in (below, *below.parents) if p != Path())


def _inside(root: Path, real_root: Path, path: Path) -> bool:
    """Whether ``path`` is a regular file of the repository, with no symlink on the way."""
    try:
        return (
            path.is_file()
            and not _linked(root, path)
            and path.resolve() == real_root / path.relative_to(root)
            and path.stat().st_size <= space_limit(path.suffix)
        )
    except (OSError, ValueError):
        return False


def scan(root: Path, spaces: tuple[Space, ...], taken: set[str]) -> list[Outside]:
    """Every file of the spaces, in the order of the file. ``taken`` are ids already in use.

    A symlink, a dot folder, a file over its limit (2 MB for markdown, 5 MB for a notebook or a table,
    50 MB for a PDF) and anything past 500 files in a space is left out. A folder that is missing makes an empty space.
    """
    real_root = root.resolve()
    used = set(taken)
    found: list[Outside] = []
    for space in spaces:
        folder = root / space.path
        if not folder.is_dir() or _linked(root, folder):
            continue
        files = [
            p
            for p in islice(folder.glob(space.include), LOOKED_AT)
            if not any(part.startswith(".") for part in p.relative_to(folder).parts)
            and _inside(root, real_root, p)
        ]
        if space.order == "updated":
            files.sort(key=_mtime, reverse=True)
        else:
            files.sort()
        for path in files[:MAX_FILES]:
            below = PurePosixPath(*path.relative_to(folder).parts)
            ident = _id(space, below, used)
            used.add(ident)
            found.append(Outside(ident, space.name, path))
    return found


def listing(root: Path, taken: set[str]) -> tuple[str | None, list[Outside]]:
    """The mistake in ``deskc.toml`` (or None) and the files it names, none on a mistake."""
    try:
        return None, scan(root, load_config(root), taken)
    except ConfigError as exc:
        return str(exc), []
