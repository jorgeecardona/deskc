"""The repository's ``deskc.toml``: folders of documents that deskc reads in place.

```toml
[[space]]
name = "decisions"    # the heading in the list; lowercase letters, digits and dashes
path = "docs/adr"     # a folder of the repository
include = "*.md"      # which files: *.md, *.ipynb, *.pdf, *.csv, *.tsv, *.xlsx, *.jsonl or *.ndjson; "**/*.md" reads the folders below. A list such as ["*.md", "*.csv"] reads several kinds
order = "name"        # "name" or "updated"
look = "declarations" # optional: draw each declaration of the markdown files as a card
recent = false        # optional: leave the files of this space out of "Recent" in the list

[discover]
enabled = true        # false stops the search for folders of documents
ignore = ["docs/trees"]   # folders the search leaves out
```

Without a ``[[space]]`` for a folder, deskc finds folders that hold at least 2 documents and shows
them as spaces named by the path (``docs/adr`` is ``docs-adr``). A space of the file always wins.

A file of a space is shown and searched, and a person can comment on it. Markdown, Jupyter
notebooks (``.ipynb``), PDF files, and tables (``.csv``, ``.tsv``, ``.xlsx``, ``.jsonl``, ``.ndjson``) are read. The agent cannot change
it. The file holds no command: ``on_event`` stays in the user's own file, because a cloned
repository must not run anything on this computer. Any mistake refuses the whole file.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import tomllib
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Any, cast

from deskc import discover
from deskc.discover import Discover
from deskc.kinds import SPACE_SUFFIXES, space_limit
from deskc.lint import parse_levels

CONFIG_FILE = "deskc.toml"
MAX_SPACES = 20
MAX_FILES = 500  # per space
LOOKED_AT = 5000  # files a pattern may name before the count is cut, so ** cannot hang the hub
MIN_FOUND = 2  # documents a folder needs to be found
ORDERS = ("name", "updated")
SPACE_KEYS = ("name", "path", "include", "order", "look", "recent")
DECLARATIONS = "declarations"  # the one value of ``look`` (DK-27)
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
DRIVE = re.compile(r"^[A-Za-z]:")


class ConfigError(ValueError):
    """``deskc.toml`` is not valid. The message says what to change."""


@dataclass(frozen=True)
class Space:
    """A folder of documents, and how to list them."""

    name: str
    path: str
    include: tuple[str, ...] = ("*.md",)
    order: str = "name"
    look: str = ""  # "" is the plain page
    recent: bool = True  # False leaves its files out of "Recent" in the list


@dataclass(frozen=True)
class Outside:
    """A file of the repository shown as a document: its id, its space and where it is."""

    id: str
    space: str
    path: Path
    look: str = ""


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


def _recent(name: str, table: dict[str, Any]) -> bool:
    """Whether the files of a space show in "Recent". Raise ``ConfigError`` if not true or false."""
    recent = table.get("recent", True)
    if not isinstance(recent, bool):
        raise ConfigError(f"space {name}: recent is true or false")
    return recent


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
    wanted = table.get("include", "*.md")
    patterns = cast("list[object]", wanted) if isinstance(wanted, list) else [wanted]
    if not patterns:
        raise ConfigError(f"space {name}: include is empty")
    include = tuple(_relative(f"space {name}: include", p) for p in patterns)
    if not all(p.endswith(SPACE_SUFFIXES) for p in include):
        raise ConfigError(f"space {name}: include must end in {', '.join(SPACE_SUFFIXES)}")
    order = table.get("order", "name")
    if order not in ORDERS:
        raise ConfigError(f"space {name}: order is {' or '.join(ORDERS)}")
    if PurePosixPath(folder).parts[:1] == ("product",):
        raise ConfigError(f"space {name}: product/ is read already. Point at another folder")
    look = table.get("look", "")
    if "look" in table and look != DECLARATIONS:
        raise ConfigError(
            f'space {name}: look {look!r} is not known. Write look = "{DECLARATIONS}" or remove it'
        )
    return Space(name, folder, include, order, look, _recent(name, table))


def _unknown_key(key: str) -> str:
    if key == "on_event":
        return "on_event cannot be set in a repository. Put it in ~/.config/deskc/config.yaml"
    if key == "anthropic_api_key_file":
        return (
            "anthropic_api_key_file cannot be set in a repository. "
            "Put it in ~/.config/deskc/config.toml"
        )
    if key == "model":
        return (
            "model cannot be set in a repository: a cloned repository must not choose what "
            "model a tool pays for. Put it in ~/.config/deskc/config.toml"
        )
    if key == "env":
        return (
            "env cannot be set in a repository: keys and tokens go in "
            "~/.config/deskc/env.toml, never in a repo file"
        )
    return f"{key!r} is not a setting of {CONFIG_FILE}. Use [[space]], [lint] or [discover]"


@dataclass(frozen=True)
class Settings:
    """What a ``deskc.toml`` says: its spaces and its ``[discover]`` table."""

    spaces: tuple[Space, ...] = ()
    discover: Discover = field(default_factory=Discover)


def _refuse_user_settings(settings: object) -> None:
    """Raise ``ConfigError`` if a ``[settings]`` table holds a setting that is the user's own."""
    if isinstance(settings, dict):
        for name in ("anthropic_api_key_file", "env", "model"):
            if name in settings:
                raise ConfigError(_unknown_key(name))


def parse_settings(text: str) -> Settings:
    """The settings in the text of a ``deskc.toml``. Raise ``ConfigError`` on any mistake."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{CONFIG_FILE} is not valid TOML: {exc}") from exc
    settings: object = raw.get("settings")
    _refuse_user_settings(settings)
    for key in raw:
        if key not in ("space", "lint", "discover"):
            raise ConfigError(_unknown_key(key))
    try:
        if "lint" in raw:
            parse_levels(raw["lint"])
        found = discover.parse_discover(raw["discover"]) if "discover" in raw else Discover()
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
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
    return Settings(spaces, found)


def parse_config(text: str) -> tuple[Space, ...]:
    """The spaces in the text of a ``deskc.toml``. Raise ``ConfigError`` on any mistake."""
    return parse_settings(text).spaces


def load_settings(root: Path) -> Settings:
    """The settings of the repository at ``root``. The defaults if there is no ``deskc.toml``."""
    path = root / CONFIG_FILE
    if not path.is_file():
        return Settings()
    try:
        return parse_settings(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {CONFIG_FILE}: {exc}") from exc


def load_config(root: Path) -> tuple[Space, ...]:
    """The spaces written in the ``deskc.toml`` of ``root``. None if there is no file."""
    return load_settings(root).spaces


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


_Stamp = tuple[str, int, int]  # path, modification time in ns, size
MISSING = (0, -1)
RACY_SECONDS = 0.1  # a change this young may share its timestamp with the next one: not cached
MAX_CACHED = 32
MAX_DIRS = 5000  # folders a cached scan watches
_remembered: dict[object, tuple[tuple[_Stamp, ...], tuple[_Stamp, ...], list[Outside]]] = {}
_remembered_lock = threading.Lock()


def _stat_stamp(path: Path) -> _Stamp:
    try:
        at = path.stat()
    except OSError:
        return (str(path), *MISSING)
    return (str(path), at.st_mtime_ns, at.st_size)


def _folder_stamps(root: Path, folder: Path) -> tuple[_Stamp, ...] | None:
    """The stamp of ``folder``, of each folder below it, and of each folder from ``root`` down.

    A file added, removed or renamed changes the stamp of its folder. None when there are too many.
    """
    stamps = [_stat_stamp(root / p) for p in reversed(folder.relative_to(root).parents)]
    pending = [folder]
    while pending:
        if len(stamps) > MAX_DIRS:
            return None
        here = pending.pop()
        stamps.append(_stat_stamp(here))
        try:
            with os.scandir(here) as entries:
                pending += [
                    Path(e.path)
                    for e in entries
                    if e.name[0] != "." and e.is_dir(follow_symlinks=False)
                ]
        except OSError:
            continue
    return tuple(stamps)


def _unchanged(stamps: tuple[_Stamp, ...]) -> bool:
    return all(_stat_stamp(Path(s[0])) == s for s in stamps)


def _young(stamps: tuple[_Stamp, ...]) -> bool:
    newest = max((s[1] for s in stamps), default=0)
    return time.time_ns() - newest < RACY_SECONDS * 1e9


def scan(root: Path, spaces: tuple[Space, ...], taken: set[str]) -> list[Outside]:
    """Every file of the spaces, in the order of the file. ``taken`` are ids already in use.

    A symlink, a dot folder, a file over its limit (2 MB for markdown, 5 MB for a notebook or a table,
    50 MB for a PDF) and anything past 500 files in a space is left out. A folder that is missing makes an empty space.

    The answer is kept while no folder of a space and no file in it has a new timestamp or size.
    A call on an unchanged repository costs one ``stat`` per file and folder, and a changed,
    added or removed file is seen on the next call.
    """
    key = (str(root), spaces, frozenset(taken))
    with _remembered_lock:
        hit = _remembered.get(key)
    if hit and _unchanged(hit[0]) and _unchanged(hit[1]):
        return list(hit[2])
    folders: list[_Stamp] = []
    for space in spaces:
        below = _folder_stamps(root, root / space.path)
        if below is None:
            return scan_uncached(root, spaces, taken)  # too many folders to watch
        folders += below
    found = scan_uncached(root, spaces, taken)
    files = [_stat_stamp(o.path) for o in found]
    if not _young(tuple(folders + files)):
        with _remembered_lock:
            if len(_remembered) >= MAX_CACHED:
                _remembered.pop(next(iter(_remembered)))
            _remembered[key] = (tuple(folders), tuple(files), found)
    return list(found)


def scan_uncached(root: Path, spaces: tuple[Space, ...], taken: set[str]) -> list[Outside]:
    """``scan`` without the memory."""
    real_root = root.resolve()
    used = set(taken)
    found: list[Outside] = []
    for space in spaces:
        folder = root / space.path
        if not folder.is_dir() or _linked(root, folder):
            continue
        names = {
            p
            for pattern in space.include
            for p in islice(folder.glob(pattern), LOOKED_AT)
            if not any(part.startswith(".") for part in p.relative_to(folder).parts)
            and _inside(root, real_root, p)
        }
        files = list(names)
        if space.order == "updated":
            files.sort(key=_mtime, reverse=True)
        else:
            files.sort()
        for path in files[:MAX_FILES]:
            below = PurePosixPath(*path.relative_to(folder).parts)
            ident = _id(space, below, used)
            used.add(ident)
            found.append(Outside(ident, space.name, path, space.look))
    return found


@dataclass(frozen=True)
class Layout:
    """The spaces of a repository: those of ``deskc.toml`` and the folders found by themselves."""

    spaces: tuple[Space, ...]  # the written ones first, then the found ones by path
    found: tuple[Space, ...]  # the found ones only
    suggest: tuple[str, ...]  # folders with one document: not found, but worth a click
    discover: Discover


def layout(root: Path, *, fresh: bool = False) -> Layout:
    """The spaces of ``root``. Raise ``ConfigError`` when ``deskc.toml`` is wrong.

    A found space is a folder of at least ``MIN_FOUND`` documents. It is left out when a written
    space has its path or its name, when ``[discover]`` hides it, and when the list is full:
    ``MAX_SPACES`` in all, the written spaces first, then the found ones with most files.
    """
    settings = load_settings(root)
    written = settings.spaces
    if not settings.discover.enabled:
        return Layout(written, (), (), settings.discover)
    folders = discover.folders(root, settings.discover.ignore, fresh=fresh)
    taken_paths = {str(PurePosixPath(s.path)) for s in written}
    taken_names = {s.name for s in written}
    deep = [s.path for s in written if any("**" in p for p in s.include)]  # reads the folders below
    candidates: list[tuple[int, Space]] = []
    suggest: list[str] = []
    for f in folders:
        if f.path in taken_paths or any(f.path.startswith(f"{d}/") for d in deep):
            continue
        name = discover.folder_name(f.path)
        if f.count < MIN_FOUND:
            suggest.append(f.path)
        elif name and name not in taken_names:
            candidates.append((f.count, Space(name, f.path, f.include)))
            taken_names.add(name)  # two folders can make the same name: the first path keeps it
    room = max(MAX_SPACES - len(written), 0)
    best = sorted(candidates, key=lambda c: (-c[0], c[1].path))[:room]
    found = tuple(sorted((space for _, space in best), key=lambda s: s.path))
    return Layout((*written, *found), found, tuple(suggest), settings.discover)


def listing(root: Path, taken: set[str]) -> tuple[str | None, list[Outside]]:
    """The mistake in ``deskc.toml`` (or None) and the files it names, none on a mistake."""
    try:
        return None, scan(root, layout(root).spaces, taken)
    except ConfigError as exc:
        return str(exc), []
