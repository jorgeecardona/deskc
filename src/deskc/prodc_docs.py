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
LOADING = "state loading (prodc is running)"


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
    release: str = ""  # a ``milestone:`` or ``release:`` written on the need, if any


@dataclass(frozen=True)
class Release:
    """A release: the needs it lists, and whether ``plan.yaml`` says it shipped (None: no flag)."""

    id: str
    text: str = ""
    needs: tuple[str, ...] = ()
    shipped: bool | None = None
    file: str = ""
    shipped_on: str = ""  # the date of ``shipped:`` when it is a date
    milestone: bool = False  # written as ``milestones:``, not ``releases:``


@dataclass(frozen=True)
class Issue:
    """An issue file: its front matter. ``name`` is the file name without ``.md``."""

    name: str
    title: str = ""
    status: str = ""
    needs: tuple[str, ...] = ()
    owner: str = ""
    file: str = ""
    filed: str = ""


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
class ReleaseState:
    """What ``prodc status --json`` says of one release, as text."""

    delivered: str = ""
    total: str = ""
    coverage: str = ""


@dataclass(frozen=True)
class State:
    """The answer of prodc: the state of each need, or why there is none."""

    needs: dict[str, NeedState] = field(default_factory=dict[str, NeedState])
    unavailable: str = NOT_FOUND
    releases: dict[str, ReleaseState] = field(default_factory=dict[str, ReleaseState])
    current: str = ""  # the id of the current release, from ``prodc plan --json``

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
        release=_text(row.get("milestone")) or _text(row.get("release")),
    )


def _release(raw: object, file: str, *, milestone: bool = False) -> Release | None:
    row = _table(raw)
    ident = _text(row.get("id"))
    if not ident:
        return None
    shipped = row.get("shipped")
    flag = shipped if isinstance(shipped, bool) else (None if shipped is None else True)
    return Release(
        id=ident,
        text=_text(row.get("text")),
        needs=tuple(n for n in (_text(x) for x in _list(row.get("needs"))) if n),
        shipped=flag,
        file=file,
        shipped_on=_text(shipped) if flag and not isinstance(shipped, bool) else "",
        milestone=milestone,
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
    milestones = _list(top.get("milestones"))
    releases = [
        r
        for r in (
            _release(x, file, milestone=bool(milestones))
            for x in milestones or _list(top.get("releases"))
        )
        if r
    ]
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
        filed=_text(row.get("filed")),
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
    top = _table(raw)
    # prodc 0.12 writes both keys with the same rows; read the one that exists
    rows = (_table(r) for r in (_list(top.get("milestones")) or _list(top.get("releases"))))
    listed = {
        _text(r.get("id")): ReleaseState(
            _text(r.get("delivered")), _text(r.get("total")), _text(r.get("coverage"))
        )
        for r in rows
        if _text(r.get("id"))
    }
    return State(found, "", listed, _current(base))


def _current(base: Path) -> str:
    """The id of the current release from ``prodc plan --json``, or ``""``. Never raises."""
    try:
        top = _table(_run(base, ["plan", "--json"]))
    except (OSError, ValueError):
        return ""
    for key in ("current_release", "current_milestone"):
        found = top.get(key)
        ident = (
            _text(_table(cast("object", found)).get("id"))
            if isinstance(found, dict)
            else _text(found)
        )
        if ident:
            return ident
    return ""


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


@dataclass(frozen=True)
class Slugs:
    """The page name of each need and each release, by id."""

    needs: dict[str, str]
    releases: dict[str, str]


def _release_link(release: Release, slugs: Slugs) -> str:
    return f"[{esc(release.id)}]({slugs.releases[release.id]}.md)"


def need_page(need: Need, model: Model, state: State, slugs: Slugs) -> str:
    """The markdown of one need's page."""
    head = esc(need.id) + (f": {esc(_title(need.text))}" if need.text else "")
    lines = [f"# {head}", "", f"[Needs board]({BOARD}.md)", "", NOTE, ""]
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
    lines += [f"- {_release_link(r, slugs)}" for r in listed] or ["No release lists this need."]
    lines += ["", "## Issues", ""]
    named = [i for i in model.issues if need.id in i.needs]
    lines += [
        f"- [{esc(_cut(i.title, TITLE_CHARS))}]({ISSUES}.md) ({esc(i.status) or 'no status'})"
        for i in named
    ] or ["No issue names this need."]
    lines += ["", f"File: {code(need.file)}", ""]
    return "\n".join(lines)


BOARD = "prodc-board"
ISSUES = "prodc-issues"
PLAN = "prodc-plan"
STATUS = "prodc-status"
BY_STATE = "prodc-by-state"
NO_RELEASE = "No release"
ORDER = ("BROKEN", "HOLE", "PENDING", "UNRESOLVED", "DELIVERED")  # not delivered first
DONE = ("done", "closed", "wontfix")  # statuses of an issue that is not open
WHO_CHARS = 12
TEXT_CHARS = 62  # more makes a row of the board wrap at 1440 px
ISSUE_CHARS = 90
COLUMNS = ("Need", "Text", "Who", "State", "Release", "Proofs", "Open issues", "Last source")
RIGHT = ("Proofs", "Open issues")  # numbers are aligned right
FRONT = (
    "---\nwidth: full\ntitle: {title}\n---\n\n"  # title is JSON: valid YAML, no markdown escapes
)


def _word(model: Model) -> str:
    """``Milestone`` when the files write ``milestones:`` (prodc 0.11.22), else ``Release``."""
    return "Milestone" if any(r.milestone for r in model.releases) else "Release"


def _cut(text: str, size: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= size else flat[: size - 1].rstrip() + "..."


def _first_line(text: str) -> str:
    return next((ln.strip() for ln in text.splitlines() if ln.strip()), "")


def _need_release(need: Need, model: Model) -> str:
    """The first release that lists the need, else the one written on the need, else ``""``."""
    listed = next((r.id for r in model.releases if need.id in r.needs), "")
    return listed or need.release


def _short_state(need: str, state: State) -> str:
    if not state.available:
        return "loading" if state.unavailable == LOADING else "unavailable"
    row = state.needs.get(need)
    return esc(row.state) if row and row.state else "not listed"


def _proofs(need: Need) -> str:
    kinds: dict[str, int] = {}
    for proof in need.proofs:
        kind = proof.split(":", 1)[0].strip() if ":" in proof else "other"
        kinds[kind] = kinds.get(kind, 0) + 1
    shown = esc(", ".join(f"{n} {k}" for k, n in kinds.items())) or "0"
    return shown.replace(" ", "\u00a0").replace(",\u00a0", ", ")  # a number stays with its kind


def _open_issues(need: Need, model: Model) -> int:
    return sum(1 for i in model.issues if need.id in i.needs and i.status.lower() not in DONE)


def _row(need: Need, model: Model, state: State, slugs: Slugs, columns: list[str]) -> str:
    released = _need_release(need, model)
    link = (
        f"[{esc(released)}]({slugs.releases[released]}.md)"
        if released in slugs.releases
        else esc(released) or "-"
    )
    last = max((s.date for s in need.sources if s.date), default="")
    cells = {
        "Need": f"[{esc(need.id)}]({slugs.needs[need.id]}.md)",
        "Text": esc(_cut(_first_line(need.text), TEXT_CHARS)),
        "Who": esc(_cut(need.who, WHO_CHARS)),
        "State": _short_state(need.id, state),
        "Release": link,
        "Proofs": _proofs(need),
        "Open issues": str(_open_issues(need, model)),
        "Last source": esc(last).replace("-", "\u2011"),  # a non-breaking hyphen: one line
    }
    return "| " + " | ".join(cells[c] for c in columns) + " |"


def need_table(
    needs: list[Need], model: Model, state: State, slugs: Slugs, skip: tuple[str, ...] = ()
) -> list[str]:
    """The rows of ``needs`` as a markdown table: one line per need, without the ``skip`` columns."""
    unplanned = not any(_need_release(n, model) for n in model.needs)
    columns = [c for c in COLUMNS if c not in skip and not (c == "Release" and unplanned)]
    word = _word(model)
    head = "| " + " | ".join(word if c == "Release" else c for c in columns) + " |"
    rule = "| " + " | ".join("---:" if c in RIGHT else "---" for c in columns) + " |"
    return [head, rule, *(_row(n, model, state, slugs, columns) for n in needs)]


def _tally(needs: list[Need], state: State) -> str:
    """``12 of 20 delivered``, or the number of needs when there is no state."""
    if not state.available:
        return f"{len(needs)} needs, {_short_state('', state)} state"
    done = sum(1 for n in needs if (state.needs.get(n.id) or NeedState()).state == "DELIVERED")
    return f"{done} of {len(needs)} delivered"


def _counts(needs: list[Need], state: State) -> str:
    """The needs by state, in the order of ``ORDER``: ``2 BROKEN, 5 HOLE``."""
    if not state.available:
        return _short_state("", state)
    found: dict[str, int] = {}
    for n in needs:
        row = state.needs.get(n.id)
        name = row.state if row and row.state else "NOT LISTED"
        found[name] = found.get(name, 0) + 1
    names = [*(o for o in ORDER if o in found), *sorted(k for k in found if k not in ORDER)]
    return ", ".join(f"{found[k]} {esc(k)}" for k in names)


def _groups_by_release(model: Model) -> list[tuple[str, list[Need]]]:
    found: dict[str, list[Need]] = {}
    for need in model.needs:
        found.setdefault(_need_release(need, model) or NO_RELEASE, []).append(need)
    names = [r.id for r in model.releases if r.id in found]
    names += sorted(k for k in found if k not in names and k != NO_RELEASE)
    names += [NO_RELEASE] if NO_RELEASE in found else []
    return [(k, found[k]) for k in names]


def _groups_by_state(model: Model, state: State) -> list[tuple[str, list[Need]]]:
    found: dict[str, list[Need]] = {}
    for need in model.needs:
        row = state.needs.get(need.id) if state.available else None
        found.setdefault(row.state if row and row.state else "", []).append(need)
    names = [o for o in ORDER if o in found]
    names += sorted(k for k in found if k not in ORDER and k)
    names += [""] if "" in found else []
    return [(k, found[k]) for k in names]


def _same_who(needs: list[Need]) -> tuple[str, ...]:
    """``("Who",)`` when every need has the same who: the column would repeat one text."""
    return ("Who",) if len({n.who for n in needs}) == 1 else ()


def _view(title: str, model: Model, state: State, slugs: Slugs, by: str) -> str:
    """A page of all the needs in groups. ``by`` is ``release`` or ``state``."""
    lines = [FRONT.format(title=json.dumps(title)) + f"# {title}", ""]
    everything = list(model.needs)
    summary = f"Total: {len(everything)} needs. {_tally(everything, state)}."
    summary += (
        f" By state: {_counts(everything, state)}."
        if state.available
        else f" State: {state.unavailable}."
    )
    lines += [summary, ""]
    skip = (*(("Release",) if by == "release" else ()), *_same_who(everything))
    if everything and "Who" in skip:
        lines += [f"Who: {esc(everything[0].who) or 'not written'}", ""]
    nav = f"[Needs board]({BOARD}.md) | [Needs by state]({BY_STATE}.md) | [Plan]({PLAN}.md)"
    lines += [f"{nav} | [Status]({STATUS}.md) | [Issue board]({ISSUES}.md)", ""]
    groups = _groups_by_release(model) if by == "release" else _groups_by_state(model, state)
    for name, needs in groups:
        if by == "release":
            name_link = esc(name)
            if name in slugs.releases:
                name_link = f"[{esc(name)}]({slugs.releases[name]}.md)"
            lines += [f"## {name_link}: {_tally(needs, state)}", ""]
        else:
            label = esc(name) if name else "State unknown"
            lines += [f"## {label}: {len(needs)} needs", ""]
        lines += [*need_table(needs, model, state, slugs, skip), ""]
    if not groups:
        lines += ["No needs in the files.", ""]
    return "\n".join([*lines, NOTE, ""])


def board_page(model: Model, state: State, slugs: Slugs) -> str:
    """The "Needs board": every need as one row, in groups by release."""
    return _view("Needs board", model, state, slugs, "release")


def by_state_page(model: Model, state: State, slugs: Slugs) -> str:
    """The page "Needs by state": the same rows, the ones not delivered first."""
    return _view("Needs by state", model, state, slugs, "state")


def _shipped(release: Release) -> str:
    if release.shipped is None:
        return "Shipped: not recorded in the files."
    if not release.shipped:
        return "Shipped: no."
    return f"Shipped: yes ({esc(release.shipped_on)})." if release.shipped_on else "Shipped: yes."


def _release_counts(release: Release, state: State) -> str:
    if not state.available:
        return f"Delivered: {state.unavailable}."
    row = state.releases.get(release.id)
    if row is None:
        return "Delivered: prodc does not list this release."
    text = f"Delivered: {esc(row.delivered) or '?'} of {esc(row.total) or '?'} needs."
    return f"{text} Coverage: {esc(row.coverage)}." if row.coverage else text


def release_page(release: Release, model: Model, state: State, slugs: Slugs) -> str:
    """The markdown of one release's page: its needs in the same table as the board."""
    head = esc(release.id) + (f": {esc(_title(release.text))}" if release.text else "")
    plain = f"Release {release.id}" + (f": {_title(release.text)}" if release.text else "")
    lines = [FRONT.format(title=json.dumps(plain)) + f"# Release {head}", ""]
    lines += [f"[Needs board]({BOARD}.md) | [Plan]({PLAN}.md)", "", NOTE, ""]
    lines += [_shipped(release), "", _release_counts(release, state), ""]
    if release.text:
        lines += [f"> {esc(release.text)}", ""]
    lines += ["## Needs", ""]
    by_id = {n.id: n for n in model.needs}
    found = [by_id[i] for i in release.needs if i in by_id]
    if found:
        lines += [*need_table(found, model, state, slugs, ("Release", *_same_who(found))), ""]
    lines += [f"- {esc(i)} (no such need in the files)" for i in release.needs if i not in by_id]
    if not release.needs:
        lines.append("This release lists no needs.")
    lines += ["", f"File: {code(release.file)}", ""]
    return "\n".join(lines)


def _ordered_statuses(found: list[str]) -> list[str]:
    """Open first, then the other statuses by name, then the ones that are done."""
    return sorted(found, key=lambda k: (k.lower() != "open", k.lower() in DONE, k.lower()))


def _need_links(ids: tuple[str, ...], slugs: Slugs) -> str:
    return ", ".join(
        f"[{esc(i)}]({slugs.needs[i]}.md)" if i in slugs.needs else esc(i) for i in ids
    )


def issues_page(model: Model, slugs: Slugs) -> str:
    """The issue board: a table per status, taken from the front matter of the issue files."""
    lines = [FRONT.format(title=json.dumps("Issue board")) + "# Issue board", ""]
    by: dict[str, list[Issue]] = {}
    for issue in model.issues:
        by.setdefault(issue.status or "no status", []).append(issue)
    names = _ordered_statuses(list(by))
    counts = ", ".join(f"{len(by[k])} {esc(k)}" for k in names)
    lines += [f"Total: {len(model.issues)} issues. {counts}." if names else "No issues.", ""]
    lines += [f"[Needs board]({BOARD}.md) | [Plan]({PLAN}.md)", ""]
    for name in names:
        issues = by[name]
        columns = ["Title"]
        if any(i.needs for i in issues):
            columns.append("Needs")
        if any(i.owner for i in issues):
            columns.append("Owner")
        if any(i.filed for i in issues):
            columns.append("Filed")
        lines += [f"## {esc(name)}: {len(issues)}", ""]
        lines += [
            "| " + " | ".join(columns) + " |",
            "| " + " | ".join("---" for _ in columns) + " |",
        ]
        for i in issues:
            cells = {
                "Title": esc(_cut(i.title, ISSUE_CHARS)),
                "Needs": _need_links(i.needs, slugs),
                "Owner": esc(i.owner),
                "Filed": esc(i.filed).replace("-", "\u2011"),
            }
            lines.append("| " + " | ".join(cells[c] for c in columns) + " |")
        lines.append("")
    return "\n".join([*lines, NOTE, ""])


def plan_page(model: Model, state: State, slugs: Slugs) -> str:
    """The plan: the releases in the order of the files, with the current one when prodc says."""
    lines = [FRONT.format(title=json.dumps("Plan")) + "# Plan", ""]
    if state.available:
        now = state.current
        lines += [f"Current {_word(model).lower()}: {esc(now) if now else 'none'}.", ""]
    else:
        lines += [f"Current {_word(model).lower()}: {state.unavailable}.", ""]
    lines += [f"[Needs board]({BOARD}.md) | [Issue board]({ISSUES}.md)", ""]
    if not model.releases:
        return "\n".join([*lines, "The files list no releases.", "", NOTE, ""])
    by_id = {n.id: n for n in model.needs}
    lines += [
        f"| Order | {_word(model)} | Shipped | Needs | Delivered |",
        "| ---: | --- | --- | ---: | --- |",
    ]
    for order, release in enumerate(model.releases, 1):
        found = [by_id[i] for i in release.needs if i in by_id]
        name = _release_link(release, slugs)
        if state.available and state.current == release.id:
            name += " (current)"
        shipped = _shipped(release).removeprefix("Shipped: ").rstrip(".")
        cells = [str(order), name, esc(shipped), str(len(release.needs)), _tally(found, state)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join([*lines, "", NOTE, ""])


def _state_of(need: Need, state: State) -> str:
    row = state.needs.get(need.id) if state.available else None
    return row.state if row and row.state else ""


def status_page(model: Model, state: State, slugs: Slugs) -> str:
    """The status page: the count of needs by state, then the needs, not delivered first."""
    lines = [FRONT.format(title=json.dumps("Status")) + "# Status", ""]
    everything = list(model.needs)
    lines += [f"Total: {len(everything)} needs. {_tally(everything, state)}.", ""]
    nav = f"[Needs board]({BOARD}.md) | [Needs by state]({BY_STATE}.md) | [Plan]({PLAN}.md)"
    lines += [f"{nav} | [Issue board]({ISSUES}.md)", ""]
    if not state.available:
        lines += [f"State: {state.unavailable}.", ""]
    else:
        found: dict[str, int] = {}
        for need in everything:
            name = _state_of(need, state) or "NOT LISTED"
            found[name] = found.get(name, 0) + 1
        names = [*(o for o in ORDER if o in found), *sorted(k for k in found if k not in ORDER)]
        lines += ["| State | Needs | Share |", "| --- | ---: | ---: |"]
        for name in names:
            share = f"{100 * found[name] / len(everything):.0f}%"
            lines.append(f"| {esc(name)} | {found[name]} | {share} |")
        lines.append("")
    skip = ("Who", "Release", "Proofs", "Open issues", "Last source")
    if state.available:
        late = [n for n in everything if _state_of(n, state) != "DELIVERED"]
        late.sort(
            key=lambda n: ORDER.index(s) if (s := _state_of(n, state)) in ORDER else len(ORDER)
        )
        done = [n for n in everything if _state_of(n, state) == "DELIVERED"]
        groups = [("Not delivered", late), ("Delivered", done)]
    else:
        groups = [("Needs", everything)]
    for title, needs in groups:
        if needs:
            lines += [
                f"## {title}: {len(needs)}",
                "",
                *need_table(needs, model, state, slugs, skip),
            ]
            lines.append("")
    if model.releases:
        lines += [f"## {_word(model)}s", ""]
        lines += [
            f"- {_release_link(r, slugs)}: {_tally(_in(r, model), state)}" for r in model.releases
        ]
        lines.append("")
    return "\n".join([*lines, NOTE, ""])


def _in(release: Release, model: Model) -> list[Need]:
    by_id = {n.id: n for n in model.needs}
    return [by_id[i] for i in release.needs if i in by_id]


def problems_page(problems: tuple[str, ...]) -> str:
    """The markdown of the page that lists what could not be read."""
    lines = ["# prodc files with a problem", "", NOTE, ""]
    lines += [f"- {esc(p)}" for p in problems]
    return "\n".join([*lines, ""])


def pages(model: Model, state: State) -> dict[str, str]:
    """Every page by name: a page per need and per release, ``prodc-problems`` if any."""
    taken: set[str] = {"prodc-problems", BOARD, BY_STATE, STATUS, PLAN, ISSUES}
    needs: dict[str, str] = {}
    releases: dict[str, str] = {}
    for need in model.needs:
        needs[need.id] = slug("prodc-need", need.id, taken)
        taken.add(needs[need.id])
    for release in model.releases:
        releases[release.id] = slug("prodc-release", release.id, taken)
        taken.add(releases[release.id])
    slugs = Slugs(needs, releases)
    out = {BOARD: board_page(model, state, slugs), BY_STATE: by_state_page(model, state, slugs)}
    out[STATUS] = status_page(model, state, slugs)
    out |= {PLAN: plan_page(model, state, slugs), ISSUES: issues_page(model, slugs)}
    out |= {needs[n.id]: need_page(n, model, state, slugs) for n in model.needs}
    out |= {releases[r.id]: release_page(r, model, state, slugs) for r in model.releases}
    if model.problems:
        out["prodc-problems"] = problems_page(model.problems)
    return out


# ---------- keeping them current ----------

_Stamp = tuple[str, int, int]  # path, modification time in ns, size
_Key = tuple[str, str]  # the folder of the prodc files, the folder of the pages
_kept: dict[_Key, tuple[tuple[_Stamp, ...], State, list[str]]] = {}
_answers: dict[_Key, tuple[tuple[_Stamp, ...], State]] = {}  # the last answer of prodc
_wanted: dict[_Key, tuple[_Stamp, ...]] = {}  # the stamps the next answer is for
_running: set[_Key] = set()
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


def _ask_prodc(key: _Key, base: Path) -> None:
    """Thread body: ask prodc until the answer is for the newest stamps. Never raises."""
    while True:
        with _lock:
            stamps = _wanted[key]
        try:
            state = read_state(base)
        except Exception as exc:  # noqa: BLE001  a thread must not die without leaving an answer
            state = State(unavailable=f"state unavailable (prodc failed: {_short(exc)})")
        with _lock:
            _answers[key] = (stamps, state)
            if _wanted[key] == stamps:
                _running.discard(key)
                return


def _state_for(key: _Key, base: Path, stamps: tuple[_Stamp, ...]) -> State:
    """The state to show now. A request never waits for prodc: a thread asks and this returns.

    The answer of an older version of the files is shown until the new one comes.
    """
    if shutil.which("prodc") is None:
        return State()
    with _lock:
        _wanted[key] = stamps
        answer = _answers.get(key)
        if answer and answer[0] == stamps:
            return answer[1]
        if key not in _running:
            _running.add(key)
            threading.Thread(target=_ask_prodc, args=(key, base), daemon=True).start()
    return answer[1] if answer else State(unavailable=LOADING)


def sync(root: Path, folder: Path) -> list[Outside]:
    """The pages of the project at ``root``, as files of ``folder``. Empty when it has no prodc files.

    The pages are made again when a prodc file changes or the state from prodc changes. An
    unchanged repository costs one ``stat`` per prodc file. This never waits for ``prodc``: it runs
    in a thread, and the pages say "state loading" until its answer arrives.
    """
    base = find_root(root)
    if base is None:
        return []
    key = (str(base), str(folder))
    files = watched(base)
    stamps = (*(_stamp(p) for p in files), ("prodc", int(shutil.which("prodc") is not None), 0))
    state = _state_for(key, base, stamps)
    with _lock:
        hit = _kept.get(key)
    if hit and hit[0] == stamps and hit[1] == state:
        names = hit[2]
    else:
        names = _build(base, folder, state)
        newest = max((s[1] for s in stamps), default=0)
        if time.time_ns() - newest >= RACY_SECONDS * 1e9:
            with _lock:
                if len(_kept) >= MAX_CACHED:
                    _kept.pop(next(iter(_kept)))
                _kept[key] = (stamps, state, names)
    return [Outside(n, SPACE, folder / f"{n}.md") for n in names]


def _build(base: Path, folder: Path, state: State) -> list[str]:
    """Write the pages, delete the ones that are gone, and return the names."""
    made = pages(read_model(base), state)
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
