"""Labels store: an append-only JSONL file of answers, and the scheme that says what they mean.

One file beside the data holds one line per answer. The last line of an id is its answer. A person
or an agent may stop the program at any time: a half-written last line is ignored, never fatal.

Undo appends a line, it never edits one. The line restores the previous answer (``accept`` or
``skip``) with ``undo`` set to true. When nothing is left to restore, the line has the answer
``undo``, which means "no answer". So the last line of an id is always the truth, and a reader
that knows nothing about undo only has to treat the answer ``undo`` as unanswered.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

BUTTON_LABELS = 9  # up to this many offered labels show as buttons with a number key each
MAX_LABELS = 100_000  # a taxonomy of thousands is searched, not shown
MAX_QUERY = 200  # characters of the search text kept in an answer line
MAX_MS = 30_000  # idle time is not thinking time: a long pause counts as 30 s
ID_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

type Answer = Literal["accept", "skip", "undo"]
ANSWERS: tuple[str, ...] = ("accept", "skip", "undo")
SOURCES: tuple[str, ...] = ("button", "search", "recent")  # how the person picked the label


def now() -> str:
    """The current time as UTC ISO 8601 text, to the millisecond."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class Label:
    """One label: a stable ``id`` kept in the file and a ``name`` shown to people.

    ``aliases`` are other words for it, found by the search box. ``parent`` is the ``id`` of the
    label above it in a tree. A ``deprecated`` label is not offered, but old answers keep it.
    """

    id: str
    name: str
    aliases: tuple[str, ...] = ()
    parent: str | None = None
    description: str = ""
    deprecated: bool = False


def _no_merge() -> dict[str, str]:
    return {}


@dataclass(frozen=True)
class Scheme:
    """The taxonomy and guideline text of a ``label`` block, with a version.

    ``merge`` maps a retired label id to the id that replaces it. It is applied when lines are
    read: the file is never rewritten.
    """

    version: int
    task: str
    labels: tuple[Label, ...]
    guidelines: str = ""
    merge: dict[str, str] = field(default_factory=_no_merge)

    def resolve(self, label: str) -> str:
        """``label`` after the merge map: the id that replaces it, or ``label`` itself."""
        seen: set[str] = set()
        while label in self.merge and label not in seen:
            seen.add(label)
            label = self.merge[label]
        return label

    @property
    def offered(self) -> tuple[Label, ...]:
        """The labels a person can pick: those that are not deprecated."""
        return tuple(x for x in self.labels if not x.deprecated)

    @property
    def searched(self) -> bool:
        """Whether the page shows a search box: more than 9 labels are offered."""
        return len(self.offered) > BUTTON_LABELS

    def key(self, number: int) -> Label:
        """The label of number key ``number`` (1 is the first offered label)."""
        offered = self.offered
        if not 1 <= number <= len(offered):
            raise ValueError(f"no label on key {number}: the scheme offers {len(offered)}")
        return offered[number - 1]


def _text_list(value: object, label_id: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(a, str) for a in cast("list[Any]", value)):
        raise ValueError(f"label {label_id!r}: aliases is a list of text")
    return tuple(a.strip() for a in cast("list[str]", value) if a.strip())


def _label(entry: object) -> Label:
    item = cast("dict[str, Any]", entry) if isinstance(entry, dict) else {}
    label_id, name = item.get("id"), item.get("name")
    if not isinstance(label_id, str) or not ID_NAME.match(label_id):
        raise ValueError(f"a label id is lower case letters, digits, - and _: {label_id!r}")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"label {label_id!r} needs a display name")
    parent, description = item.get("parent"), item.get("description", "")
    if parent is not None and not isinstance(parent, str):
        raise ValueError(f"label {label_id!r}: parent is the id of another label")
    if not isinstance(description, str):
        raise ValueError(f"label {label_id!r}: description is text")  # noqa: TRY004
    deprecated = item.get("deprecated", False)
    if not isinstance(deprecated, bool):
        raise ValueError(f"label {label_id!r}: deprecated is true or false")  # noqa: TRY004
    return Label(
        label_id, name.strip(), _text_list(item.get("aliases"), label_id), parent, description,
        deprecated,
    )  # fmt: skip


def _check_parents(labels: tuple[Label, ...]) -> None:
    parents = {x.id: x.parent for x in labels}
    for x in labels:
        if x.parent is not None and x.parent not in parents:
            raise ValueError(f"label {x.id!r}: parent {x.parent!r} is not a label of the scheme")
    state: dict[str, bool] = {}  # id to "all of its parents are checked"
    for start in parents:
        path: list[str] = []
        here: str | None = start
        while here is not None and here not in state:
            state[here] = False
            path.append(here)
            here = parents[here]
        if here is not None and not state[here]:
            raise ValueError(f"the parents of label {here!r} loop back to it")
        for done in path:
            state[done] = True


def _labels(raw: object) -> tuple[Label, ...]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("the scheme needs a list of labels")
    entries = cast("list[object]", raw)
    if len(entries) > MAX_LABELS:
        raise ValueError(f"a scheme has at most {MAX_LABELS} labels, this one has {len(entries)}")
    labels = tuple(_label(entry) for entry in entries)
    if len({label.id for label in labels}) != len(labels):
        raise ValueError("a label id is used twice")
    _check_parents(labels)
    if all(x.deprecated for x in labels):
        raise ValueError("a scheme needs a label that is not deprecated")
    return labels


def _check_merge(scheme: Scheme) -> None:
    ids = {label.id for label in scheme.labels}
    for old, new in scheme.merge.items():
        end = scheme.resolve(new)
        if end not in ids or scheme.resolve(old) != end:
            raise ValueError(f"merge of {old!r} does not end at a label of the scheme")
        if old in ids:
            raise ValueError(f"{old!r} is a label of the scheme: it cannot also be merged away")


def parse_scheme(value: object) -> Scheme:
    """A ``Scheme`` from the JSON value of a scheme file.

    Raises:
        ValueError: With no labels, a label id that is not a stable lower case
            name, a repeated id, a parent that is unknown or loops, a merge that points at an unknown label or loops, or a field
            of the wrong type.
    """
    data = cast("dict[str, Any]", value) if isinstance(value, dict) else {}
    version, task = data.get("version"), data.get("task")
    guidelines, merge = data.get("guidelines", ""), data.get("merge", {})
    ok = (
        isinstance(version, int) and not isinstance(version, bool) and version >= 1
        and isinstance(task, str) and task.strip() != ""
        and isinstance(guidelines, str)
        and isinstance(merge, dict)
        and all(isinstance(v, str) for v in cast("dict[object, object]", merge).values())
    )  # fmt: skip
    if not ok:
        raise ValueError(
            "a scheme file is a JSON object with a version (whole number from 1), a task name, "
            "labels, and optional guidelines (text) and merge (old id to new id)"
        )
    scheme = Scheme(
        cast("int", version), cast("str", task).strip(), _labels(data.get("labels")),
        cast("str", guidelines), cast("dict[str, str]", merge),
    )  # fmt: skip
    _check_merge(scheme)
    return scheme


def load_scheme(path: Path) -> Scheme:
    """Read and check the scheme file at ``path`` (JSON). Raises ``ValueError`` if it is wrong."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path.name} is not JSON: {error}") from error
    return parse_scheme(value)


@dataclass(frozen=True)
class Prefill:
    """What an agent suggested for an item. v1 never writes one: the fields exist for later."""

    value: str | None = None
    model: str | None = None
    prompt: str | None = None
    score: float | None = None
    shown: bool | None = None


@dataclass(frozen=True)
class LabelLine:
    """One line of the labels file: an answer to one item.

    ``answer`` is ``accept`` (with a ``label``), ``skip`` (its own answer, no label) or ``undo``
    (no answer left). ``undo`` is true on a line written by an undo. ``ms`` is capped at 30 s.

    ``source`` says how an accepted label was picked: ``button``, ``search`` or ``recent``.
    ``query`` is the text typed in the search box and ``rank`` the 1-based place of the chosen
    label in the results for that text. Both are None for a button or a recent label picked
    with an empty box.
    """

    id: str
    input_hash: str
    task: str
    answer: Answer
    label: str | None
    by: str
    scheme: int
    at: str = field(default_factory=now)
    ms: int = 0
    prefill: Prefill | None = None
    undo: bool = False
    query: str | None = None
    rank: int | None = None
    source: str | None = None

    def __post_init__(self) -> None:
        if self.answer not in ANSWERS:
            raise ValueError(f"answer is accept, skip or undo, not {self.answer!r}")
        if (self.answer == "accept") != (self.label is not None):
            raise ValueError("an accept has a label, and a skip or an undo has none")
        if self.answer == "undo" and not self.undo:
            raise ValueError("an undo answer comes from an undo")
        if self.source is not None and self.source not in SOURCES:
            raise ValueError(f"source is {', '.join(SOURCES)}, not {self.source!r}")
        if self.rank is not None and (isinstance(self.rank, bool) or self.rank < 1):
            raise ValueError("rank is a whole number from 1")
        if self.query is not None:
            object.__setattr__(self, "query", self.query[:MAX_QUERY] or None)
        object.__setattr__(self, "ms", max(0, min(int(self.ms), MAX_MS)))

    def to_json(self) -> str:
        """The line as JSON text, without the newline."""
        fields: dict[str, object] = {
            "id": self.id,
            "input_hash": self.input_hash,
            "task": self.task,
            "answer": self.answer,
            "label": self.label,
            "by": self.by,
            "at": self.at,
            "ms": self.ms,
            "scheme": self.scheme,
            "query": self.query,
            "rank": self.rank,
            "source": self.source,
            "prefill": None
            if self.prefill is None
            else {
                "value": self.prefill.value,
                "model": self.prefill.model,
                "prompt": self.prefill.prompt,
                "score": self.prefill.score,
                "shown": self.prefill.shown,
            },
        }
        if self.undo:
            fields["undo"] = True
        return json.dumps(fields, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def parse_line(text: str) -> LabelLine:
    """A ``LabelLine`` from one line of the file. Raises ``ValueError`` if it is not one."""
    try:
        d = cast("dict[str, Any]", json.loads(text))
        pre = d.get("prefill")
        return LabelLine(
            id=str(d["id"]),
            input_hash=str(d["input_hash"]),
            task=str(d["task"]),
            answer=d["answer"],
            label=d.get("label"),
            by=str(d["by"]),
            scheme=int(d["scheme"]),
            at=str(d["at"]),
            ms=int(d.get("ms", 0)),
            prefill=None if pre is None else Prefill(**pre),
            undo=bool(d.get("undo", False)),
            query=d.get("query"),
            rank=d.get("rank"),
            source=d.get("source"),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"not a label line: {error}") from error


def append(path: Path, line: LabelLine, *, sync: bool = False) -> None:
    """Add ``line`` to the file at ``path`` with one write, newline included.

    A half-written last line (a crash cut it off) is cut away first, so the new line never joins
    it. This assumes one writer at a time. ``sync`` also flushes the file to disk.
    """
    data = (line.to_json() + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab+") as file:
        end = file.seek(0, os.SEEK_END)
        if end:
            file.seek(0)
            head = file.read()
            if not head.endswith(b"\n"):
                file.truncate(head.rfind(b"\n") + 1)
        file.write(data)  # append mode: always at the end
        file.flush()
        if sync:
            os.fsync(file.fileno())


def read_lines(path: Path) -> list[LabelLine]:
    """Every line of the file in order. [] when the file does not exist.

    The last non-empty line is ignored when it is not a whole line (a write that was cut off).
    A bad line anywhere else is damage, not a cut: it raises ``ValueError`` with its number.
    """
    if not path.is_file():
        return []
    rows = path.read_bytes().decode("utf-8", errors="replace").split("\n")
    last = max((i for i, row in enumerate(rows) if row.strip()), default=-1)
    lines: list[LabelLine] = []
    for index, row in enumerate(rows):
        if not row.strip():
            continue
        try:
            lines.append(parse_line(row))
        except ValueError as error:
            if index == last:
                break
            raise ValueError(f"{path.name} line {index + 1}: {error}") from error
    return lines


def current(path: Path, scheme: Scheme | None = None) -> dict[str, LabelLine]:
    """The answer of each id: its last line. An id whose last line is an ``undo`` has none.

    With ``scheme``, the merge map is applied to each label.
    """
    last: dict[str, LabelLine] = {}
    for line in read_lines(path):
        last[line.id] = line
    found = {k: v for k, v in last.items() if v.answer != "undo"}
    if scheme is None:
        return found
    return {
        k: replace(v, label=scheme.resolve(v.label)) if v.label is not None else v
        for k, v in found.items()
    }


def undo(path: Path, item: str, *, by: str, scheme: int, sync: bool = False) -> LabelLine | None:
    """Undo the latest answer of ``item`` by appending a line. None when it has no answer.

    The new line restores the answer before it. With none before, it is an ``undo`` line.
    Undo can be repeated: each call goes one answer further back.
    """
    stack: list[LabelLine] = []
    for line in read_lines(path):
        if line.id != item:
            continue
        if not line.undo:
            stack.append(line)
        elif stack:
            stack.pop()
    if not stack:
        return None
    top = stack[-1]
    if len(stack) > 1:
        before = stack[-2]
        new = replace(before, by=by, at=now(), ms=0, scheme=scheme, undo=True)
    else:
        new = LabelLine(
            id=item, input_hash=top.input_hash, task=top.task, answer="undo", label=None,
            by=by, scheme=scheme, undo=True,
        )  # fmt: skip
    append(path, new, sync=sync)
    return new


def input_hash(item: dict[str, Any]) -> str:
    """A short hash of the content of ``item``: the same content gives the same text."""
    text = json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def item_ids(rows: list[dict[str, Any]]) -> list[str]:
    """The ids of ``rows`` in order, as text.

    Raises:
        ValueError: If a row has no ``id`` (a text or a whole number) or two rows share one.
    """
    ids: list[str] = []
    seen: set[str] = set()
    for number, row in enumerate(rows, start=1):
        value = row.get("id")
        if isinstance(value, bool) or not isinstance(value, (str, int)) or value == "":
            raise ValueError(f"row {number} has no id: a label needs a text or whole-number id")
        text = str(value)
        if text in seen:
            raise ValueError(f"the id {text!r} is used twice (row {number})")
        seen.add(text)
        ids.append(text)
    return ids


def resume(rows: list[dict[str, Any]], answers: dict[str, LabelLine]) -> str | None:
    """The first id with no answer, or None when every item has one. A skip is an answer."""
    return next((i for i in item_ids(rows) if i not in answers), None)


@dataclass(frozen=True)
class Counts:
    """How far a labeling run has got: items labeled, skipped, and still without an answer."""

    done: int
    skipped: int
    left: int


def counts(rows: list[dict[str, Any]], answers: dict[str, LabelLine]) -> Counts:
    """The ``Counts`` of ``rows`` against ``answers``. An answer for an id not in ``rows`` is ignored."""
    done = skipped = left = 0
    for i in item_ids(rows):
        line = answers.get(i)
        if line is None:
            left += 1
        elif line.answer == "skip":
            skipped += 1
        else:
            done += 1
    return Counts(done, skipped, left)
