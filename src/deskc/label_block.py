"""A ``label`` block: a person labels the items of a data file one at a time, with number keys.

````markdown
```label
data: tweets.jsonl
scheme: tweets-scheme.json
labels: tweets-labels.jsonl
```
````

``data`` is a ``.jsonl`` data file (``add_data``): one object per line, each with a unique ``id``.
``scheme`` is a ``.json`` data file with the labels and the guidelines (see ``labels.Scheme``).
``labels`` is the answers file. It sits in ``product/docs/labels/<document>/``, not in the data
folder, so it is never copied into the page. The hub is the only program that writes it.

The page shows one item. A number key saves that label at once and shows the next item. The
browser sends the label id, never text: the hub re-reads the document, the data and the scheme
and writes a line only for an item and a label that exist.
"""

from __future__ import annotations

import html
import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import yaml

from deskc import labels as store
from deskc.data import data_files, parse_data
from deskc.reports import START

MAX_BLOCKS = 5
KEYS = ("data", "scheme", "labels", "show", "title")
BLOCK = re.compile(
    r"<pre\b[^>]*\bclass=[\"']?label[\"']?[^>]*>(.*?)</pre>", re.IGNORECASE | re.DOTALL
)
ERROR_CLASS = "deskc-label-error"
ERRORS = re.compile(rf'<p class="{ERROR_CLASS}">(.*?)</p>', re.DOTALL)
LABELS_NAME = re.compile(r"^[a-z0-9][a-z0-9.-]{0,59}\.jsonl$")
SCRIPT = Path(__file__).parent / "static" / "label.js"
LOCK = threading.Lock()  # one writer: every append of the hub goes through it


def labels_folder(data_folder: Path) -> Path:
    """The folder of the answers files of the document whose data folder is ``data_folder``."""
    return data_folder.parent.parent / "labels" / data_folder.name


@dataclass(frozen=True)
class LabelBlock:
    """One ``label`` block, checked against its files."""

    id: str
    data: str
    scheme_file: str
    labels_file: str
    show: str
    title: str
    scheme: store.Scheme
    rows: tuple[dict[str, Any], ...]

    def path(self, data_folder: Path) -> Path:
        """The answers file of the block."""
        return labels_folder(data_folder) / self.labels_file

    def row(self, item: str) -> dict[str, Any] | None:
        """The row with id ``item``, or None."""
        return next((r for r in self.rows if str(r["id"]) == item), None)

    def config(self) -> dict[str, Any]:
        """What the page needs to draw the block: no rows, those come from the data file."""
        return {
            "id": self.id,
            "data": self.data,
            "show": self.show,
            "title": self.title,
            "task": self.scheme.task,
            "version": self.scheme.version,
            "search": self.scheme.searched,
            "scheme": self.scheme_file,
            # Buttons need only id and name. A search box reads the whole scheme from its data file.
            "labels": []
            if self.scheme.searched
            else [{"id": x.id, "name": x.name} for x in self.scheme.offered],
            "guidelines": self.scheme.guidelines,
            "total": len(self.rows),
        }


def _file(spec: dict[str, Any], key: str, suffix: str, folder: Path) -> str:
    name = spec.get(key)
    if not isinstance(name, str) or not name.endswith(suffix):
        raise ValueError(f"{key}: is the name of a {suffix} data file added with add_data")
    if folder / name not in data_files(folder):
        have = ", ".join(p.name for p in data_files(folder)) or "none"
        raise ValueError(f"the document has no data file {name}. It has: {have}")
    return name


def check(spec: dict[str, Any], folder: Path) -> LabelBlock:
    """The block that ``spec`` (loaded YAML) describes. Raises ``ValueError`` with what is wrong.

    ``folder`` is the data folder of the document.
    """
    unknown = [k for k in spec if k not in KEYS]
    if unknown:
        raise ValueError(f"a label block has no option {unknown[0]}. Options: {', '.join(KEYS)}")
    data = _file(spec, "data", ".jsonl", folder)
    scheme_file = _file(spec, "scheme", ".json", folder)
    default = f"{data.removesuffix('.jsonl')}-labels.jsonl"
    labels_file = spec.get("labels", default)
    if not isinstance(labels_file, str) or not LABELS_NAME.match(labels_file):
        raise ValueError(
            "labels: is a file name of lower case letters, digits, . and -, ending .jsonl"
        )
    if labels_file == data:
        raise ValueError("labels: must not be the data file")
    rows = parse_data(data, (folder / data).read_text(encoding="utf-8"))
    items = cast("list[dict[str, Any]]", rows)
    if not items:
        raise ValueError(f"{data} has no rows")
    store.item_ids(items)
    scheme = store.parse_scheme(
        parse_data(scheme_file, (folder / scheme_file).read_text(encoding="utf-8"))
    )
    show = spec.get("show", "text")
    if not isinstance(show, str) or show not in items[0]:
        raise ValueError(f"show: the rows have no field {show!r}. Fields: {', '.join(items[0])}")
    title = spec.get("title", scheme.task)
    if not isinstance(title, str):
        raise ValueError("title: is text")  # noqa: TRY004
    return LabelBlock(
        labels_file, data, scheme_file, labels_file, show, title.strip(), scheme, tuple(items)
    )


def _load(block: str, folder: Path) -> LabelBlock:
    try:
        spec = yaml.safe_load(html.unescape(block))
    except yaml.YAMLError as error:
        raise ValueError(str(error)) from error
    if not isinstance(spec, dict):
        raise ValueError("the block is a list of key: value, starting with data: and scheme:")  # noqa: TRY004
    try:
        return check(cast("dict[str, Any]", spec), folder)
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(str(error)) from error


def blocks_of(page: str, folder: Path) -> list[LabelBlock]:
    """The label blocks of a page before they are drawn, in order. Broken or repeated ones are left out."""
    found: dict[str, LabelBlock] = {}
    for match in BLOCK.finditer(page):
        try:
            block = _load(match.group(1), folder)
        except ValueError:
            continue
        found.setdefault(block.id, block)
    return list(found.values())[:MAX_BLOCKS]


def _error(message: str) -> str:
    first = message.strip().splitlines()[0] if message.strip() else "bad block"
    return f'<p class="{ERROR_CLASS}">Label: {html.escape(first)}</p>'


def draw_labels(page: str, folder: Path) -> str:
    """``page`` with each ``label`` block drawn. A block that cannot be drawn becomes an error."""
    seen: set[str] = set()

    def one(found: re.Match[str]) -> str:
        try:
            block = _load(found.group(1), folder)
        except ValueError as error:
            return _error(str(error))
        if block.id in seen:
            return _error(f"two blocks use the answers file {block.id}: write labels: for one")
        if len(seen) >= MAX_BLOCKS:
            return _error(f"a document has at most {MAX_BLOCKS} label blocks")
        seen.add(block.id)
        text = html.escape(json.dumps(block.config(), ensure_ascii=False, separators=(",", ":")))
        return (
            f'<div class="deskc-label" tabindex="0" role="group" aria-label="Label items"'
            f' data-label="{text}"><p class="deskc-label-note">Label block: {len(block.rows)} '
            f"items, {len(block.scheme.offered)} labels. Open this document on the board to "
            "label.</p></div>"
        )

    return BLOCK.sub(one, page)


def has_label(page: str) -> bool:
    """Whether a page has a drawn label block, for the script that runs it."""
    return 'class="deskc-label"' in page


def label_errors(page: str) -> list[str]:
    """The reasons the label blocks of a drawn page could not be drawn."""
    return [html.unescape(m) for m in ERRORS.findall(page)]


def state_of(block: LabelBlock, data_folder: Path) -> dict[str, dict[str, str | None]]:
    """The answer of each answered item, as the page needs it: ``a`` (accept or skip), ``l``, ``at``.

    The merge map of the scheme is applied, so a retired label shows as the one that replaced it.
    """
    answers = store.current(block.path(data_folder), block.scheme)
    return {k: {"a": v.answer, "l": v.label, "at": v.at} for k, v in answers.items()}


def with_state(page: str, state: dict[str, dict[str, dict[str, str | None]]]) -> str:
    """``page`` with the answers of each block first, so the block resumes where the person was."""
    if not has_label(page):
        return page
    text = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    text = text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    found = START.match(page)  # after the charset, which the browser looks for early
    cut = found.end() if found else 0
    return page[:cut] + f"<script>window.deskcLabels={text};</script>" + page[cut:]


def record(  # noqa: PLR0913
    block: LabelBlock,
    data_folder: Path,
    *,
    item: str,
    answer: str,
    label: str | None,
    ms: int,
    query: str | None = None,
    rank: int | None = None,
    source: str | None = None,
) -> dict[str, str | None] | None:
    """Write the person's answer to one item of ``block`` and return the item's new state.

    ``answer`` is ``accept`` (with a ``label`` id of the scheme), ``skip`` or ``undo``. Nothing is
    written for an item that is not in the data, or a label that is not in the scheme or is
    deprecated. ``query``, ``rank`` and ``source`` say how the person found the label. The new
    state is None when the item has no answer left. Raises ``ValueError`` when refused.
    """
    row = block.row(item)
    if row is None:
        raise ValueError(f"the data has no item {item!r}")
    path = block.path(data_folder)
    version = block.scheme.version
    with LOCK:
        if answer == "undo":
            if store.undo(path, item, by="person", scheme=version) is None:
                raise ValueError("there is nothing to undo")
        else:
            if answer not in ("accept", "skip"):
                raise ValueError("answer is accept, skip or undo")
            if answer == "accept" and label not in {x.id for x in block.scheme.offered}:
                raise ValueError("that is not a label of the scheme, or it is deprecated")
            new = store.LabelLine(
                id=item,
                input_hash=store.input_hash(row),
                task=block.scheme.task,
                answer=cast("store.Answer", answer),
                label=label if answer == "accept" else None,
                by="person",
                scheme=version,
                ms=ms,
                query=query if answer == "accept" else None,
                rank=rank if answer == "accept" else None,
                source=source if answer == "accept" else None,
            )
            before = store.current(path).get(item)
            if before is None or (before.answer, before.label) != (new.answer, new.label):
                store.append(path, new)
        found = store.current(path, block.scheme).get(item)
    return None if found is None else {"a": found.answer, "l": found.label, "at": found.at}


def counts_of(block: LabelBlock, data_folder: Path) -> store.Counts:
    """How many items of ``block`` are labeled, skipped and left."""
    answers = store.current(block.path(data_folder), block.scheme)
    return store.counts(list(block.rows), answers)


IDLE_SECONDS = 120.0  # after this long with no answer a sitting is over


class Sittings:
    """Counts the answers of one sitting and says so once when it ends (one event per sitting).

    A sitting is a run of answers to one block with less than ``idle`` seconds between them. It
    ends when every item has an answer, when the person presses "Done for now", or when ``idle``
    seconds pass with no answer. ``emit`` is called once with the sitting's key and a sentence.
    A sitting with no answer left in it says nothing.
    """

    def __init__(
        self, emit: Callable[[str, str, str, str], None], idle: float = IDLE_SECONDS
    ) -> None:
        self._emit = emit
        self._idle = idle
        self._lock = threading.Lock()
        self._open: dict[tuple[str, str, str], tuple[int, store.Counts, threading.Timer]] = {}

    def touch(self, key: tuple[str, str, str], counts: store.Counts, change: int) -> None:
        """Note an answer (``change`` 1) or an undo (-1) in the sitting of ``key``.

        ``key`` is the project name, the document slug and the block id.
        """
        with self._lock:
            n, _, timer = self._open.get(key) or (0, counts, None)
            if timer is not None:
                timer.cancel()
            n = max(0, n + change)
            timer = threading.Timer(self._idle, self.end, (key, "paused"))
            timer.daemon = True
            self._open[key] = (n, counts, timer)
        if counts.left == 0:
            self.end(key, "done")
        else:
            timer.start()

    def end(self, key: tuple[str, str, str], why: str, counts: store.Counts | None = None) -> None:
        """End the sitting of ``key`` with ``why`` ("paused" or "done"), and say so once."""
        with self._lock:
            found = self._open.pop(key, None)
        if found is None:
            return
        n, last, timer = found
        timer.cancel()
        if n == 0:
            return
        c = counts or last
        words = (
            f"Labeling {why} in {key[2]}: {n} item{'s' if n != 1 else ''} this sitting. "
            f"{c.done} labeled, {c.skipped} skipped, {c.left} left."
        )
        self._emit(key[0], key[1], key[2], words)


LABEL_CSS = """<style>
.deskc-label{margin:20px 0;padding:14px 0;border-top:1px solid var(--ink,#17191b);
  border-bottom:1px solid var(--line,#c8cbc4);font:15px/1.45 var(--sans,system-ui);
  color:var(--ink,#17191b);outline:none}
.deskc-label:focus-visible{outline:2px solid var(--accent,#8c2f1b);outline-offset:4px}
.dl-head{display:flex;justify-content:space-between;gap:16px;font-size:13px;color:var(--mute,#575c5a)}
.dl-bar{height:4px;margin:6px 0 0;background:var(--line,#c8cbc4);border-radius:2px;overflow:hidden}
.dl-fill{height:100%;background:var(--ink,#17191b)}
.dl-body{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);gap:24px;margin-top:10px}
@media (max-width:640px){.dl-body{grid-template-columns:1fr}}
.dl-item{font-size:18px;line-height:1.5;white-space:pre-wrap;overflow-wrap:anywhere;min-height:4.5em;
  max-height:50vh;overflow:auto;margin:0 0 14px}
.dl-buttons{display:flex;flex-wrap:wrap;gap:8px}
.dl-buttons button{font:inherit;display:flex;gap:8px;align-items:center;padding:6px 12px;
  border:1px solid var(--ink,#17191b);border-radius:3px;background:none;color:inherit;cursor:pointer}
.dl-buttons button b{font:600 12px/1 ui-monospace,monospace;padding:3px 6px;border-radius:2px;
  background:var(--ink,#17191b);color:#fff}
.dl-buttons button[aria-pressed=true]{background:var(--ink,#17191b);color:#fff}
.dl-buttons button[aria-pressed=true] b{background:#fff;color:var(--ink,#17191b)}
.dl-skip{border-style:dashed!important}
.dl-stop{margin-left:14px;font:inherit;font-size:13px;padding:2px 10px;border:1px solid var(--line,#c8cbc4);border-radius:3px;background:none;color:inherit;cursor:pointer}
.dl-guide{position:sticky;top:8px;align-self:start;font-size:14px;color:var(--mute,#575c5a);border-left:1px solid var(--line,#c8cbc4);padding-left:16px}
.dl-guide summary{cursor:pointer;font-weight:600;color:var(--ink,#17191b)}
.dl-guide div{white-space:pre-wrap;margin-top:6px}
.dl-search{width:100%;box-sizing:border-box;font:inherit;padding:8px 10px;border:1px solid var(--line,#c8cbc4);border-radius:3px;background:none;color:inherit}
.dl-results{list-style:none;margin:6px 0;padding:0;max-height:300px;overflow:auto;border:1px solid var(--line,#c8cbc4);border-radius:3px}
.dl-results li{display:grid;grid-template-columns:4em 1fr;column-gap:10px;padding:5px 10px;cursor:pointer}
.dl-results li[aria-selected=true]{background:var(--ink,#17191b);color:#fff}
.dl-results li b{font:600 11px/1.6 ui-monospace,monospace;opacity:.7}
.dl-results li small{opacity:.7;grid-column:2;font-size:12px}
.dl-results .dl-empty{cursor:default;opacity:.7}
.dl-actions{display:flex;gap:8px}
.dl-actions button{font:inherit;font-size:13px;padding:4px 10px;border:1px dashed var(--line,#c8cbc4);border-radius:3px;background:none;color:inherit;cursor:pointer}
.dl-note{margin:10px 0 0;font-size:13px;color:var(--mute,#575c5a);min-height:1.4em}
.dl-note.dl-bad{color:#b42318}
.deskc-label-note,.deskc-label-error{color:var(--mute,#575c5a);font:13px system-ui}
.deskc-label-error{color:#9b2c1f}
@media print{.dl-buttons,.dl-note{display:none}}
</style>"""

LABEL_RUNNER = LABEL_CSS + "<script>" + SCRIPT.read_text(encoding="utf-8") + "</script>"
