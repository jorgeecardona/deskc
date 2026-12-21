"""The component catalog: a project's running Storybook, shown on the board as design options.

deskc stays Python. It never runs Node and never installs anything. It reads the catalog's
``index.json`` over HTTP, and a story option is a frame that points at the catalog's own server.
The settings live in ``product/deskc.yaml``:

```yaml
catalog:
  url: http://localhost:6006
  dir: apps/website      # folder with the Storybook config, for the start command
  manager: pnpm          # only needed when the folder has no lockfile
```
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from urllib.error import URLError
from urllib.parse import quote, urlsplit
from urllib.request import urlopen

import yaml

from deskc import hub
from deskc.store import STORY_ID

CONFIG_FILE = "deskc.yaml"
LOOPBACK = ("localhost", "127.0.0.1", "::1")
FETCH_SECONDS = 3
# Lockfile name -> package manager. A folder with two of them is ambiguous.
LOCKFILES = {
    "pnpm-lock.yaml": "pnpm",
    "package-lock.json": "npm",
    "yarn.lock": "yarn",
    "bun.lock": "bun",
    "bun.lockb": "bun",
}
MANAGERS = ("npm", "pnpm", "yarn", "bun")
SKIP_DIRS = ("node_modules", ".git", ".venv", "dist", "build")
SEARCH_DEPTH = 3


@dataclass(frozen=True)
class CatalogConfig:
    """Where the project's catalog runs and how to start it."""

    url: str
    dir: str | None = None
    manager: str | None = None


@dataclass(frozen=True)
class Story:
    """One story of the catalog, as ``index.json`` lists it."""

    id: str
    title: str
    name: str
    import_path: str
    component_path: str | None = None


@dataclass(frozen=True)
class Runtime:
    """What deskc found for starting the catalog. It only reports: it never installs."""

    node: str | None
    manager: str | None
    candidates: tuple[str, ...]
    command: str | None
    problem: str | None


@dataclass(frozen=True)
class Status:
    """The answer to ``deskc catalog``: the settings, whether it runs, and how to start it."""

    config: CatalogConfig | None
    running: bool
    stories: int
    runtime: Runtime | None
    suggested_dir: str | None


def _mapping(value: object) -> dict[str, Any] | None:
    """``value`` as a dict with string keys, or None if it is not a dict."""
    return cast("dict[str, Any]", value) if isinstance(value, dict) else None


def config_path(root: Path) -> Path:
    """The settings file of a project."""
    return root / "product" / CONFIG_FILE


def check_url(url: str) -> str:
    """Return ``url`` without a trailing slash. Raise ``ValueError`` if it is not allowed.

    The address must be http on this computer, and not the hub's own port: a frame with
    ``allow-same-origin`` on the hub's origin could read the board.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or parts.hostname not in LOOPBACK:
        raise ValueError(f"catalog url must be http on localhost, 127.0.0.1 or [::1]: {url!r}")
    if parts.port == hub.port():
        raise ValueError(f"catalog url must not use the hub's port ({hub.port()}): {url!r}")
    if parts.query or parts.fragment or parts.path.strip("/"):
        raise ValueError(f"catalog url is the server address only, with no path: {url!r}")
    return f"{parts.scheme}://{parts.netloc}"


def load_config(root: Path) -> CatalogConfig | None:
    """The catalog settings of a project, or None if it has none."""
    try:
        top = _mapping(yaml.safe_load(config_path(root).read_text()))
    except FileNotFoundError:
        return None
    section = _mapping(top.get("catalog")) if top else None
    if section is None or "url" not in section:
        return None
    manager = section.get("manager")
    if manager is not None and manager not in MANAGERS:
        raise ValueError(f"catalog manager must be one of {', '.join(MANAGERS)}: {manager!r}")
    return CatalogConfig(check_url(str(section["url"])), section.get("dir"), manager)


def save_config(root: Path, config: CatalogConfig) -> None:
    """Write the catalog settings and keep every other key of the file."""
    path = config_path(root)
    try:
        raw = _mapping(yaml.safe_load(path.read_text())) or {}
    except FileNotFoundError:
        raw = {}
    section = {"url": check_url(config.url)}
    if config.dir:
        section["dir"] = config.dir
    if config.manager:
        section["manager"] = config.manager
    raw["catalog"] = section
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(raw, sort_keys=False))


def story_url(config: CatalogConfig, story_id: str) -> str:
    """The address of a frame that shows one story alone."""
    if not STORY_ID.match(story_id):
        raise ValueError(f"not a story id: {story_id!r}")
    return f"{config.url}/iframe.html?id={quote(story_id)}&viewMode=story"


def fetch_stories(config: CatalogConfig) -> list[Story]:
    """Every story of the running catalog. Raise ``ConnectionError`` if it does not answer."""
    try:
        with urlopen(f"{config.url}/index.json", timeout=FETCH_SECONDS) as resp:  # noqa: S310
            raw: Any = json.load(resp)
    except (URLError, OSError, ValueError) as exc:
        raise ConnectionError(f"the catalog at {config.url} does not answer: {exc}") from exc
    top = _mapping(raw)
    entries = _mapping(top.get("entries")) if top else None
    if entries is None:
        raise ConnectionError(f"{config.url}/index.json is not a Storybook index")
    found = [e for e in map(_mapping, entries.values()) if e and "id" in e]
    return [
        Story(
            e["id"],
            e.get("title", ""),
            e.get("name", ""),
            e.get("importPath", ""),
            e.get("componentPath"),
        )
        for e in found
        if e.get("type", "story") == "story"
    ]


def find_catalog_dir(root: Path) -> str | None:
    """The folder under ``root`` that holds a ``.storybook`` config, nearest to the root first."""
    found: list[Path] = []
    stack = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        if (folder / ".storybook").is_dir():
            found.append(folder)
            continue
        if depth >= SEARCH_DEPTH:
            continue
        try:
            children = [p for p in folder.iterdir() if p.is_dir() and p.name not in SKIP_DIRS]
        except OSError:
            continue
        stack.extend((p, depth + 1) for p in children)
    if not found:
        return None
    best = min(found, key=lambda p: (len(p.relative_to(root).parts), str(p)))
    return str(best.relative_to(root)) or "."


def _package_manager_field(folder: Path) -> str | None:
    try:
        raw = json.loads((folder / "package.json").read_text())
    except (OSError, ValueError):
        return None
    top = _mapping(raw)
    field = top.get("packageManager") if top else None
    name = field.split("@")[0] if isinstance(field, str) else None
    return name if name in MANAGERS else None


def _has_script(folder: Path, name: str) -> bool:
    try:
        raw = json.loads((folder / "package.json").read_text())
    except (OSError, ValueError):
        return False
    top = _mapping(raw)
    scripts = _mapping(top.get("scripts")) if top else None
    return scripts is not None and name in scripts


def detect_runtime(root: Path, config: CatalogConfig) -> Runtime:
    """Find Node and the package manager, and build the exact command that starts the catalog.

    The manager comes from ``config.manager``, then ``packageManager`` in ``package.json``, then
    the lockfiles of the catalog folder and the project root. If two lockfiles disagree,
    ``problem`` says so and ``command`` is None: the person picks one. Nothing is installed.
    """
    node = shutil.which("node")
    folder = (root / config.dir).resolve() if config.dir else root
    locked = tuple(
        dict.fromkeys(
            LOCKFILES[name]
            for where in (folder, root)
            for name in LOCKFILES
            if (where / name).exists()
        )
    )
    declared = _package_manager_field(folder) or _package_manager_field(root)
    manager = config.manager or declared
    candidates = locked
    if manager is None and len(locked) == 1:
        manager = locked[0]
    problem: str | None = None
    if node is None:
        problem = "Node is not on PATH. Install Node (for example with proto, nvm or your OS)."
    elif manager is None:
        problem = (
            f"two lockfiles ({', '.join(locked)}): choose one with deskc catalog --manager NAME"
            if len(locked) > 1
            else "no lockfile: choose a package manager with deskc catalog --manager NAME"
        )
    elif shutil.which(manager) is None:
        problem = f"{manager} is not on PATH. Install it, or choose another with --manager."
    elif not _has_script(folder, "storybook"):
        problem = f"{folder / 'package.json'} has no 'storybook' script"
    command = None
    if manager and not problem:
        where = f"cd {config.dir} && " if config.dir and config.dir != "." else ""
        command = f"{where}{manager} run storybook"
    return Runtime(node, manager, candidates, command, problem)


def status(root: Path) -> Status:
    """The settings, whether the catalog answers, and how to start it."""
    config = load_config(root)
    if config is None:
        return Status(
            None, running=False, stories=0, runtime=None, suggested_dir=find_catalog_dir(root)
        )
    try:
        count = len(fetch_stories(config))
    except ConnectionError:
        runtime = detect_runtime(root, config)
        return Status(config, running=False, stories=0, runtime=runtime, suggested_dir=None)
    return Status(config, running=True, stories=count, runtime=None, suggested_dir=None)
