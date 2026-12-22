"""Read-only pages made from the files that prodc keeps (DK-40).

A repository with a ``prodc.toml`` or a ``product/needs`` folder gets a space named ``prodc``.
Each need is a page, ``prodc-need-<id>``, with its sources, proofs and issues. No setup is needed.
The pages are markdown files in the hub's state folder, never in the repository, so a commit
cannot publish them and the rest of deskc reads them like any other file of a space.

deskc shows what the files hold. It never decides whether a need is delivered. That state comes
from ``prodc status --json``, run without a shell, read-only, with a 10 second timeout, and only
when ``prodc`` is on the path. Without it the pages say so and still show the file data.

The file format is prodc's and it is 0.x: unknown keys are ignored, a missing key is left out, and
a file that does not parse becomes an entry of the ``prodc-problems`` page. Nothing raises.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, cast

import yaml

from deskc.spaces import Outside

SPACE = "prodc"
TOML = "prodc.toml"
NEEDS_GLOB = "product/needs/*.yaml"
ISSUES_GLOB = "docs/issues/*.md"
MAX_FILES = 200  # per glob
MAX_BYTES = 2_000_000  # per file
MAX_NEEDS = 2000
TITLE_CHARS = 70
FRONT_PARTS = 2  # the front matter and the text after it
TIMEOUT_SECONDS = 10
RACY_SECONDS = 0.1  # a change this young may share its timestamp with the next one: not cached
MAX_CACHED = 16
UP = 6  # parent folders searched for ``prodc.toml``, up to the first repository root
STATES = ("DELIVERED", "PENDING", "HOLE", "BROKEN", "UNRESOLVED")
NOT_FOUND = "state unavailable (prodc not found)"


@dataclass(frozen=True)
class Source:
    """Who said a need, and when."""

    kind: str = ""
    who: str = ""
    date: str = ""
    quote: str = ""
    locator: str = ""


@dataclass(frozen=True)
class Need:
    """A need as the file holds it. ``file`` is the path of its file, relative to the root."""

    id: str
    text: str = ""
    who: str = ""
    sources: tuple[Source, ...] = ()
    proofs: tuple[str, ...] = ()
    file: str = ""


@dataclass(frozen=True)
class Release:
    """A release: the needs it lists, and whether ``plan.yaml`` says it shipped (None: no flag)."""

    id: str
    text: str = ""
    needs: tuple[str, ...] = ()
    shipped: bool | None = None
    file: str = ""


@dataclass(frozen=True)
class Issue:
    """An issue file: its front matter. ``name`` is the file name without ``.md``."""

    name: str
    title: str = ""
    status: str = ""
    needs: tuple[str, ...] = ()
    owner: str = ""
    file: str = ""


@dataclass(frozen=True)
class Model:
    """Everything read from the files, and what could not be read."""

    needs: tuple[Need, ...] = ()
    releases: tuple[Release, ...] = ()
    issues: tuple[Issue, ...] = ()
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class NeedState:
    """What ``prodc status --json`` says of one need, as text."""

    state: str = ""
    grounds: str = ""
    warrant: str = ""
    stage: str = ""
    opinion: bool = False
    draft: bool = False


@dataclass(frozen=True)
class State:
    """The answer of prodc: the state of each need, or why there is none."""

    needs: dict[str, NeedState] = field(default_factory=dict[str, NeedState])
    unavailable: str = NOT_FOUND

    @property
    def available(self) -> bool:
        """Whether prodc answered."""
        return not self.unavailable


# ---------- finding the files ----------


def find_root(root: Path) -> Path | None:
    """The folder that holds the prodc files of the project at ``root``, or None.

    ``root`` itself if it has ``prodc.toml`` or ``product/needs``. Otherwise the first parent that
    has one, up to the folder with ``.git``: a project that is a folder inside a repository, such
    as ``examples/``, shows the needs of that repository.
    """
    here = root
    for _ in range(UP):
        if (here / TOML).is_file() or (here / "product" / "needs").is_dir():
            return here
        if (here / ".git").exists() or here.parent == here:
            return None
        here = here.parent
    return None


def _globs(value: object, default: str) -> tuple[list[str], str | None]:
    """The patterns of a ``prodc.toml`` setting, and what is wrong with it (or None)."""
    if value is None:
        return [default], None
    items = cast("list[object]", value) if isinstance(value, list) else [value]
    clean = [
        p
        for p in items
        if isinstance(p, str)
        and p
        and not p.startswith(("/", "~"))
        and ".." not in PurePosixPath(p).parts
        and "\\" not in p
    ]
    if not clean or len(clean) != len(items):
        return clean or [default], f"{TOML}: a path must be relative and inside the repository"
    return clean, None


def patterns(base: Path) -> tuple[list[str], list[str], list[str]]:
    """The globs of the needs files and of the issue files, and the problems found reading them."""
    problems: list[str] = []
    table: dict[str, Any] = {}
    path = base / TOML
    if path.is_file():
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
            found = raw.get("prodc")
            table = cast("dict[str, Any]", found) if isinstance(found, dict) else {}
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            problems.append(f"{TOML} cannot be read ({_short(exc)}). The default folders are used")
    wanted = table["needs"] if "needs" in table else table.get("files")
    needs, bad_needs = _globs(wanted, NEEDS_GLOB)
    issues, bad_issues = _globs(table.get("issues"), ISSUES_GLOB)
    problems += [p for p in (bad_needs, bad_issues) if p]
    return needs, issues, problems


def _files(base: Path, globs: list[str]) -> list[Path]:
    """The regular files of the patterns, sorted, with no symlink and none outside ``base``."""
    real = base.resolve()
    found: set[Path] = set()
    for pattern in globs:
        try:
            for n, path in enumerate(base.glob(pattern)):
                if n >= MAX_FILES:
                    break
                try:
                    if (
                        path.is_file()
                        and not path.is_symlink()
                        and path.resolve().is_relative_to(real)
                    ):
                        found.add(path)
                except OSError:
                    continue
        except (NotImplementedError, ValueError, OSError):
            continue
    return sorted(found)


def watched(base: Path) -> list[Path]:
    """Every file whose change must rebuild the pages."""
    needs, issues, _ = patterns(base)
    return [base / TOML, *_files(base, needs), *_files(base, issues)]


# ---------- reading the files ----------


def _short(reason: object) -> str:
    return " ".join(str(reason).split())[:200]


def _text(value: object) -> str:
    """A YAML scalar as text. Anything else (a list, a table, None) gives an empty text."""
    if isinstance(value, bool):
        return "true" if value else "false"
    dated = hasattr(value, "isoformat")
    return str(value).strip() if isinstance(value, (str, int, float)) or dated else ""


def _list(value: object) -> list[object]:
    return cast("list[object]", value) if isinstance(value, list) else []


def _table(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _source(raw: object) -> Source:
    row = _table(raw)
    return Source(*(_text(row.get(k)) for k in ("kind", "who", "date", "quote", "locator")))


def _need(raw: object, top_who: str, file: str) -> Need | None:
    row = _table(raw)
    ident = _text(row.get("id"))
    if not ident:
        return None
    return Need(
        id=ident,
        text=_text(row.get("text")),
        who=_text(row.get("who")) or top_who,
        sources=tuple(_source(s) for s in _list(row.get("sources"))),
        proofs=tuple(p for p in (_text(x) for x in _list(row.get("proofs"))) if p),
        file=file,
    )


def _release(raw: object, file: str) -> Release | None:
    row = _table(raw)
    ident = _text(row.get("id"))
    if not ident:
        return None
    shipped = row.get("shipped")
    return Release(
        id=ident,
        text=_text(row.get("text")),
        needs=tuple(n for n in (_text(x) for x in _list(row.get("needs"))) if n),
        shipped=shipped if isinstance(shipped, bool) else None,
        file=file,
    )


def _read(path: Path) -> str:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("the file is larger than 2 MB")
    return path.read_text(encoding="utf-8")


def parse_needs(text: str, file: str) -> tuple[list[Need], list[Release], list[str]]:
    """The needs and releases of one YAML file, and what is wrong with it. Never raises."""
    try:
        raw: object = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark is not None else ""
        reason = getattr(exc, "problem", None) or "not valid YAML"
        return [], [], [f"{file}{where}: {_short(reason)}"]
    if raw is None:
        return [], [], []
    if not isinstance(raw, dict):
        return [], [], [f"{file}: the top of the file must be a table with needs:"]
    top = _table(cast("object", raw))
    who = _text(top.get("who"))
    needs = [n for n in (_need(r, who, file) for r in _list(top.get("needs"))) if n]
    releases = [r for r in (_release(x, file) for x in _list(top.get("releases"))) if r]
    return needs, releases, []


def parse_issue(text: str, name: str, file: str) -> Issue | None:
    """The front matter of an issue file as an ``Issue``, or None if it has none."""
    if not text.startswith("---"):
        return None
    head = text[3:].split("\n---", 1)
    if len(head) < FRONT_PARTS:
        return None
    try:
        raw: object = yaml.safe_load(head[0])
    except yaml.YAMLError:
        return None
    row = _table(raw)
    if not row:
        return None
    wanted = row.get("needs")
    names = _list(wanted) or [wanted]
    return Issue(
        name=name,
        title=_text(row.get("title")) or name,
        status=_text(row.get("status")),
        needs=tuple(n for n in (_text(x) for x in names) if n),
        owner=_text(row.get("owner")),
        file=file,
    )


def read_model(base: Path) -> Model:
    """Read the needs, releases and issues of the repository at ``base``. Never raises."""
    needs_globs, issue_globs, problems = patterns(base)
    needs: dict[str, Need] = {}
    releases: dict[str, Release] = {}
    issues: list[Issue] = []
    for path in _files(base, needs_globs):
        rel = path.relative_to(base).as_posix()
        try:
            found, listed, bad = parse_needs(_read(path), rel)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            problems.append(f"{rel}: cannot be read ({_short(exc)})")
            continue
        problems += bad
        for need in found:
            if need.id in needs:
                problems.append(f"{rel}: the need {need.id} is also in {needs[need.id].file}")
            elif len(needs) < MAX_NEEDS:
                needs[need.id] = need
        for release in listed:
            if release.id in releases:
                problems.append(
                    f"{rel}: the release {release.id} is also in {releases[release.id].file}"
                )
            else:
                releases[release.id] = release
    for path in _files(base, issue_globs):
        rel = path.relative_to(base).as_posix()
        with contextlib.suppress(OSError, UnicodeDecodeError, ValueError):
            issue = parse_issue(_read(path), path.stem, rel)
            if issue:
                issues.append(issue)
    return Model(tuple(needs.values()), tuple(releases.values()), tuple(issues), tuple(problems))


# ---------- the state, from prodc ----------


def _run(base: Path, args: list[str]) -> object:
    """The JSON that ``prodc <args>`` prints. Raise ``OSError`` or ``ValueError`` with the reason."""
    exe = shutil.which("prodc")
    if exe is None:
        raise FileNotFoundError(NOT_FOUND)
    try:
        done = subprocess.run(  # noqa: S603
            [exe, *args],
            cwd=base,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"no answer in {TIMEOUT_SECONDS} s") from exc
    try:
        return json.loads(done.stdout)
    except json.JSONDecodeError as exc:
        raise ValueError(f"exit {done.returncode}, no JSON") from exc


def _flag(value: object) -> bool:
    return value is True


def read_state(base: Path) -> State:
    """The state of each need from ``prodc status --json``. Never raises.

    The words are prodc's, shown as given. When ``prodc`` is not on the path, or fails, ``State``
    says so in ``unavailable``.
    """
    try:
        raw = _run(base, ["status", "--json"])
    except FileNotFoundError:
        return State()
    except (OSError, ValueError) as exc:
        return State(unavailable=f"state unavailable (prodc failed: {_short(exc)})")
    found: dict[str, NeedState] = {}
    for row in (_table(r) for r in _list(_table(raw).get("needs"))):
        ident = _text(row.get("id"))
        if ident:
            found[ident] = NeedState(
                state=_text(row.get("state")).upper(),
                grounds=_text(row.get("grounds")),
                warrant=_text(row.get("warrant")),
                stage=_text(row.get("stage")),
                opinion=_flag(row.get("opinion")),
                draft=_flag(row.get("draft")),
            )
    return State(found, "")


# ---------- the pages ----------

_ENTITY = {
    "\\": "&#92;",
    "[": "&#91;",
    "]": "&#93;",
    "$": "&#36;",
    "<": "&lt;",
    ">": "&gt;",
    "&": "&amp;",
}
_SPECIAL = re.compile(r"[\\\[\]$<>&`*_#|~!+{}]")


def esc(value: str) -> str:
    """``value`` as one line of markdown text: nothing in it is a link, a tag, math or a heading.

    A bracket, a backslash and a dollar sign become entities, not backslash escapes, because the
    page turns a backslash and a bracket into math before it reads markdown.
    """
    line = " ".join(value.split())
    line = _SPECIAL.sub(lambda m: _ENTITY.get(m.group(), "\\" + m.group()), line)
    return re.sub(r"^(\d+)([.)])", r"\1\\\2", re.sub(r"^-", r"\\-", line))


def code(value: str) -> str:
    """``value`` as inline code on one line."""
    line = " ".join(value.split())
    fence = "``" if "`" in line else "`"
    return f"{fence} {line} {fence}" if "`" in line else f"`{line}`"


def slug(prefix: str, ident: str, taken: set[str]) -> str:
    """A stable page name for an id: ``prodc-need-dk-27``. A hash keeps two ids apart."""
    words = re.sub(r"[^a-z0-9]+", "-", ident.lower()).strip("-")[:48].strip("-") or "x"
    name = f"{prefix}-{words}"
    if name in taken:
        tag = hashlib.sha256(ident.encode()).hexdigest()[:6]
        name = f"{name[:55].rstrip('-')}-{tag}"
    return name


def _title(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= TITLE_CHARS else flat[: TITLE_CHARS - 1].rstrip() + "..."


def _state_line(need: str, state: State) -> str:
    if not state.available:
        return f"State: {state.unavailable}."
    row = state.needs.get(need)
    if row is None:
        return "State: prodc does not list this need."
    parts = [f"State: {esc(row.state) or 'not given'}."]
    for label, value in (("Grounds", row.grounds), ("Warrant", row.warrant), ("Stage", row.stage)):
        if value:
            parts.append(f"{label}: {esc(value)}.")
    if row.opinion:
        parts.append("It is an opinion.")
    if row.draft:
        parts.append("It is a draft.")
    return " ".join(parts)


NOTE = "Made by deskc from the prodc files. Read-only: change the files, not this page."


def need_page(need: Need, model: Model, state: State) -> str:
    """The markdown of one need's page."""
    head = esc(need.id) + (f": {esc(_title(need.text))}" if need.text else "")
    lines = [f"# {head}", "", NOTE, ""]
    lines += [_state_line(need.id, state), ""]
    lines += [f"> {esc(need.text)}" if need.text else "This need has no text.", ""]
    if need.who:
        lines += [f"Who: {esc(need.who)}", ""]
    lines += ["## Sources", ""]
    if not need.sources:
        lines += ["No sources.", ""]
    for source in need.sources:
        who = ", ".join(esc(p) for p in (source.who, source.date) if p)
        kind = f"{esc(source.kind)}: " if source.kind else ""
        place = f" ({esc(source.locator)})" if source.locator else ""
        lines.append(f"- {kind}{who or 'unknown'}{place}")
        if source.quote:
            lines += ["", f"  > {esc(source.quote)}", ""]
    lines += ["", "## Proofs", ""]
    lines += [f"- {code(p)}" for p in need.proofs] or ["No proofs."]
    lines += ["", "## Release", ""]
    listed = [r for r in model.releases if need.id in r.needs]
    lines += [f"- {esc(r.id)}" for r in listed] or ["No release lists this need."]
    lines += ["", "## Issues", ""]
    named = [i for i in model.issues if need.id in i.needs]
    lines += [f"- {esc(i.title)} ({esc(i.status) or 'no status'})" for i in named] or [
        "No issue names this need."
    ]
    lines += ["", f"File: {code(need.file)}", ""]
    return "\n".join(lines)


def problems_page(problems: tuple[str, ...]) -> str:
    """The markdown of the page that lists what could not be read."""
    lines = ["# prodc files with a problem", "", NOTE, ""]
    lines += [f"- {esc(p)}" for p in problems]
    return "\n".join([*lines, ""])


def pages(model: Model, state: State) -> dict[str, str]:
    """Every page by name: ``prodc-need-<id>`` for each need, ``prodc-problems`` if any."""
    out: dict[str, str] = {}
    taken: set[str] = {"prodc-problems"}
    for need in model.needs:
        name = slug("prodc-need", need.id, taken)
        taken.add(name)
        out[name] = need_page(need, model, state)
    if model.problems:
        out["prodc-problems"] = problems_page(model.problems)
    return out


# ---------- keeping them current ----------

_Stamp = tuple[str, int, int]  # path, modification time in ns, size
_kept: dict[tuple[str, str], tuple[tuple[_Stamp, ...], list[str]]] = {}
_lock = threading.Lock()


def _stamp(path: Path) -> _Stamp:
    try:
        at = path.stat()
    except OSError:
        return (str(path), 0, -1)
    return (str(path), at.st_mtime_ns, at.st_size)


def _write(path: Path, text: str) -> None:
    """Write ``text`` unless the file holds it already, so a quiet page keeps its time."""
    with contextlib.suppress(OSError):
        if path.read_text(encoding="utf-8") == text:
            return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def sync(root: Path, folder: Path) -> list[Outside]:
    """The pages of the project at ``root``, as files of ``folder``. Empty when it has no prodc files.

    The files are rebuilt only when a prodc file, or whether ``prodc`` is on the path, changed
    since the last call: an unchanged repository costs one ``stat`` per prodc file.
    """
    base = find_root(root)
    if base is None:
        return []
    key = (str(base), str(folder))
    files = watched(base)
    stamps = (*(_stamp(p) for p in files), ("prodc", int(shutil.which("prodc") is not None), 0))
    with _lock:
        hit = _kept.get(key)
    if hit and hit[0] == stamps:
        names = hit[1]
    else:
        names = _build(base, folder)
        newest = max((s[1] for s in stamps), default=0)
        if time.time_ns() - newest >= RACY_SECONDS * 1e9:
            with _lock:
                if len(_kept) >= MAX_CACHED:
                    _kept.pop(next(iter(_kept)))
                _kept[key] = (stamps, names)
    return [Outside(n, SPACE, folder / f"{n}.md") for n in names]


def _build(base: Path, folder: Path) -> list[str]:
    """Write the pages, delete the ones that are gone, and return the names."""
    model = read_model(base)
    state = read_state(base) if model.needs else State()
    made = pages(model, state)
    for name, text in made.items():
        with contextlib.suppress(OSError):
            _write(folder / f"{name}.md", text)
    with contextlib.suppress(OSError):
        for old in folder.glob("*.md"):
            if old.stem not in made:
                old.unlink(missing_ok=True)
    return [n for n in made if (folder / f"{n}.md").is_file()]


def state_folder(state_root: Path, name: str, root: Path) -> Path:
    """The folder of the pages of a project, in the hub's state folder."""
    tag = hashlib.sha1(str(root).encode(), usedforsecurity=False).hexdigest()[:8]
    return state_root / SPACE / f"{name}-{tag}"
