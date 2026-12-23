"""The data layer: the design options and documents of one project, as files.

Both the board server (``server.py``) and the MCP server (``mcp_server.py``) use this module.
Files are the source of truth. Every write goes through a ``Project`` method, which checks the
input.

- Design: ``product/designs/<slug>.yaml`` plus one HTML file per option.
- Document: ``product/docs/<slug>.md``, markdown with an optional front matter (``title``, ``x``, ``y``),
  or ``<slug>.html``, whose first line is a ``<!-- deskc: {...} -->`` comment with the same keys.
  ``slides: true`` there shows the document as slides (see ``deskc.slides``).
- Screenshot: ``product/shots/<id>.png|jpg|webp`` plus ``<id>.yaml``. A person adds it on the board.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import json
import os
import re
import secrets
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, cast

import yaml

from deskc import label_block, prodc_docs
from deskc.asks import Ask, asks_of, draw_asks
from deskc.charts import draw_charts
from deskc.data import MAX_TOTAL, check_data_name, data_files, newest, parse_data
from deskc.declarations import declarations_html
from deskc.fonts import FONTS_CSS
from deskc.history import DiffLine, History, Version, diff_lines
from deskc.hub import state_dir
from deskc.kinds import DocumentKind, kind_of
from deskc.notebook import notebook_html, notebook_title
from deskc.pages import check_page_url
from deskc.pdf import pdf_fragment
from deskc.react import has_react
from deskc.render import MARKDOWN_CSS, markdown_html, markdown_slides
from deskc.sections import part_of
from deskc.slides import SECTION, deck_page, split_slides
from deskc.spaces import CONFIG_FILE, DECLARATIONS, ConfigError, Outside, Space, layout, listing
from deskc.spreadsheet import sheet_page, sheet_source
from deskc.tables import draw_tables
from deskc.xlsx import BOOK, book_page, book_source

MIN_WIDTH = 320
MAX_WIDTH = 2560
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
STORY_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")  # a Storybook story id
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n?", re.DOTALL)


@dataclass(frozen=True)
class Option:
    id: str
    file: str
    note: str
    state: str
    serves: tuple[str, ...]
    x: int | None = None
    y: int | None = None
    width: int | None = (
        None  # design width in CSS pixels; None shows the page as wide as the window
    )
    story: str | None = None  # catalog story id; the option has no HTML file then
    url: str | None = None  # a page of the running app; the option has no HTML file then
    error: str | None = None  # why the option is not shown: its ``url`` failed the check


@dataclass(frozen=True)
class Design:
    slug: str
    view: str
    title: str
    chosen: str | None
    options: tuple[Option, ...]
    updated: float = 0


PIN_SPACES = ("page", "frame", "image")
MAX_PIN_TEXT = 80
MAX_QUOTE = 500
MAX_CONTEXT = 40  # text kept before and after a quote, to find it again
MAX_SELECTOR = 300
MAX_PIXELS = 1_000_000


@dataclass(frozen=True)
class Pin:
    """The spot a note points at.

    ``space`` is ``page`` for an HTML option: ``x`` is a fraction of the page width, ``y`` is in
    CSS pixels from the top of the page, ``selector`` and ``text`` name the element, and ``ex``
    and ``ey`` are the spot inside that element (fractions). It is ``frame`` for a story or app
    page, which deskc cannot look into: ``x`` and ``y`` are fractions of the visible frame at
    the time of writing. ``width`` and ``height`` are the viewport in CSS pixels. It is ``image``
    for a screenshot: ``x`` and ``y`` are fractions of the picture, ``width`` and ``height`` its size.
    A comment on selected text is a ``page`` pin with the words in ``quote``, and the text around
    them in ``prefix`` and ``suffix``.
    """

    space: str
    x: float
    y: float
    width: int
    height: int
    text: str | None = None
    selector: str | None = None
    ex: float = 0.5
    ey: float = 0.5
    quote: str | None = None
    prefix: str | None = None
    suffix: str | None = None


def parse_pin(raw: object) -> Pin:
    """Return the pin in ``raw`` (a JSON object). Raise ``ValueError`` if it is not valid."""
    if not isinstance(raw, dict):
        raise ValueError("pin must be an object")  # noqa: TRY004
    data = cast("dict[str, Any]", raw)
    space = data.get("space")
    if space not in PIN_SPACES:
        raise ValueError("pin space must be page, frame or image")

    def number(key: str, low: float, high: float, default: float | None = None) -> float:
        value = data.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"pin {key} must be a number")  # noqa: TRY004
        if not low <= value <= high:
            raise ValueError(f"pin {key} must be between {low} and {high}")
        return value

    def words(key: str, limit: int) -> str | None:
        value = data.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"pin {key} must be a string")
        # A page can send half of an emoji, which cannot be written to the file.
        return value[:limit].encode(errors="replace").decode() if value else None

    selector = words("selector", MAX_SELECTOR + 1)
    if selector and len(selector) > MAX_SELECTOR:
        selector = None  # a cut selector could match another element
    return Pin(
        space,
        round(number("x", 0, 1), 4),
        round(number("y", 0, MAX_PIXELS if space == "page" else 1), 4),
        round(number("width", 1, MAX_PIXELS)),
        round(number("height", 1, MAX_PIXELS)),
        words("text", MAX_PIN_TEXT),
        selector,
        round(number("ex", 0, 1, 0.5), 4),
        round(number("ey", 0, 1, 0.5), 4),
        *(
            words(key, limit) if space == "page" else None
            for key, limit in (
                ("quote", MAX_QUOTE),
                ("prefix", MAX_CONTEXT),
                ("suffix", MAX_CONTEXT),
            )
        ),
    )


@dataclass(frozen=True)
class Note:
    """One event in ``product/notes.jsonl``: a note, a choice, or the agent's answer to one.

    ``author`` is ``person`` or ``agent``. ``kind`` is ``note``, ``changes`` (changes wanted) and
    ``choice`` for a person, ``reply`` and ``handled`` for the agent. ``ref`` is the id of the
    event that a ``reply`` or ``handled`` answers. ``pin`` is the spot a person's note points at.
    ``slide`` is the slide the person was on, counted from 1, for a document shown as slides.
    ``unfindable`` says the quoted words were not in the page's source when the note was written,
    as with words in a drawn diagram, so their absence later says nothing. An ``answer`` is a
    person's answer to a question of the document: ``ask`` is the question, ``ask_id`` its id, and
    ``text`` the chosen options, one per line. A ``labeling`` event says a labeling sitting ended
    (the person paused, went quiet for two minutes, or finished); its ``text`` has the counts.
    """

    id: str
    at: str
    target: str
    author: str
    kind: str
    text: str
    ref: str | None = None
    pin: Pin | None = None
    slide: int | None = None
    unfindable: bool = False
    ask: str | None = None
    ask_id: str | None = None

    def as_event(self) -> dict[str, Any]:
        """The note as an agent reads it. ``pin`` and ``slide`` are there only when set."""
        out = asdict(self)
        del out["unfindable"]
        if self.ask is None:
            del out["ask"], out["ask_id"]
        else:
            out["choices"] = self.text.split("\n") if self.text else []
        if self.slide is None:
            del out["slide"]
        if self.pin is None:
            del out["pin"]
        elif self.pin.space != "page":
            out["pin"] = {k: out["pin"][k] for k in ("space", "x", "y", "width", "height")}
        else:
            quoted = ("quote", "prefix", "suffix")
            out["pin"] = {k: v for k, v in out["pin"].items() if v is not None or k not in quoted}
        if self.pin and self.pin.space == "frame":
            out["pin"]["accuracy"] = "position in the visible frame; wrong if the page was scrolled"
        return out


PERSON_KINDS = ("note", "changes", "choice", "image", "answer", "labeling")
AGENT_KINDS = ("reply", "handled")
MAX_NOTE = 2000
MAX_SLIDE = 1000


RESERVED_SLUGS = ("doc", "shot")  # a note target starts with one of these or a design name
MAX_SHOT_BYTES = 10 * 1024 * 1024
MAX_SHOT_SIDE = 30_000
SHOT_FILE = re.compile(r"^[a-z0-9-]+\.(png|jpg|webp)$")
ASSET_FILE = re.compile(r"^[a-z0-9-]+/[a-z0-9-]+\.(png|jpg|webp)$")  # <document>/<picture>


@dataclass(frozen=True)
class Shot:
    """A screenshot a person pasted or dropped on the board. ``file`` is in ``product/shots``."""

    id: str
    file: str
    width: int
    height: int
    created: str
    x: int
    y: int


def image_extension(data: bytes) -> str:
    """The file extension for the picture in ``data``, read from its first bytes.

    Only PNG, JPEG and WebP. Anything else, SVG included (it can carry script), raises
    ``ValueError``.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise ValueError("the image must be PNG, JPEG or WebP")


@dataclass(frozen=True)
class Document:
    """A page to read. ``format`` is its kind (see ``deskc.kinds``).

    ``changed`` says the agent rewrote it since the person last read it. ``slides`` says it is
    shown one slide at a time. ``updated`` is when its text last changed, in seconds since 1970.
    ``group`` names the set of documents it belongs to, such as ``launch-plan``. ``space`` names
    the folder of ``deskc.toml`` it is read from, and then ``read_only`` is true: the agent
    cannot change it.
    """

    slug: str
    title: str
    x: int | None = None
    y: int | None = None
    format: DocumentKind = DocumentKind.MARKDOWN
    changed: bool = False
    slides: bool = False
    updated: float = 0
    group: str | None = None
    space: str | None = None
    read_only: bool = False


def check_name(kind: str, value: str) -> str:
    """Return ``value`` if it is a safe file name part. Raise ``ValueError`` if not."""
    if not NAME.match(value):
        raise ValueError(f"{kind} must be lowercase letters, digits and dashes: {value!r}")
    return value


def write_atomic(path: Path, text: str) -> None:
    """Write a file in one step, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    """Return the front matter (as a dict) and the body of a document.

    A document that starts with a ``---`` line and has no settings between it and the next one
    keeps those lines as text.
    """
    m = FRONT_MATTER.match(text)
    if not m:
        return {}, text
    try:
        meta: Any = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        return {}, text
    if meta is not None and not isinstance(meta, dict):
        return {}, text
    return cast("dict[str, Any]", meta or {}), text[m.end() :]


def join_front_matter(meta: dict[str, Any], body: str) -> str:
    if not meta:
        # Empty settings, so a body that starts like settings is not read as them.
        return f"---\n{{}}\n---\n{body}" if FRONT_MATTER.match(body) else body
    return f"---\n{yaml.safe_dump(meta, sort_keys=False).strip()}\n---\n{body}"


@dataclass(frozen=True)
class Problem:
    """A file of the board that cannot be read, and why."""

    file: str
    error: str


def _option_url(raw: object) -> tuple[str | None, str | None]:
    """The ``url`` of an option if a frame may show it, else ``None`` and the reason."""
    if raw is None:
        return None, None
    try:
        return check_page_url(str(raw)), None
    except ValueError as exc:
        return None, str(exc)


def load_design(path: Path) -> Design:
    """Read one design YAML file into a ``Design``.

    An option whose ``url`` fails ``check_page_url`` keeps no ``url`` and carries ``error``: the
    board shows the error and draws no frame. Raises ``ValueError`` when the file has no ``view``
    or is not a design.
    """
    try:
        loaded: Any = yaml.safe_load(path.read_text())
    except yaml.YAMLError as exc:
        raise ValueError(f"not a design: {exc!r}") from exc
    raw = cast("dict[str, Any]", loaded if isinstance(loaded, dict) else {})
    if not isinstance(raw.get("view"), str) or not raw["view"]:
        raise ValueError("the file needs a text `view`")
    try:
        options = tuple(_read_option(raw, o) for o in cast("list[Any]", raw["options"] or []))
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"not a design: {exc!r}") from exc
    return Design(path.stem, raw["view"], raw.get("title", path.stem), raw.get("chosen"), options)


def _read_option(raw: dict[str, Any], o: dict[str, Any]) -> Option:
    """One option of a design file. The ``url`` is checked here, so no caller can skip it."""
    url, error = _option_url(o.get("url"))
    return Option(
        id=o["id"],
        file=o.get("file", ""),
        note=o.get("note", ""),
        state="chosen" if raw.get("chosen") == o["id"] else o.get("state", "proposed"),
        serves=tuple(o.get("serves", ())),
        x=o.get("x"),
        y=o.get("y"),
        width=o.get("width"),
        story=o.get("story"),
        url=url,
        error=error,
    )


HTML_META = re.compile(r"\A<!-- deskc: (\{.*?\}) -->\n")
H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
FULL_PAGE = re.compile(r"\s*<(!doctype|html)\b", re.IGNORECASE)


MATCH_LINE_WIDTH = 80


def match_lines(
    text: str, find: str, *, within: tuple[int, int] | None = None, shown: int = 10
) -> str:
    """The line number and text of each match of ``find``, to add to an error (DK-22).

    Returns an empty string when ``find`` is empty or does not match. ``within`` limits the
    search to a range of characters, and the line numbers are still those of ``text``. A line
    longer than 80 characters is cut, and so is a list of more than ``shown`` matches.
    """
    start, end = within or (0, len(text))
    starts: list[int] = []
    at = text.find(find, start, end) if find else -1
    while at != -1:
        starts.append(at)
        at = text.find(find, at + 1, end)
    lines = text.split("\n")
    rows: list[str] = []
    for found in starts[:shown]:
        number = text.count("\n", 0, found)
        line = lines[number].strip()
        if len(line) > MATCH_LINE_WIDTH:
            line = line[: MATCH_LINE_WIDTH - 3] + "..."
        rows.append(f"  line {number + 1}: {line}")
    if len(starts) > shown:
        rows.append(f"  and {len(starts) - shown} more")
    return "\n" + "\n".join(rows) if rows else ""


def split_document(path: Path) -> tuple[dict[str, Any], str]:
    """The settings and the body of a markdown or HTML document file."""
    kind = kind_of(path)
    if kind is DocumentKind.PDF:
        return {}, pdf_fragment()
    if kind is DocumentKind.TABLE:
        return {"width": "full"}, book_page(path) if path.suffix == BOOK else sheet_page(path)
    text = path.read_text()
    if kind is DocumentKind.NOTEBOOK:
        return {}, notebook_html(text, strict=True)
    if kind is not DocumentKind.HTML:
        return split_front_matter(text)
    m = HTML_META.match(text)
    return (json.loads(m.group(1)), text[m.end() :]) if m else ({}, text)


def join_document(path: Path, meta: dict[str, Any], body: str) -> str:
    if kind_of(path) is not DocumentKind.HTML:
        return join_front_matter(meta, body)
    # An escaped ">" cannot end the comment early.
    return (
        f"<!-- deskc: {json.dumps(meta).replace('>', chr(92) + 'u003e')} -->\n{body}"
        if meta
        else body
    )


def load_document(path: Path) -> Document:
    kind = kind_of(path)
    if kind is DocumentKind.PDF:
        title = path.stem.replace("-", " ").replace("_", " ")
        return Document(path.stem, title, format=kind, updated=path.stat().st_mtime)
    if kind is DocumentKind.TABLE:
        return Document(path.stem, path.name, format=kind, updated=path.stat().st_mtime)
    if kind is DocumentKind.NOTEBOOK:
        title = notebook_title(path.read_text()) or path.stem
        return Document(path.stem, title, format=kind, updated=path.stat().st_mtime)
    meta, body = split_document(path)
    if kind is DocumentKind.HTML:
        found = H1.search(body)
        first = html.unescape(re.sub(r"<[^>]+>", "", found.group(1))).strip() if found else ""
    else:
        first = next((ln[2:].strip() for ln in body.splitlines() if ln.startswith("# ")), "")
    title = meta.get("title", first or path.stem)
    slides = bool(meta.get("slides"))
    updated = path.stat().st_mtime
    group = meta.get("group")
    return Document(
        path.stem,
        title,
        meta.get("x"),
        meta.get("y"),
        kind,
        slides=slides,
        updated=updated,
        group=group if isinstance(group, str) and NAME.match(group) else None,
    )


# The reading width of a document: ``width`` in its settings. A reader's own choice wins.
WIDTHS = {"narrow": "580px", "normal": "700px", "wide": "980px", "full": "none"}

PAGE_CSS = """
html{
  --text:17px; --measure:700px; --pad:clamp(16px,5vw,56px); --lead:1.68; --hw:600;
  --serif:"Source Serif 4",Charter,"Iowan Old Style","Palatino Linotype",Georgia,serif;
  --sans:Inter,system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans","Liberation Sans",Arial,sans-serif;
  --font:var(--sans); --head:var(--serif); --tf:var(--sans); --table:.88em;
  --mono:"JetBrains Mono",ui-monospace,"SF Mono","Cascadia Mono","DejaVu Sans Mono","Liberation Mono",Menlo,Consolas,monospace;
  --ink:#17191b; --mute:#575c5a; --line:#c8cbc4; --faint:#dcded8; --soft:#e9ebe6; --accent:#8c2f1b;
  --paper:#f3f4f1;
  overscroll-behavior-x:contain;
}
html[data-style=serif]{--font:var(--serif); --text:19px; --lead:1.62; --table:.76em}
html[data-style=editorial]{--font:Newsreader,Charter,Georgia,serif; --head:var(--font); --tf:var(--font);
  --text:21px; --lead:1.55; --table:.82em}
body{font:calc(var(--text)*var(--scale,1))/var(--lead) var(--font);color:var(--ink);background:var(--paper);
  margin:0 auto;max-width:var(--measure);padding:44px var(--pad) 80px;text-rendering:optimizeLegibility;
  counter-reset:table figure}
h1,h2,h3,h4{font-family:var(--head);line-height:1.25;margin:2em 0 .5em;font-weight:var(--hw);text-wrap:balance}
h1{font-size:2.2em;line-height:1.12;letter-spacing:-.015em;margin:0 0 .6em}
html[data-style=editorial] h1{font-size:2.5em;line-height:1.08}
h2{font-size:1.3em;margin-top:2.2em}
:is(h1,h2,h3,h4,h5,h6)~h2:not(.deskc-head){border-top:1px solid var(--faint);padding-top:.8em}
h3{font-size:1.12em;font-style:italic;font-weight:500;margin-top:1.8em;margin-bottom:.4em}
h4{font-size:1em;font-style:italic;font-weight:500;margin-top:1.5em;margin-bottom:.4em}
p,ul,ol,dl{margin:0 0 1em}
p{hanging-punctuation:first}
:where(h1)+p{font-size:1.08em}
ul,ol{padding-left:1.5em} li{margin:.3em 0} li::marker{color:var(--mute)}
:where(li)>p{margin:.3em 0}
a{color:inherit;text-decoration-color:var(--mute);text-decoration-thickness:1px;text-underline-offset:.15em}
a:hover{color:var(--accent);text-decoration-color:var(--accent)}
strong{font-weight:650}
code,pre,kbd{font-family:var(--mono);font-size:.84em}
code{background:none;border:0;padding:0}
pre{background:none;border:0;border-top:1px solid var(--line);border-bottom:1px solid var(--line);
  border-radius:0;padding:12px 0;overflow:auto;line-height:1.5;margin:1.4em 0;overscroll-behavior-x:contain}
:where(pre) code{font-size:inherit}
blockquote{margin:1.6em 0 1.6em 2em;padding:0;border:0;font-style:italic;position:relative}
blockquote::before{content:"\\201C";position:absolute;left:-.55em;top:-.18em;font-size:2.6em;line-height:1;
  color:var(--mute);font-style:normal}
hr{border:0;border-top:1px solid var(--line);margin:2.5em 0}
img,svg,canvas,video{max-width:100%} img,video{height:auto}
figure{margin:2em 0;text-align:center}
figcaption,caption{font:var(--table)/1.4 var(--tf);color:var(--ink);text-align:left}
figcaption{margin-top:.6em}
figcaption.numbered::before{counter-increment:figure;content:"Figure " counter(figure) ". ";font-weight:650;color:var(--ink)}
table{display:block;width:max-content;max-width:100%;overflow-x:auto;border-collapse:collapse;
  margin:1.8em auto;font:var(--table)/1.45 var(--tf);font-variant-numeric:tabular-nums lining-nums;overscroll-behavior-x:contain}
caption{caption-side:top;padding-bottom:.7em}
caption.numbered::before{counter-increment:table;content:"Table " counter(table) ". ";font-weight:650;color:var(--ink)}
th,td{border:0;border-bottom:1px solid var(--faint);padding:.45em 1.4em .45em 0;text-align:left;vertical-align:top}
thead th{font-weight:600;white-space:nowrap;border-top:1.6px solid var(--ink);border-bottom:1px solid var(--ink)}
tbody tr:last-child td{border-bottom:1.6px solid var(--ink)}
.deskc-table-scroll,.deskc-react,.nb-box,.nb-body,.sheet-tabs{overscroll-behavior-x:contain}
@page{margin:20mm 27mm 22mm;
  @bottom-center{content:counter(page) " / " counter(pages);font:9pt system-ui,sans-serif;color:#575c5a}}
@media print{
  html,body{background:#fff}
  body{max-width:none;padding:0;font-size:11pt;line-height:1.55}
  h1{font-size:22pt} h2{font-size:15pt} h3{font-size:12.5pt}
  h1,h2,h3,h4{break-after:avoid} p{orphans:3;widows:3}
  .markdown-alert{break-inside:avoid}
  table{display:table;width:auto;max-width:100%;overflow:visible;font-size:9.5pt;break-inside:auto}
  thead{display:table-header-group} tr,li,blockquote{break-inside:avoid}
  pre{white-space:pre-wrap;break-inside:auto;font-size:8.5pt}
  figure{break-inside:avoid} img,svg{max-height:110mm}
}
"""

PAGE = (
    """<!doctype html><meta charset="utf-8">"""
    f'<link rel="stylesheet" href="{FONTS_CSS}">'
    "<style>"
    + PAGE_CSS.replace("{", "{{").replace("}", "}}")
    + MARKDOWN_CSS.replace("{", "{{").replace("}", "}}")
    + """</style>{look}{body}"""
)


def page_of(body: str, meta: dict[str, Any]) -> str:
    """``body`` in the default page. ``meta['width']`` sets how wide the text runs."""
    width = WIDTHS.get(str(meta.get("width")))
    look = f"<style>html{{--measure:{width}}}</style>" if width else ""
    return PAGE.format(body=body, look=look)


def _apply_settings(
    meta: dict[str, Any],
    *,
    title: str | None,
    group: str | None,
    width: str | None,
    slides: bool | None,
) -> None:
    """Change a document's settings in ``meta``: None keeps one, "" takes it out."""
    if title:
        meta["title"] = title
    if group is not None:
        meta.pop("group", None)
        if group:
            meta["group"] = check_name("group", group)
    if width is not None:
        meta.pop("width", None)
        if width:
            if width not in WIDTHS:
                raise ValueError(f"width is one of {', '.join(WIDTHS)}")
            meta["width"] = width
    if slides is not None:
        meta.pop("slides", None)
        if slides:
            meta["slides"] = True


def _fragment(path: Path, meta: dict[str, Any], body: str) -> str:
    """The HTML of a document's text, before its table and ask blocks are drawn."""
    if meta.get("slides"):
        return (
            body
            if kind_of(path) is not DocumentKind.MARKDOWN
            else markdown_slides(split_slides(body))
        )
    return body if kind_of(path) is not DocumentKind.MARKDOWN else markdown_html(body)


def document_asks(path: Path) -> list[Ask]:
    """The questions a document asks, as the page draws them."""
    meta, body = split_document(path)
    return asks_of(_fragment(path, meta, body))


def document_labels(path: Path, folder: Path) -> list[label_block.LabelBlock]:
    """The label blocks a document has, checked against the data files in ``folder``."""
    meta, body = split_document(path)
    return label_block.blocks_of(_fragment(path, meta, body), folder)


def render_page(path: Path, data: Path | None = None, look: str = "") -> str:
    """A document file as a full HTML page. ``data`` is where its data files are.

    ``look`` is the look of its space. ``"declarations"`` draws markdown declarations as cards.
    """
    folder = data or path.parent / "data" / path.stem
    meta, body = split_document(path)

    def draw(fragment: str) -> str:
        return draw_asks(
            label_block.draw_labels(draw_charts(draw_tables(fragment, folder), folder), folder)
        )

    if meta.get("slides"):
        return deck_page(draw(_fragment(path, meta, body)))
    if kind_of(path) is not DocumentKind.MARKDOWN:
        if FULL_PAGE.match(body):
            return draw(body)
        if not H1.search(body):
            body = f"<h1>{html.escape(load_document(path).title)}</h1>\n{body}"
        return page_of(draw(body), meta)
    if look == DECLARATIONS:
        return page_of(draw(declarations_html(body)), meta)
    return page_of(draw(_fragment(path, meta, body)), meta)


class _Words(HTMLParser):
    """The text of a page without its scripts and styles."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:  # noqa: ARG002
        self.hidden += tag in ("script", "style")

    def handle_endtag(self, tag: str) -> None:
        self.hidden -= self.hidden > 0 and tag in ("script", "style")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def page_words(page: str) -> str:
    """The words of a page with no spaces, so a quote is found however its lines break."""
    parser = _Words()
    parser.feed(page)
    parser.close()
    return "".join("".join(parser.parts).split())


def check_spot(target: str, kind: str, pin: Pin | None, slide: int | None) -> None:
    """Raise ``ValueError`` if a note's pin or slide does not fit its card and kind."""
    if pin and kind not in ("note", "changes"):
        raise ValueError("only a note can have a pin")
    if pin and (pin.space == "image") != target.startswith("shot/"):
        raise ValueError("an image pin belongs to a screenshot")
    if pin and pin.space == "frame" and target.startswith("doc/"):
        raise ValueError("a pin on a document points at its page")
    if slide is not None and not (target.startswith("doc/") and 1 <= slide <= MAX_SLIDE):
        raise ValueError("slide must be a slide number of a document")


def _stamp(out: dict[str, float], name: str, path: Path) -> None:
    """Note when ``path`` last changed. A file that has gone since it was listed gets no entry."""
    with contextlib.suppress(OSError):
        out[name] = path.stat().st_mtime


@dataclass(frozen=True)
class Project:
    """One project folder: its name on the hub and its ``product/`` files."""

    name: str
    root: Path

    @property
    def designs(self) -> Path:
        return self.root / "product" / "designs"

    @property
    def docs(self) -> Path:
        return self.root / "product" / "docs"

    @property
    def shots(self) -> Path:
        return self.root / "product" / "shots"

    def has_content(self) -> bool:
        """Whether there is a design, document or screenshot. An empty project needs no board."""
        found = (
            self.designs.glob("*.yaml"),
            self.docs.glob("*.md"),
            self.docs.glob("*.html"),
            self.shots.glob("*.yaml"),
        )
        return any(any(paths) for paths in found) or bool(self.outside())

    # ---------- files of the repository (deskc.toml) ----------

    def _own_slugs(self) -> set[str]:
        return {p.stem for p in (*self.docs.glob("*.md"), *self.docs.glob("*.html"))}

    def outside(self) -> dict[str, Outside]:
        """The files of the repository that ``deskc.toml`` shows as documents, by id."""
        found = {o.id: o for o in listing(self.root, self._own_slugs())[1]}
        taken = {*found, *self._own_slugs()}
        for o in prodc_docs.sync(self.root, self.prodc_folder):
            if o.id not in taken:
                found[o.id] = o
        return found

    @property
    def prodc_folder(self) -> Path:
        """Where the pages made from the prodc files are kept: the hub's state, not the repository."""
        return prodc_docs.state_folder(state_dir(), self.name, self.root)

    def spaces_problem(self) -> str | None:
        """What is wrong in ``deskc.toml``, or None."""
        return listing(self.root, self._own_slugs())[0]

    def spaces_info(self) -> dict[str, Any]:
        """What the board draws of the spaces: the problem, the folders and the found ones."""
        try:
            lay = layout(self.root)
        except ConfigError as exc:
            return {"problem": str(exc), "spaces": [], "found": [], "suggest": [], "enabled": True}

        def row(space: Space) -> dict[str, object]:
            return {
                "name": space.name,
                "path": space.path,
                "include": list(space.include),
                "recent": space.recent,
            }

        made: list[dict[str, object]] = []
        if prodc_docs.sync(self.root, self.prodc_folder):
            made.append(
                {"name": prodc_docs.SPACE, "path": "prodc files", "include": [], "recent": False}
            )
        return {
            "problem": None,
            "spaces": [row(s) for s in lay.spaces if s not in lay.found] + made,
            "found": [row(s) for s in lay.found],
            "suggest": list(lay.suggest[:50]),
            "enabled": lay.discover.enabled,
        }

    def _own(self, slug: str) -> None:
        """Raise ``ValueError`` if ``slug`` is a file of the repository: the agent cannot change it."""
        if slug in self.outside():
            raise ValueError(
                f"{slug!r} is read-only: it is a file of this repository, listed in {CONFIG_FILE} or found by deskc"
            )

    # ---------- screenshots ----------

    def shot_path(self, shot_id: str) -> Path:
        return self.shots / f"{check_name('screenshot', shot_id)}.yaml"

    def load_shots(self) -> list[Shot]:
        """Every screenshot, oldest first."""
        found = (Shot(**yaml.safe_load(p.read_text())) for p in self.shots.glob("*.yaml"))
        return sorted(found, key=lambda s: (s.created, s.id))

    def add_shot(self, data: bytes, width: int, height: int, x: int, y: int) -> tuple[Shot, Note]:
        """Save a person's screenshot and log the ``image`` event for the agent.

        The folder gets a ``.gitignore``: a screenshot can show private data, so it is not
        committed unless the person removes that file.
        """
        extension = image_extension(data)
        if len(data) > MAX_SHOT_BYTES:
            raise ValueError("the image is larger than 10 MB")
        if not (1 <= width <= MAX_SHOT_SIDE and 1 <= height <= MAX_SHOT_SIDE):
            raise ValueError("bad image size")
        self.shots.mkdir(parents=True, exist_ok=True)
        ignore = self.shots / ".gitignore"
        if not ignore.exists():
            ignore.write_text(
                "# Screenshots can show private data. Remove this file to commit them.\n*\n"
            )
        shot_id = secrets.token_hex(4)
        created = datetime.now(UTC).isoformat(timespec="seconds")
        shot = Shot(shot_id, f"{shot_id}.{extension}", width, height, created, x, y)
        (self.shots / shot.file).write_bytes(data)
        write_atomic(self.shot_path(shot_id), yaml.safe_dump(asdict(shot), sort_keys=False))
        return shot, self.add_note(f"shot/{shot_id}", "person", "image", "")

    def move_shot(self, shot_id: str, x: int, y: int) -> None:
        """Write the ``x`` and ``y`` of a screenshot."""
        raw = yaml.safe_load(self.shot_path(shot_id).read_text())
        raw["x"], raw["y"] = x, y
        write_atomic(self.shot_path(shot_id), yaml.safe_dump(raw, sort_keys=False))

    def remove_shot(self, shot_id: str) -> None:
        """Delete a screenshot. Its open events no longer wait for the agent."""
        path = self.shot_path(shot_id)
        name = str(yaml.safe_load(path.read_text())["file"])
        if SHOT_FILE.match(name):
            (self.shots / name).unlink(missing_ok=True)
        path.unlink()

    def event(self, note: Note) -> dict[str, Any]:
        """``note`` as an event. For a screenshot, ``path`` is the image file to read.

        ``quote_found`` is there, and False, when the quoted words are no longer in the page.
        """
        out = note.as_event()
        if self.quote_lost(note):
            out["quote_found"] = False
        kind, _, shot_id = note.target.partition("/")
        if kind == "shot" and self.target_exists(note.target):
            raw = yaml.safe_load(self.shot_path(shot_id).read_text())
            out["path"] = str(self.shots / raw["file"])
        return out

    def design_path(self, slug: str) -> Path:
        return self.designs / f"{check_name('design', slug)}.yaml"

    def load_designs(self) -> list[Design]:
        """The designs that can be read. One bad file is left out: see ``design_problems``."""
        return self.read_designs()[0]

    def design_problems(self) -> list[Problem]:
        """The design files that cannot be read, each with its error."""
        return self.read_designs()[1]

    def read_designs(self) -> tuple[list[Design], list[Problem]]:
        """Every design that reads, and a ``Problem`` for each file that does not."""
        designs: list[Design] = []
        problems: list[Problem] = []
        for p in sorted(self.designs.glob("*.yaml")):
            try:
                designs.append(self._aged(load_design(p), p))
            except ValueError as exc:
                problems.append(Problem(f"designs/{p.name}", str(exc)))
            except OSError:
                continue  # went away while it was read
        return designs, problems

    def _aged(self, design: Design, path: Path) -> Design:
        """``design`` with ``updated``: the newest change of its YAML file or option files."""
        times = [path.stat().st_mtime]
        for option in design.options:
            with contextlib.suppress(OSError):
                if option.file:
                    times.append((self.designs / option.file).stat().st_mtime)
        return replace(design, updated=max(times))

    def _save_design(self, slug: str, raw: dict[str, Any]) -> None:
        write_atomic(self.design_path(slug), yaml.safe_dump(raw, sort_keys=False))

    def choose(self, slug: str, option_id: str) -> Note:
        """Record the person's choice: ``chosen`` and the state of every option."""
        raw = yaml.safe_load(self.design_path(slug).read_text())
        if option_id not in [o["id"] for o in raw["options"]]:
            raise KeyError(option_id)
        raw["chosen"] = option_id
        for o in raw["options"]:
            o["state"] = "chosen" if o["id"] == option_id else "rejected"
        self._save_design(slug, raw)
        return self.add_note(f"{slug}/{option_id}", "person", "choice", "")

    def move_option(self, slug: str, option_id: str, x: int, y: int) -> None:
        """Write the ``x`` and ``y`` of one option."""
        raw = yaml.safe_load(self.design_path(slug).read_text())
        for o in raw["options"]:
            if o["id"] == option_id:
                o["x"], o["y"] = x, y
                self._save_design(slug, raw)
                return
        raise KeyError(option_id)

    def propose_option(  # noqa: PLR0913 (mirrors the tool's arguments)
        self,
        slug: str,
        option_id: str,
        page: str,
        note: str,
        serves: tuple[str, ...] = (),
        view: str | None = None,
        title: str | None = None,
        width: int | None = None,
    ) -> None:
        """Add or replace one option of a design: write its HTML page and its YAML entry.

        ``view`` and ``title`` are required when the design does not exist yet. The state of an
        option is ``proposed`` here: only a person chooses. ``width`` is the design width in CSS
        pixels (320 to 2560). Replacing an option without ``width`` keeps the stored one.
        """
        check_name("option id", option_id)
        if "<" not in page:
            raise ValueError("page must be HTML")
        file = f"{slug}/{option_id}.html"
        self._upsert(slug, {"id": option_id, "file": file}, note, serves, view, title, width)
        write_atomic(self.designs / file, page)

    def propose_story_option(  # noqa: PLR0913 (mirrors the tool's arguments)
        self,
        slug: str,
        option_id: str,
        story: str,
        note: str,
        serves: tuple[str, ...] = (),
        view: str | None = None,
        title: str | None = None,
        width: int | None = None,
    ) -> None:
        """Add or replace one option that shows a story of the project's component catalog.

        The option has no HTML file: the board points a frame at the catalog's server. ``story``
        is the id that ``list_stories`` returns.
        """
        check_name("option id", option_id)
        if not STORY_ID.match(story):
            raise ValueError(f"not a story id: {story!r}")
        self._upsert(slug, {"id": option_id, "story": story}, note, serves, view, title, width)

    def propose_url_option(  # noqa: PLR0913 (mirrors the tool's arguments)
        self,
        slug: str,
        option_id: str,
        url: str,
        note: str,
        serves: tuple[str, ...] = (),
        view: str | None = None,
        title: str | None = None,
        width: int | None = None,
    ) -> None:
        """Add or replace one option that shows a page of the running app.

        The option has no HTML file: the board points a frame at ``url``, which must be on this
        computer (see ``deskc.pages``).
        """
        check_name("option id", option_id)
        self._upsert(
            slug, {"id": option_id, "url": check_page_url(url)}, note, serves, view, title, width
        )

    def _upsert(  # noqa: PLR0913 (the shared part of the proposals)
        self,
        slug: str,
        entry: dict[str, Any],
        note: str,
        serves: tuple[str, ...],
        view: str | None,
        title: str | None,
        width: int | None,
    ) -> None:
        if width is not None and (isinstance(width, bool) or not MIN_WIDTH <= width <= MAX_WIDTH):
            raise ValueError(f"width must be a whole number from {MIN_WIDTH} to {MAX_WIDTH}")
        path = self.design_path(slug)
        raw: dict[str, Any]
        if path.exists():
            raw = yaml.safe_load(path.read_text())
        elif view and slug in RESERVED_SLUGS:
            raise ValueError(f"a design cannot be named {slug!r}")
        elif view:
            raw = {"view": view, "title": title or slug, "chosen": None, "options": []}
        else:
            raise ValueError(f"design {slug!r} does not exist: pass view (and title) to create it")
        entry.update({"note": note, "state": "proposed", "serves": list(serves)})
        if width is not None:
            entry["width"] = width
        for i, o in enumerate(raw["options"]):
            if o["id"] == entry["id"]:
                kept = ("x", "y") if width is not None else ("x", "y", "width")
                entry.update({k: o[k] for k in kept if k in o})
                entry["state"] = o.get("state", "proposed")
                raw["options"][i] = entry
                break
        else:
            raw["options"].append(entry)
        self._save_design(slug, raw)

    # ---------- notes: feedback between the person and the agent ----------

    @property
    def notes_path(self) -> Path:
        return self.root / "product" / "notes.jsonl"

    def target_exists(self, target: str) -> bool:
        """Whether ``target`` (``design/option``, ``doc/slug`` or ``shot/id``) names something on the board."""
        kind, _, rest = target.partition("/")
        if kind == "shot":
            return bool(NAME.match(rest)) and self.shot_path(rest).exists()
        if kind == "doc":
            return bool(NAME.match(rest)) and self.doc_path(rest).exists()
        if not NAME.match(kind) or not NAME.match(rest) or not self.design_path(kind).exists():
            return False
        raw = yaml.safe_load(self.design_path(kind).read_text())
        return any(o["id"] == rest for o in raw["options"])

    def quote_lost(self, note: Note) -> bool:
        """Whether the words a comment quotes are no longer in its page.

        False when deskc cannot tell: the page may write its words with a script.
        """
        if note.unfindable or not (note.pin and note.pin.quote):
            return False
        return self.target_exists(note.target) and self._has_quote(note.target, note.pin) is False

    def _has_quote(self, target: str, pin: Pin) -> bool | None:
        """Whether the page's source has the quoted words. None when deskc cannot tell."""
        kind, _, rest = target.partition("/")
        path = self.doc_path(rest) if kind == "doc" else self.designs / kind / f"{rest}.html"
        if not pin.quote or not path.exists():
            return None
        if kind_of(path) is DocumentKind.PDF:
            return None  # its words are drawn by the page, not written in the file
        if kind_of(path) is DocumentKind.HTML and "<script" in path.read_text().lower():
            return None
        page = self.render_document(rest) if kind == "doc" else path.read_text()
        return "".join(pin.quote.split()) in page_words(page)

    def add_note(  # noqa: PLR0913
        self,
        target: str,
        author: str,
        kind: str,
        text: str,
        ref: str | None = None,
        *,
        pin: Pin | None = None,
        slide: int | None = None,
        ask: Ask | None = None,
    ) -> Note:
        """Append one event to the notes log and return it.

        The log is append-only, so the hub and an agent can write at the same time without losing
        each other's events.
        """
        allowed = PERSON_KINDS if author == "person" else AGENT_KINDS if author == "agent" else ()
        if kind not in allowed:
            raise ValueError(f"a {author} cannot write a {kind!r} event")
        text = text.strip()
        if kind in ("note", "changes") and not text:
            raise ValueError("text is empty")
        if len(text) > MAX_NOTE:
            raise ValueError(f"text is longer than {MAX_NOTE} characters")
        if not self.target_exists(target):
            raise ValueError(f"unknown target {target!r}: use design/option or doc/slug")
        check_spot(target, kind, pin, slide)
        note = Note(
            secrets.token_hex(4),
            datetime.now(UTC).isoformat(timespec="seconds"),
            target,
            author,
            kind,
            text,
            ref,
            pin,
            slide,
            pin is not None and self._has_quote(target, pin) is False,
            None if ask is None else ask.question,
            None if ask is None else ask.id,
        )
        record = asdict(note)
        for key in ("pin", "slide", "unfindable", "ask", "ask_id"):
            if record[key] is None or record[key] is False:
                del record[key]  # an older deskc skips a line with a key it does not know
        line = json.dumps(record, ensure_ascii=False) + "\n"
        self.notes_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.notes_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, line.encode())  # one write, so a line is never mixed with another
        finally:
            os.close(fd)
        return note

    def load_notes(self) -> list[Note]:
        """Every event in the notes log, oldest first. A damaged line is skipped."""
        try:
            lines = self.notes_path.read_text().splitlines()
        except FileNotFoundError:
            return []
        out: list[Note] = []
        for line in lines:
            try:
                record = json.loads(line)
                raw_pin = record.pop("pin", None)
                pin = None if raw_pin is None else parse_pin(raw_pin)
                out.append(Note(**record, pin=pin))
            except (ValueError, TypeError, AttributeError):
                continue
        return out

    def unhandled(self) -> list[Note]:
        """The person's events that the agent has not marked ``handled``, oldest first.

        An answer that a newer answer to the same question replaced is left out.
        """
        events = self.load_notes()
        done = {e.ref for e in events if e.kind == "handled"}
        newest_answer = {(e.target, e.ask_id): e.id for e in events if e.kind == "answer"}
        return [
            e
            for e in events
            if e.author == "person"
            and e.id not in done
            and (e.kind != "answer" or newest_answer[(e.target, e.ask_id)] == e.id)
            and (not e.target.startswith(("shot/", "doc/")) or self.target_exists(e.target))
        ]

    def latest_answers(self, slug: str) -> dict[str, list[str]]:
        """The person's newest answer to each question of document ``slug``: id to options."""
        found: dict[str, list[str]] = {}
        for e in self.load_notes():
            if e.kind == "answer" and e.target == f"doc/{slug}" and e.ask_id:
                found[e.ask_id] = e.text.split("\n") if e.text else []
        return found

    def answer(self, slug: str, ask_id: str, choices: list[str], slide: int | None = None) -> Note:
        """Record the person's answer to a question of document ``slug``.

        Raises ``ValueError`` if the document does not ask that question, the choices are not
        an answer to it, or the answer is the one already given.
        """
        if not self.target_exists(f"doc/{slug}"):
            raise ValueError(f"unknown document {slug!r}")
        found = {a.id: a for a in document_asks(self.doc_path(slug))}
        ask = found.get(ask_id)
        if ask is None:
            raise ValueError(f"the document does not ask {ask_id!r}")
        if not ask.accepts(choices):
            raise ValueError("that is not an answer to the question")
        if self.latest_answers(slug).get(ask_id) == choices:
            raise ValueError("that is already the answer")
        return self.add_note(
            f"doc/{slug}", "person", "answer", "\n".join(choices), slide=slide, ask=ask
        )

    def find_label_block(self, slug: str, block_id: str) -> label_block.LabelBlock:
        """The label block ``block_id`` of document ``slug``, read from the document now.

        Raises ``ValueError`` if the document or the block is not there or does not check.
        """
        if not self.target_exists(f"doc/{slug}"):
            raise ValueError(f"unknown document {slug!r}")
        found = {b.id: b for b in document_labels(self.doc_path(slug), self.data_folder(slug))}
        if block_id not in found:
            raise ValueError(f"the document has no label block {block_id!r}")
        return found[block_id]

    def label_state(self, slug: str) -> dict[str, dict[str, dict[str, str | None]]]:
        """The answers of each label block of document ``slug``: block id to item id to answer."""
        folder = self.data_folder(slug)
        blocks = document_labels(self.doc_path(slug), folder)
        return {b.id: label_block.state_of(b, folder) for b in blocks}

    def label(  # noqa: PLR0913
        self,
        slug: str,
        block_id: str,
        item: str,
        answer: str,
        label: str | None,
        ms: int,
        query: str | None = None,
        rank: int | None = None,
        source: str | None = None,
    ) -> dict[str, str | None] | None:
        """Write the person's answer to one item of a label block, and return its new state.

        The document, the data and the scheme are read again: the browser is trusted for nothing
        but the item id, the label id, the answer and the time spent. Raises ``ValueError`` when
        the item or the label is not there.
        """
        block = self.find_label_block(slug, block_id)
        return label_block.record(
            block, self.data_folder(slug), item=item, answer=answer, label=label, ms=ms,
            query=query, rank=rank, source=source,
        )  # fmt: skip

    def handle_note(self, note_id: str, text: str = "", *, handled: bool = True) -> None:
        """Answer one of the person's events: an optional reply, and mark it handled."""
        events = {e.id: e for e in self.load_notes()}
        target = events.get(note_id)
        if target is None or target.author != "person":
            raise KeyError(note_id)
        if text.strip():
            self.add_note(target.target, "agent", "reply", text, note_id)
        if handled:
            self.add_note(target.target, "agent", "handled", "", note_id)

    def design_css_path(self, slug: str) -> Path:
        """The stylesheet that every option of design ``slug`` can link as ``shared.css``."""
        return self.designs / check_name("design", slug) / "shared.css"

    def write_design_css(self, slug: str, css: str) -> None:
        """Create or replace the shared stylesheet of a design.

        Options link it with ``<link rel="stylesheet" href="shared.css">``. The board reloads the
        pages of the design when it changes.
        """
        if not css.strip():
            raise ValueError("css is empty")
        if "</style" in css.lower():
            raise ValueError("css must be plain CSS, without HTML tags")
        write_atomic(self.design_css_path(slug), css)

    def patch_option(self, slug: str, option_id: str, find: str, replace: str) -> None:
        """Replace one piece of an option's HTML without sending the whole page again.

        ``find`` must appear exactly once, so the change cannot land in the wrong place.
        """
        check_name("option id", option_id)
        raw = yaml.safe_load(self.design_path(slug).read_text())
        entry = next((o for o in raw["options"] if o["id"] == option_id), None)
        if entry is None:
            raise KeyError(option_id)
        if not find:
            raise ValueError("find is empty")
        if "file" not in entry:
            raise ValueError(f"option {option_id} is a catalog story or a url: it has no HTML")
        path = self.designs / entry["file"]
        page = path.read_text()
        count = page.count(find)
        if count != 1:
            raise ValueError(
                f"find must match exactly once in option {option_id}, but it matches {count} times"
                + match_lines(page, find)
            )
        write_atomic(path, page.replace(find, replace, 1))

    def doc_path(self, slug: str) -> Path:
        """The file of a document: the HTML one if there is one, else the markdown one."""
        page = self.docs / f"{check_name('document', slug)}.html"
        own = page.with_suffix(".md")
        if self.docs.is_symlink() or page.is_symlink() or own.is_symlink():
            raise ValueError(f"{slug!r} is a link: a link is never followed")
        if page.exists():
            return page
        found = None if own.exists() else self.outside().get(slug)
        return found.path if found else own

    def load_documents(self) -> list[Document]:
        """The documents of ``product/docs``, then the files of each space of ``deskc.toml``."""
        found = [
            p
            for p in (*self.docs.glob("*.md"), *self.docs.glob("*.html"))
            if not p.is_symlink() and not self.docs.is_symlink()
        ]
        documents: list[Document] = []
        # A file can go between the listing and the read, as in a branch switch, or hold text
        # that cannot be read. It is left out: one file must not take the whole list away.
        for p in sorted(found, key=lambda p: p.stem):
            with contextlib.suppress(OSError, ValueError):
                documents.append(
                    replace(
                        load_document(p),
                        changed=self.unread_version(p.stem) is not None,
                        updated=max(p.stat().st_mtime, newest(self.data_folder(p.stem))),
                    )
                )
        for o in self.outside().values():
            with contextlib.suppress(OSError, ValueError):
                listed = load_document(o.path)
                documents.append(replace(listed, slug=o.id, space=o.space, read_only=True))
        return documents

    @property
    def assets(self) -> Path:
        return self.docs / "assets"

    def add_image(self, slug: str, source: Path, name: str | None = None) -> str:
        """Copy a picture in for a document and return the address to write in it.

        PNG, JPEG or WebP, at most 10 MB. The address is relative, so it also works when the
        markdown file is read outside the board.
        """
        check_name("document", slug)
        self._own(slug)
        if source.stat().st_size > MAX_SHOT_BYTES:
            raise ValueError("the image is larger than 10 MB")
        data = source.read_bytes()
        extension = image_extension(data)
        stem = name or re.sub(r"[^a-z0-9]+", "-", source.stem.lower()).strip("-")[:60] or "image"
        folder = self.assets / slug
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{check_name('image', stem)}.{extension}"
        target.write_bytes(data)
        return f"assets/{slug}/{target.name}"

    def data_folder(self, slug: str) -> Path:
        """The folder of the data files of a document."""
        return self.docs / "data" / check_name("document", slug)

    def add_data(self, slug: str, source: Path, name: str | None = None) -> str:
        """Copy a JSON, JSONL or CSV file in for a document and return the name to read it by.

        The file must parse, and all the data of a document is at most 2 MB. A file with the
        same name is replaced.
        """
        check_name("document", slug)
        self._own(slug)
        if source.stat().st_size > MAX_TOTAL:
            raise ValueError("the data of a document is at most 2 MB")
        data = source.read_bytes()
        stem = re.sub(r"[^a-z0-9]+", "-", source.stem.lower()).strip("-")[:50] or "data"
        file = check_data_name(name or f"{stem}{source.suffix.lower()}")
        parse_data(file, data.decode("utf-8", errors="strict"))
        folder = self.data_folder(slug)
        others = sum(p.stat().st_size for p in data_files(folder) if p.name != file)
        if others + len(data) > MAX_TOTAL:
            raise ValueError("the data of a document is at most 2 MB")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / file).write_bytes(data)
        return file

    def remove_data(self, slug: str, name: str) -> None:
        """Delete a data file of a document. Raises ``KeyError`` if there is none."""
        self._own(slug)
        target = self.data_folder(slug) / check_data_name(name)
        if not target.is_file():
            raise KeyError(name)
        target.unlink()

    def remove_document(self, slug: str) -> Path:
        """Move a document to ``product/docs/.trash`` and return where it went.

        Its open events no longer wait for the agent.
        """
        self._own(slug)
        path = self.doc_path(slug)
        if not path.exists():
            raise KeyError(slug)
        trash = self.docs / ".trash"
        trash.mkdir(exist_ok=True)
        (trash / ".gitignore").write_text("*\n")
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
        target = trash / f"{slug}-{stamp}{path.suffix}"
        path.rename(target)
        data = self.data_folder(slug)
        if data.is_dir():
            data.rename(trash / f"{slug}-{stamp}-data")  # a new document of this name starts empty
        self.mark_read(slug)
        return target

    def unread_version(self, slug: str) -> Path | None:
        """The copy of a document as the person last read it, while a newer one is unread."""
        check_name("document", slug)
        return next((self.docs / ".before").glob(f"{slug}.*"), None)

    def mark_read(self, slug: str) -> None:
        """The person has read the document: nothing in it is new any more."""
        copy = self.unread_version(slug)
        if copy:
            copy.unlink(missing_ok=True)

    def _keep_read_version(self, old: Path) -> None:
        if self.unread_version(old.stem):
            return  # the person has not read the last change yet
        folder = self.docs / ".before"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ".gitignore").write_text("*\n")
        write_atomic(folder / old.name, old.read_text())

    def read_document(self, slug: str) -> str:
        """Return the body of a document, as markdown or HTML. A table file gives its own text."""
        path = self.doc_path(slug)
        if kind_of(path) is DocumentKind.TABLE:
            return book_source(path) if path.suffix == BOOK else sheet_source(path)
        return split_document(path)[1]

    def write_document(  # noqa: PLR0913 (the document's settings)
        self,
        slug: str,
        body: str,
        title: str | None = None,
        *,
        as_html: bool = False,
        slides: bool | None = None,
        group: str | None = None,
        width: str | None = None,
        author: str = "agent",
        restored_from: int | None = None,
    ) -> None:
        """Create or replace a document. The position (``x``, ``y``) of an existing one is kept.

        A slug has one file: writing HTML removes the markdown one, and the reverse. ``slides``
        None keeps what the document was. HTML slides are ``<section>`` elements. ``group`` None
        keeps its group, "" takes it out of one, a name (lower case letters, digits, dashes)
        puts it in one. ``width`` (narrow, normal, wide or full) is how wide the text runs: None
        keeps it, "" goes back to normal.

        The text is also kept as a version of the document's history under ``author``. A restore
        passes ``restored_from``, the number of the version it brings back.
        """
        if not body.strip():
            raise ValueError("document is empty")
        self._own(slug)
        old = self.doc_path(slug)
        path = old.with_suffix(".html" if as_html else ".md")
        meta = split_document(old)[0] if old.exists() else {}
        _apply_settings(meta, title=title, group=group, width=width, slides=slides)
        if meta.get("slides") and as_html and (FULL_PAGE.match(body) or not SECTION.search(body)):
            raise ValueError("HTML slides are <section> elements, one per slide, not a full page")
        if old.exists() and split_document(old)[1] != body:
            self._keep_read_version(old)
        if old.exists():
            self._sync_history(slug, old)  # what was there before deskc history, or a hand edit
        write_atomic(path, join_document(path, meta, body))
        if old != path:
            old.unlink(missing_ok=True)
        self._record(slug, body, author, as_html=as_html, restored_from=restored_from)

    def patch_document(
        self,
        slug: str,
        find: str,
        replace: str,
        section: str | None = None,
        author: str = "agent",
    ) -> None:
        """Replace one piece of a document without sending it all again.

        ``find`` must appear exactly once, so the change cannot land in the wrong place. With
        ``section`` (a heading, or a slide number on slides) it must appear exactly once in that
        part, and the rest of the document is not searched (DK-22).

        Raises:
            ValueError: ``find`` does not match once, or ``section`` is not a heading of the
                document. The message lists the matches, or the headings.
        """
        self._own(slug)
        path = self.doc_path(slug)
        if not path.exists():
            raise ValueError(f"there is no document {slug!r}")
        meta, body = split_document(path)
        as_html = kind_of(path) is DocumentKind.HTML
        start, end, where = 0, len(body), f"document {slug}"
        if section:
            part = part_of(body, section, as_html=as_html, slides=bool(meta.get("slides")))
            if body.count(part) != 1:
                raise ValueError(f"the part {section!r} appears twice: add more text to find")
            start = body.index(part)
            end = start + len(part)
            where = f"section {section!r} of document {slug}"
        chunk = body[start:end]
        count = chunk.count(find) if find else 0
        if count != 1:
            raise ValueError(
                f"find must match exactly once in {where}, but it matches {count} times"
                + match_lines(body, find, within=(start, end))
            )
        self.write_document(
            slug,
            body[:start] + chunk.replace(find, replace, 1) + body[end:],
            as_html=as_html,
            author=author,
        )

    # ---------- history of a document (DK-20) ----------

    @property
    def history(self) -> History:
        """The versions of this project's documents, in the hub's state folder."""
        tag = hashlib.sha1(str(self.root).encode(), usedforsecurity=False).hexdigest()[:8]
        return History(state_dir() / "history" / f"{self.name}-{tag}")

    def has_history(self, slug: str) -> bool:
        """Whether ``slug`` is a markdown or HTML document. Notebooks, PDF and tables have none."""
        path = self.doc_path(slug)
        return path.exists() and kind_of(path) in (DocumentKind.MARKDOWN, DocumentKind.HTML)

    def _record(
        self,
        slug: str,
        body: str,
        author: str,
        *,
        as_html: bool,
        restored_from: int | None = None,
    ) -> None:
        # A full disk or a locked state folder must not stop a write of the document.
        with contextlib.suppress(OSError):
            self.history.record(slug, body, author, html=as_html, restored_from=restored_from)

    def _sync_history(self, slug: str, path: Path) -> None:
        """Keep the text now in the file when history has not seen it: a hand edit, or the start."""
        if kind_of(path) not in (DocumentKind.MARKDOWN, DocumentKind.HTML):
            return
        with contextlib.suppress(OSError, ValueError):
            first = not self.history.versions(slug)
            self.history.record(
                slug,
                split_document(path)[1],
                "earlier" if first else "file",
                html=kind_of(path) is DocumentKind.HTML,
                now=path.stat().st_mtime if first else None,
            )

    def note_file_edits(self, names: list[str]) -> None:
        """Keep a version for each document whose file changed outside deskc.

        ``names`` are keys of ``snapshot``: ``docs/<file>`` or ``space/<id>``.
        """
        for name in names:
            slug = name.removeprefix("space/") if name.startswith("space/") else ""
            if name.startswith("docs/") and "/" not in name[5:]:
                slug = Path(name).stem
            if slug and slug in {d.slug for d in self.load_documents()}:
                path = self.doc_path(slug)
                if path.is_file():
                    self._sync_history(slug, path)

    def list_versions(self, slug: str) -> list[Version]:
        """The versions of a document, newest first. Raises ``KeyError`` for an unknown one."""
        path = self.doc_path(slug)
        if not path.exists():
            raise KeyError(slug)
        self._sync_history(slug, path)
        return list(reversed(self.history.versions(slug)))

    def read_version(self, slug: str, number: int) -> str:
        """The text of one version. Raises ``KeyError`` if there is no such version."""
        return self.history.text(slug, number)

    def name_version(self, slug: str, number: int, name: str) -> Version:
        """Name a version, so it is kept. An empty name takes the name away."""
        return self.history.name(slug, number, name)

    def restore_version(self, slug: str, number: int, author: str = "agent") -> Version:
        """Bring a version back as the document. It becomes a new version: nothing is lost.

        Raises:
            KeyError: there is no such version.
            ValueError: the document is a file of the repository, which deskc does not change.
        """
        text = self.history.text(slug, number)
        was_html = next(v.html for v in self.history.versions(slug) if v.number == number)
        self.write_document(slug, text, as_html=was_html, author=author, restored_from=number)
        return self.history.versions(slug)[-1]

    def compare_versions(self, slug: str, older: int, newer: int | None = None) -> list[DiffLine]:
        """The lines that changed from version ``older`` to ``newer`` (None: the document now)."""
        before = self.history.text(slug, older)
        after = self.read_document(slug) if newer is None else self.history.text(slug, newer)
        return diff_lines(before, after)

    def move_document(self, slug: str, x: int, y: int) -> None:
        """Write the canvas position of a document into its file.

        Moving a card is not an update of the document, so the file keeps its time. It is one
        millisecond later, so that open pages still see that the file changed.
        """
        self._own(slug)
        path = self.doc_path(slug)
        meta, body = split_document(path)
        meta["x"], meta["y"] = x, y
        before = path.stat().st_mtime
        write_atomic(path, join_document(path, meta, body))
        os.utime(path, (before + 0.001, before + 0.001))

    def render_document(self, slug: str) -> str:
        """Return a document as a full HTML page.

        Raw HTML in markdown is escaped. An HTML document is used as written: a complete page as
        it is, a part of a page inside the reading layout, under its title.
        """
        return render_page(self.doc_path(slug), look=self.look_of(slug))

    def has_own_code(self, slug: str) -> bool:
        """Whether code that the document's author wrote runs in its page.

        An HTML document runs its own code. A markdown document runs the author's code only in a
        ``react`` block: any other raw HTML in it is escaped. A page without author code runs only
        the scripts of deskc, which post an answer or a label only for a press of the person.
        """
        path = self.doc_path(slug)
        if kind_of(path) is DocumentKind.HTML:
            return True
        return has_react(self.render_document(slug))

    def look_of(self, slug: str) -> str:
        """The ``look`` of the space a document is in. "" for any other document."""
        found = self.outside().get(slug)
        return found.look if found else ""

    def board_stamp(self) -> tuple[str | None, frozenset[tuple[str, int, int, int]]]:
        """What the files of the board look like now. It is different after any of them changes.

        Unlike ``snapshot`` it includes the dot folders: the copy in ``docs/.before`` says that a
        document is unread.
        """
        paths = [
            p
            for base in (self.designs, self.docs, self.shots)
            if base.exists()
            for p in base.rglob("*")
        ]
        paths += [self.notes_path, self.root / CONFIG_FILE, self.root / "product" / "deskc.yaml"]
        problem, outside = listing(self.root, self._own_slugs())
        paths += [o.path for o in outside]
        paths += [o.path for o in prodc_docs.sync(self.root, self.prodc_folder)]
        seen: set[tuple[str, int, int, int]] = set()
        for path in paths:
            with contextlib.suppress(OSError):
                at = path.stat()
                seen.add((str(path), at.st_mtime_ns, at.st_size, at.st_ino))
        return problem, frozenset(seen)

    def snapshot(self) -> dict[str, float]:
        """Return the modification time of every file of the board under ``product/``."""
        out: dict[str, float] = {}
        for base in (self.designs, self.docs, self.shots):
            if base.exists():
                for p in base.rglob("*"):
                    hidden = any(part.startswith(".") for part in p.relative_to(base).parts)
                    if p.is_file() and not hidden:
                        _stamp(out, f"{base.name}/{p.relative_to(base)}", p)
        if self.notes_path.exists():
            _stamp(out, "notes.jsonl", self.notes_path)
        for o in self.outside().values():
            _stamp(out, f"space/{o.id}", o.path)
        if (self.root / CONFIG_FILE).exists():
            _stamp(out, CONFIG_FILE, self.root / CONFIG_FILE)
        settings = self.root / "product" / "deskc.yaml"
        if settings.exists():
            _stamp(out, "deskc.yaml", settings)
        return out
