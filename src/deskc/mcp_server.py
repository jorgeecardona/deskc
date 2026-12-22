"""MCP server for the board: the agent's tools on the same files the page shows.

Run on stdio: ``deskc mcp``. It speaks MCP (JSON-RPC 2.0, one JSON message per line) with the
standard library only. The board server watches the files, so everything written here appears
on every open page at once.

The agent proposes options and writes documents. It never chooses an option: that is the
person's decision, and ``choose`` is not a tool here.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO, cast

from deskc import __version__, catalog, hub, pages
from deskc.addspace import add_space as add_space_to_file
from deskc.asks import ask_errors
from deskc.charts import chart_errors
from deskc.data import data_files, data_stamp
from deskc.help import topic_list, topic_text
from deskc.hints import hints
from deskc.kinds import DocumentKind
from deskc.label_block import label_errors
from deskc.links import broken_links
from deskc.lint import lint_text, load_levels
from deskc.log import LOG
from deskc.projects import slugify
from deskc.reports import can_break, describe, parse_report, version_of
from deskc.sections import part_of
from deskc.spaces import layout, scan
from deskc.store import MAX_WIDTH, MIN_WIDTH, Note, Project
from deskc.tables import table_errors

INSTRUCTIONS = """\
A shared board of design options and documents. People watch it live in a browser.
- Call help first to see what deskc can do: documents, math, tables, react, slides, and the
  notebooks, PDF files and tables of a deskc.toml space. help("spaces") says how a folder of the
  repository shows on the board.
- Propose design options as complete HTML pages (inline CSS, no external files). Give each
  option a short note that says what is different from the others.
- Something to read or look at, with nothing to choose (a report, a chart, an explanation), is a
  document: write_document. Text is markdown, starting with a '# Title' line. Markdown is GitHub
  style (tables, task lists, footnotes, '> [!NOTE]'). A ```mermaid block draws a diagram: use it
  for flows, sequences, timelines and data models (in html: <pre class="mermaid">). It also draws
  simple charts: xychart-beta (bars and lines), pie, gantt, quadrantChart. Start the y-axis of a
  bar chart at 0 (y-axis "hours" 0 --> 10). For other charts or any
  layout, pass html instead: the content of the page (inline CSS, SVG and script, no external
  files), starting with an <h1>. It reads as one page. For a picture file, call add_image first.
  For slides, pass slides=true: markdown with a line '---' between slides, or html with one
  <section> per slide (1280x720). Keep a slide short. A note on slides says which slide.
  Use propose_option only when the person has something to choose. Change a part of a document
  with patch_document instead of sending it all again (section= limits it to one heading). Link one document to another with
  [words](other-slug.md): a large piece of work can be several linked documents. The tools that write a document or an
  option say what the page could not draw (a broken diagram, a script error, a slide that is too
  long): fix it.
- Math: write `$x^2$` in a line, and `$$` on its own lines for a block (LaTeX, drawn with KaTeX).
  No space just inside the `$`. Write money as `\\$5`. In a table cell use `\\lvert`, not `|`. In
  html: <span class="math inline"> or <div class="math block"> holding the LaTeX. A formula that
  does not parse is reported: fix it.
- Captions: a paragraph `Table: words` right above a table is its caption. `Figure: words` right
  below a picture or a diagram is its caption. The page numbers them.
- Code: name the language on a code block (```python). It is coloured and gets a Copy button (```lean too). In
  html: <pre><code class="language-python">.
- Several documents of one piece of work share a group (write_document group="launch-plan"): the
  board lists them under that name. Link them to each other.
- For a line, bar, area or scatter chart that a person hovers and filters, add the data with
  add_data and write a ```chart block: `type: line`, `data: sales.csv`, `x: month`,
  `y: [north, south]`, optionally `title`, `x_label`, `y_label`, `color`, `format` (such as
  ',.0f'), `height`. A wrong option or column is returned with the valid ones. help("charts").
- For something else interactive or a rich chart, write a ```react block in markdown (in html, also in
  an option: <script type="text/react">). Write one component, `export default` it, and use
  ordinary imports: react, @visx/(axis, curve, event, gradient, grid, group, heatmap, hierarchy,
  legend, scale, shape, text, tooltip, xychart), d3-array, d3-format, d3-time-format. Nothing else
  can be imported and nothing is fetched: put a little data in the block, or a lot in a data file:
  add_data copies a JSON, JSONL or CSV file in for the document, and `import { data } from "deskc"` then
  `data("sales.csv")` returns it in every block (an html script calls deskcData("sales.csv")).
  Document pages only, not options. Each block is on its own. The
  component gets a `width` prop in pixels: size charts with it, not with ParentSize, and always
  give a chart a height in pixels too. Do not animate
  (use LineSeries and BarSeries, not the Animated ones): a PDF is printed at once.
- For a table of many rows that a person sorts, filters and comments on, add the data with
  add_data and write a ```table block: `data: sales.csv`, optionally `key: id` (a column that is
  different in every row) and `columns:` with, per column, label, prefix, suffix, decimals and
  total (sum, avg, min, max or count). Compute derived columns in the file. The table is drawn
  by the board, so it is also read in print. At most 2,000 rows are drawn.
- In a markdown table, `---:` under a heading right-aligns a number column. `width` on write_document
  (narrow, normal, wide, full) sets the margins; the reader can change them with the Width button.
- To ask the person something inside a document, write an ```ask block: `question: ...`,
  `options: [A, B, C]` (2 to 12 short texts; quote yes, no and numbers) and optionally `type:
  multi` (any number of options; default is choice, exactly one) and `id: name` (default: a hash
  of the question, so give an id when you may reword the question or ask the same one twice). The
  person picks and presses Send. You read it with get_feedback as kind answer, with `ask` (the
  question), `ask_id` and `choices` (a list). Only the newest answer to a question is listed.
  For free words the person writes a note. Answer with reply_feedback, as for any event.
- To have the person label the rows of a .jsonl file, add the file and a scheme (.json) with
  add_data, then write a ```label block: `data:`, `scheme:`, `labels:`. help("labeling") has the
  files. You get one event per sitting, kind labeling, when the person pauses or finishes. Read
  the answers file (product/docs/labels/<document>/) for the labels.
- Options of one design share CSS: write it once with write_design_css and link it from each
  option with <link rel="stylesheet" href="shared.css">. Change one option with patch_option
  instead of sending the whole page again.
- After you propose options, give the person the "All options:" link from the tool result. After
  you write a document, give the "Read it" link, else the "Board:" link. Say what to look at. Call wait_for_feedback to
  wait for a choice or a note, or get_feedback to read what is waiting. Answer each event with
  reply_feedback (it marks the event handled). A tool result that ends with "unhandled" means a
  person left feedback: read it before you go on.
- To compare real screens, run the app and propose its pages with propose_url_option (an address
  on this computer). The option shows the real page, not a drawing. Use width 1280 for a desktop
  page. Read the warnings in the result: some apps refuse to be framed.
- If the project has a component catalog (Storybook), design with its real components: call
  list_stories to see them, and propose_story_option to put a story on the board. A story option
  shows the true component, not a drawing. If list_stories says the catalog is not running, tell
  the person the command it gives. You cannot start it.
- Read get_choices before you change a design: a person may have chosen or rejected options.
- Never ask to choose an option for the person. You cannot.
"""

# Protocol revisions this server answers, newest first. A client that asks for another one is
# answered with the newest here, and it decides whether it can use it.
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

# JSON-RPC error codes.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602

AGENT_ID = f"agent-{os.getpid()}"
AGENT_NAME = os.environ.get("DESKC_AGENT", "Claude")
AUTHOR = {"name": os.environ.get("DESKC_AGENT", "agent")}  # the client's name, once it says it
AGENT_COLOR = "#d9772b"


@dataclass
class Session:
    """The project this MCP server works on, and its place on the hub once it is registered."""

    project: Project = field(default_factory=lambda: Project("board", Path.cwd()))
    registration: hub.Registration | None = None


SESSION = Session()


def configure(root: Path) -> None:
    """Point the tools at the project in ``root``."""
    resolved = root.resolve()
    SESSION.project = Project(slugify(resolved.name), resolved)
    SESSION.registration = None


def show(target: str | None, action: str, *, attention: bool = False) -> None:
    """Tell the board where the agent is and what it just did. The page lists it under the agents at work.

    ``attention`` asks the hub to open the board for the person if no page of it is open.
    """
    if SESSION.registration is None:
        return
    hub.tell(
        SESSION.registration.name,
        {
            "id": AGENT_ID,
            "name": AGENT_NAME,
            "color": AGENT_COLOR,
            "target": target,
            "action": action,
            "attention": attention,
        },
    )


_STR = {"type": "string"}
_STR_LIST = {"type": "array", "items": _STR}
_WIDTH = {"type": "integer", "minimum": MIN_WIDTH, "maximum": MAX_WIDTH}
_BOOL = {"type": "boolean"}
_INT = {"type": "integer", "minimum": 1}
_SECONDS = {"type": "integer", "minimum": 1, "maximum": 300}
WAIT_STEP = 0.5


@dataclass(frozen=True)
class Tool:
    """One tool: what the agent sees (name, description, schema) and the function it runs."""

    name: str
    description: str
    properties: dict[str, dict[str, Any]]
    required: tuple[str, ...]
    run: Callable[..., Any]
    read_only: bool

    def listing(self) -> dict[str, Any]:
        """The entry for ``tools/list``."""
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": {
                "type": "object",
                "properties": self.properties,
                "required": list(self.required),
                "additionalProperties": False,
            },
            "annotations": {
                "readOnlyHint": self.read_only,
                "destructiveHint": False,
                "openWorldHint": False,
            },
        }


def list_artifacts() -> dict[str, Any]:
    """The designs (with their options) and the documents on the board."""
    LOG.info("agent listed the board")
    show(None, "looking at the board")
    project = SESSION.project
    return {
        "board": SESSION.registration.url if SESSION.registration else None,
        "designs": [asdict(d) for d in project.load_designs()],
        "documents": [asdict(d) for d in project.load_documents()],
    }


def get_choices() -> list[dict[str, Any]]:
    """For each design: the option a person chose (or None) and the state of every option."""
    LOG.info("agent read the choices")
    show(None, "reading your choices")
    return [
        {"design": d.slug, "chosen": d.chosen, "states": {o.id: o.state for o in d.options}}
        for d in SESSION.project.load_designs()
    ]


def help_text(topic: str | None = None) -> str:
    """The docs of deskc: the list of topics, or the text of one topic."""
    return topic_text(topic) if topic else topic_list()


def read_document(slug: str, section: str | None = None, version: int | None = None) -> str:
    """The source of one document: markdown, or HTML. ``section`` asks for one part of it.

    ``version`` reads an older version from the history of the document (see ``list_versions``).
    """
    LOG.info("agent read document %s", slug)
    text = SESSION.project.read_document(slug)
    if version is not None:
        SESSION.project.list_versions(slug)  # keeps a hand edit as a version first
        text = SESSION.project.read_version(slug, version)
    if section:
        doc = next(d for d in SESSION.project.load_documents() if d.slug == slug)
        text = part_of(text, section, as_html=doc.format is DocumentKind.HTML, slides=doc.slides)
    show(f"doc/{slug}", f"reading {slug}")
    return text


def write_document(  # noqa: PLR0913 (the tool's arguments)
    slug: str,
    markdown: str | None = None,
    title: str | None = None,
    html: str | None = None,
    *,
    slides: bool | None = None,
    group: str | None = None,
    width: str | None = None,
) -> str:
    """Create or replace a document from ``markdown`` or ``html``. Its place is kept."""
    body = markdown if html is None else html
    if body is None or (markdown is not None and html is not None):
        raise ValueError("pass markdown or html, one of the two")
    LOG.info("agent wrote document %s", slug)
    SESSION.project.write_document(
        slug,
        body,
        title,
        as_html=html is not None,
        slides=slides,
        group=group,
        width=width,
        author=AUTHOR["name"],
    )
    show(f"doc/{slug}", f"wrote {slug}", attention=True)
    link = f"\nRead it: {SESSION.registration.url}#doc/{slug}" if SESSION.registration else ""
    advice = "".join(f"\nHint: {line}" for line in hints(body)) if html is None else ""
    rules = lint_text(body, SESSION.project.root) if html is None else ""
    return f"wrote document {slug}{link}{_document_check(slug)}{advice}{rules}"


CHECK_SECONDS = 6.0  # how long a write waits for the board to draw the document
NO_PAGE_SECONDS = 3.0  # how long it waits for a board page to open


def _document_check(slug: str) -> str:
    page = SESSION.project.render_document(slug)
    lost = _broken_links(slug) + _lost_comments(f"doc/{slug}") + _broken_tables(page)
    if SESSION.registration is None:
        return lost
    source = SESSION.project.read_document(slug)
    source += data_stamp(SESSION.project.data_folder(slug))  # a new data file is a new page
    return lost + _page_check(f"doc/{slug}", source, page)


def _broken_links(slug: str) -> str:
    project = SESSION.project

    def other(name: str) -> str | None:
        known = project.target_exists(f"doc/{name}")
        return project.render_document(name) if known else None

    broken = broken_links(project.render_document(slug), other)
    if not broken:
        return ""
    return (
        f"\nLinks that go nowhere: {', '.join(broken)}. A document you have not written yet "
        "is fine; write it or fix the link."
    )


def _lost_comments(target: str) -> str:
    """The comments waiting for you whose quoted words are no longer there, in words."""
    project = SESSION.project
    lost = [n for n in project.unhandled() if n.target == target and project.quote_lost(n)]
    if not lost:
        return ""
    ids = ", ".join(n.id for n in lost)
    return (
        f"\nThe words quoted by {len(lost)} waiting comment(s) are no longer there ({ids}). "
        "Answer them with reply_feedback."
    )


def _option_check(design: str, option_id: str) -> str:
    source = (SESSION.project.designs / design / f"{option_id}.html").read_text()
    target = f"{design}/{option_id}"
    return _lost_comments(target) + _page_check(target, source, source)


def _broken_tables(page: str) -> str:
    """The table blocks that could not be drawn, in words. "" when all drew."""
    out = ""
    for what, problems in (
        ("table", table_errors(page)),
        ("chart", chart_errors(page)),
        ("ask", ask_errors(page)),
        ("label", label_errors(page)),
    ):
        if problems:
            out += f"\nThe {what} block could not be drawn: " + "; ".join(problems)
    return out


def _page_check(target: str, source: str, page: str) -> str:
    """What the board's page could not draw, in words. "" when nothing in it can break."""
    if SESSION.registration is None or not can_break(page):
        return ""
    version = version_of(source)
    start = time.monotonic()
    while True:
        answer = hub.page_report(SESSION.registration.name, target)
        if answer is None:
            return ""
        report = answer.get("report")
        if report and report["version"] == version:
            return describe(parse_report(report))
        waited = time.monotonic() - start
        if waited >= CHECK_SECONDS or (not answer.get("pages") and waited >= NO_PAGE_SECONDS):
            return "\nNot checked: no board page drew it."
        time.sleep(WAIT_STEP)


def add_image(document: str, path: str, name: str | None = None) -> str:
    """Copy a picture in for a document and say how to show it."""
    LOG.info("agent added image %s to document %s", path, document)
    source = Path(path).expanduser()
    if not source.is_absolute():
        source = SESSION.project.root / source
    address = SESSION.project.add_image(document, source, name)
    return f'added. In markdown: ![what it shows]({address})  In HTML: <img src="{address}">'


def add_data(document: str, path: str, name: str | None = None) -> str:
    """Copy a JSON, JSONL or CSV file in for a document and say how its scripts read it."""
    LOG.info("agent added data %s to document %s", path, document)
    source = Path(path).expanduser()
    if not source.is_absolute():
        source = SESSION.project.root / source
    file = SESSION.project.add_data(document, source, name)
    names = ", ".join(p.name for p in data_files(SESSION.project.data_folder(document)))
    return (
        f'added {file}. In a react block: import {{ data }} from "deskc"; data("{file}"). '
        f'In an html script: deskcData("{file}"). CSV is a list of rows, numbers read as numbers. '
        f"This document has: {names}{_data_check(document)}"
    )


def _data_check(document: str) -> str:
    """What the document says about its new data: broken tables, scripts. "" if there is no page."""
    if not SESSION.project.target_exists(f"doc/{document}"):
        return ""
    return _document_check(document)


def remove_data(document: str, name: str) -> str:
    """Delete a data file of a document."""
    LOG.info("agent removed data %s of document %s", name, document)
    try:
        SESSION.project.remove_data(document, name)
    except KeyError:
        raise ValueError(f"the document has no data file {name}") from None
    return f"removed {name}{_data_check(document)}"


def propose_option(  # noqa: PLR0913 (the tool's arguments)
    design: str,
    option_id: str,
    html: str,
    note: str,
    serves: list[str] | None = None,
    view: str | None = None,
    title: str | None = None,
    width: int | None = None,
) -> str:
    """Add or replace one design option as a full HTML page.

    Pass ``view`` (for example ``web:/sales/invoices``) and ``title`` to create a new design.
    ``width`` is the design width in CSS pixels.
    """
    LOG.info("agent proposed option %s in design %s", option_id, design)
    SESSION.project.propose_option(
        design, option_id, html, note, tuple(serves or ()), view, title, width
    )
    show(f"{design}/{option_id}", f"proposed option {option_id}", attention=True)
    return f"wrote option {option_id} of design {design}{_option_check(design, option_id)}"


MAX_STORIES = 200


def _catalog() -> catalog.CatalogConfig:
    """The catalog settings, or a ``ValueError`` that tells the agent what to do."""
    config = catalog.load_config(SESSION.project.root)
    if config is None:
        suggested = catalog.find_catalog_dir(SESSION.project.root)
        hint = f" A Storybook config is in {suggested}." if suggested else ""
        raise ValueError(
            "this project has no catalog. The person runs: deskc catalog --url "
            f"http://localhost:6006 --dir <folder>.{hint}"
        )
    return config


def _start_hint(config: catalog.CatalogConfig) -> str:
    runtime = catalog.detect_runtime(SESSION.project.root, config)
    if runtime.command:
        return f"Ask the person to start it: {runtime.command}"
    return f"Ask the person to start it. {runtime.problem}"


def list_stories(query: str | None = None) -> dict[str, Any]:
    """The stories of the project's component catalog, optionally filtered by ``query``."""
    LOG.info("agent listed the catalog (query %r)", query)
    show(None, "looking at the catalog")
    config = _catalog()
    try:
        stories = catalog.fetch_stories(config)
    except ConnectionError as exc:
        raise ValueError(f"{exc}. {_start_hint(config)}") from exc
    needle = (query or "").lower()
    found = [s for s in stories if needle in f"{s.id} {s.title} {s.name}".lower()]
    return {
        "total": len(stories),
        "matching": len(found),
        "shown": min(len(found), MAX_STORIES),
        "stories": [
            {"id": s.id, "title": s.title, "name": s.name, "component": s.component_path}
            for s in found[:MAX_STORIES]
        ],
    }


def propose_story_option(  # noqa: PLR0913 (the tool's arguments)
    design: str,
    option_id: str,
    story: str,
    note: str,
    serves: list[str] | None = None,
    view: str | None = None,
    title: str | None = None,
    width: int | None = None,
) -> str:
    """Add or replace one design option that shows a story of the component catalog."""
    LOG.info("agent proposed story %s as option %s in design %s", story, option_id, design)
    config = _catalog()
    try:
        known = {s.id for s in catalog.fetch_stories(config)}
    except ConnectionError:
        known = None  # the catalog is stopped: accept the id, the option shows it when it starts
    if known is not None and story not in known:
        raise ValueError(f"the catalog has no story {story!r}: call list_stories")
    SESSION.project.propose_story_option(
        design, option_id, story, note, tuple(serves or ()), view, title, width
    )
    show(f"{design}/{option_id}", f"proposed story {story}", attention=True)
    return f"wrote option {option_id} of design {design} (story {story})"


def propose_url_option(  # noqa: PLR0913 (the tool's arguments)
    design: str,
    option_id: str,
    url: str,
    note: str,
    serves: list[str] | None = None,
    view: str | None = None,
    title: str | None = None,
    width: int | None = None,
) -> str:
    """Add or replace one design option that shows a page of the running app."""
    LOG.info("agent proposed url %s as option %s in design %s", url, option_id, design)
    SESSION.project.propose_url_option(
        design, option_id, url, note, tuple(serves or ()), view, title, width
    )
    show(f"{design}/{option_id}", f"proposed page {url}", attention=True)
    board = SESSION.registration.name if SESSION.registration else SESSION.project.name
    text = f"wrote option {option_id} of design {design} (page {url})"
    return "\n".join([text, *(f"Warning: {p}" for p in pages.probe(url, board))])


def get_feedback(design: str | None = None) -> list[dict[str, Any]]:
    """The person's choices and notes that you have not handled yet, oldest first."""
    LOG.info("agent read the feedback")
    show(None, "reading your feedback")
    return [SESSION.project.event(n) for n in _unhandled(design)]


def _unhandled(design: str | None) -> list[Note]:
    events = SESSION.project.unhandled()
    return [n for n in events if design is None or n.target.startswith(f"{design}/")]


def reply_feedback(id: str, text: str = "", *, handled: bool = True) -> str:  # noqa: A002
    """Answer one feedback event: an optional reply the person sees, and mark it handled."""
    LOG.info("agent answered feedback %s", id)
    SESSION.project.handle_note(id, text, handled=handled)
    return f"answered {id}"


def wait_for_feedback(timeout: int = 120, design: str | None = None) -> list[dict[str, Any]]:
    """Wait until the person leaves feedback you have not handled, then return it.

    Returns at once if some is already waiting, and an empty list after ``timeout`` seconds.
    """
    LOG.info("agent waits for feedback (up to %d s)", timeout)
    show(None, "waiting for your feedback")
    deadline = time.monotonic() + min(max(timeout, 1), 300)
    while True:
        found = _unhandled(design)
        if found or time.monotonic() >= deadline:
            show(None, "read your feedback" if found else "stopped waiting")
            return [SESSION.project.event(n) for n in found]
        time.sleep(WAIT_STEP)


def write_design_css(design: str, css: str) -> str:
    """Create or replace the stylesheet shared by every option of a design."""
    LOG.info("agent wrote the shared css of design %s", design)
    SESSION.project.write_design_css(design, css)
    return f"wrote shared.css of design {design}"


def patch_option(design: str, option_id: str, find: str, replace: str) -> str:
    """Replace one exact piece of an option's HTML. ``find`` must appear exactly once."""
    LOG.info("agent patched option %s in design %s", option_id, design)
    SESSION.project.patch_option(design, option_id, find, replace)
    show(f"{design}/{option_id}", f"patched option {option_id}")
    return f"patched option {option_id} of design {design}{_option_check(design, option_id)}"


def patch_document(slug: str, find: str, replace: str, section: str | None = None) -> str:
    """Replace one exact piece of a document. ``find`` must appear exactly once.

    ``section`` limits the search to one heading's part (DK-22).
    """
    LOG.info("agent patched document %s", slug)
    SESSION.project.patch_document(slug, find, replace, section, AUTHOR["name"])
    show(f"doc/{slug}", f"changed {slug}")
    doc = next(d for d in SESSION.project.load_documents() if d.slug == slug)
    rules = ""
    if doc.format is not DocumentKind.HTML:
        rules = lint_text(SESSION.project.read_document(slug), SESSION.project.root)
    return f"patched document {slug}{_document_check(slug)}{rules}"


def lint_file(path: str) -> str:
    """The lint lines for one markdown file of a ``deskc.toml`` space, read from disk."""
    root = SESSION.project.root.resolve()
    target = (root / path).resolve()
    known = {o.path.resolve() for o in scan(root, layout(root).spaces, set())}
    if target not in known or target.suffix != ".md":
        raise ValueError(
            f"{path} is not a markdown file of a space in deskc.toml. Check the path "
            "(help spaces says which folders are spaces)"
        )
    if not load_levels(root):
        return "no lint rule is on. Add a [lint] table to deskc.toml (help lint)"
    found = lint_text(target.read_text(encoding="utf-8"), root, written=False)
    return found.lstrip("\n") or f"{path}: no lint problems"


def add_space(path: str, name: str | None = None, include: list[str] | None = None) -> str:
    """Add a folder of the repository to ``deskc.toml`` as a read-only space."""
    space = add_space_to_file(SESSION.project.root, path, name, include)
    return (
        f"added space {space.name}: {space.path} ({', '.join(space.include)}) to deskc.toml. "
        "Its files are read-only. Give the person the board link."
    )


def _when(at: float) -> str:
    return datetime.fromtimestamp(at).astimezone().strftime("%Y-%m-%d %H:%M")


def list_versions(slug: str) -> str:
    """The history of a document: one line per version, newest first."""
    LOG.info("agent listed versions of %s", slug)
    versions = SESSION.project.list_versions(slug)
    if not SESSION.project.has_history(slug):
        return f"{slug} has no history: only markdown and HTML documents keep one"
    lines: list[str] = []
    for v in versions:
        span = (
            _when(v.started) if v.started == v.ended else f"{_when(v.started)} to {_when(v.ended)}"
        )
        what = f"restored from {v.restored_from}" if v.kind == "restore" else f"{v.edits} edit(s)"
        name = f' "{v.name}"' if v.name else ""
        lines.append(f"{v.number}: {span}, {v.author}, {what}{name}")
    return "\n".join(lines) or f"{slug} has no versions yet"


def restore_version(slug: str, version: int) -> str:
    """Bring an older version back as the document. It becomes a new version."""
    LOG.info("agent restored %s to version %s", slug, version)
    made = SESSION.project.restore_version(slug, version, AUTHOR["name"])
    show(f"doc/{slug}", f"restored {slug}", attention=True)
    return f"restored {slug} to version {version}: it is now version {made.number}"


def name_version(slug: str, version: int, name: str) -> str:
    """Name a version, so it is kept. An empty name takes the name away."""
    LOG.info("agent named version %s of %s", version, slug)
    named = SESSION.project.name_version(slug, version, name)
    return (
        f"version {named.number} of {slug} is named {named.name!r}"
        if named.name
        else (f"version {named.number} of {slug} has no name")
    )


def point_at(target: str, note: str) -> str:
    """Show on the board what the agent is looking at, with a short note."""
    if "/" not in target:
        msg = "target is 'design/option' for an option or 'doc/slug' for a document"
        raise ValueError(msg)
    LOG.info("agent pointed at %s: %s", target, note)
    show(target, note)
    return f"pointed at {target}"


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool(
            "help",
            "What deskc can do, from its README. With no topic: the list of topics, one line "
            "each. With a topic (documents, math, react, tables, slides, spaces, feedback, ...): "
            "its text. Read it before you write a document, or when a person asks for a kind of "
            "file (a notebook, a PDF, a table) that deskc may already show.",
            {"topic": _STR},
            (),
            help_text,
            read_only=True,
        ),
        Tool(
            "list_artifacts",
            "The designs (with their options) and the documents on the board.",
            {},
            (),
            list_artifacts,
            read_only=True,
        ),
        Tool(
            "get_choices",
            "For each design: the option a person chose (or null) and the state of every option.",
            {},
            (),
            get_choices,
            read_only=True,
        ),
        Tool(
            "read_document",
            "The source of one document: markdown or HTML. Pass section to read only one part: "
            "a heading (the text under it), or a slide number for slides. A wrong name lists the "
            "headings, so use it to see the outline of a long document. Pass version (a number "
            "from list_versions) to read an older version of the document.",
            {"slug": _STR, "section": _STR, "version": _INT},
            ("slug",),
            read_document,
            read_only=True,
        ),
        Tool(
            "lint_file",
            "Check a markdown file of a deskc.toml space against the lint rules of its [lint] "
            "table (help lint). Call it after you edit the file on disk. Pass the path from the "
            "repository root. It returns one line for each problem, with the fix.",
            {"path": _STR},
            ("path",),
            lint_file,
            read_only=True,
        ),
        Tool(
            "add_space",
            "Add a folder of the repository to deskc.toml as a space: its documents show on the "
            "board, read-only (help spaces). path is relative to the repository root. name "
            "(lower case letters, digits and dashes) defaults to the path with dashes, so docs/adr "
            'is docs-adr. include lists the file patterns, such as ["*.md", "*.csv"]; leave '
            "it out to take every kind of document in the folder. The text of deskc.toml is kept "
            "as it is and the block is added at the end.",
            {"path": _STR, "name": _STR, "include": _STR_LIST},
            ("path",),
            add_space,
            read_only=False,
        ),
        Tool(
            "write_document",
            "Create or replace a document: a page to read, with nothing to choose. Pass markdown "
            "for text, or html for charts and layout (inline CSS, SVG and script, no external "
            "files; start with an <h1>). Give the person the 'Read it' link from the result. "
            "slides=true shows it as slides, 1280x720, moved with "
            "the arrow keys: in markdown a line '---' starts the next slide, in html each <section> "
            "is one. Leave slides out to keep what the document was. group (lower case letters, digits "
            "and dashes) puts the document in a set that the board lists together, such as the "
            "pages of one plan; leave it out to keep, pass an empty text to remove. width (narrow, normal, "
            "wide or full) sets how wide the text runs on the default page; the reader can change it.",
            {
                "slug": _STR,
                "markdown": _STR,
                "title": _STR,
                "html": _STR,
                "slides": _BOOL,
                "group": _STR,
                "width": _STR,
            },
            ("slug",),
            write_document,
            read_only=False,
        ),
        Tool(
            "list_versions",
            "The history of a document, as the board's History panel shows it: one line per "
            "version, newest first, with its number, time, author and name. Edits by one author "
            "less than 10 minutes apart are one version. Only markdown and HTML documents have "
            "a history.",
            {"slug": _STR},
            ("slug",),
            list_versions,
            read_only=True,
        ),
        Tool(
            "restore_version",
            "Bring an older version of a document back (version is a number from list_versions). "
            "It is saved as a new version, so nothing is lost. Files of the repository cannot be "
            "restored.",
            {"slug": _STR, "version": _INT},
            ("slug", "version"),
            restore_version,
            read_only=False,
        ),
        Tool(
            "name_version",
            "Give a version of a document a name, such as 'Before the review'. A named version "
            "is never deleted by the retention rule. An empty name takes the name away.",
            {"slug": _STR, "version": _INT, "name": _STR},
            ("slug", "version", "name"),
            name_version,
            read_only=False,
        ),
        Tool(
            "add_image",
            "Copy a picture file (PNG, JPEG or WebP) in for a document, then use the returned "
            "address in write_document. document is the document's slug; path is the file "
            "(absolute, or relative to the project); name is optional.",
            {"document": _STR, "path": _STR, "name": _STR},
            ("document", "path"),
            add_image,
            read_only=False,
        ),
        Tool(
            "add_data",
            "Copy a JSON, JSONL or CSV file in for a document, for its react blocks and scripts to read "
            'by name. In a react block: import { data } from "deskc"; data("sales.csv"). In '
            'an html script: deskcData("sales.csv"). CSV gives a list of rows, a number '
            "where a cell is one. document is the slug; path is the file (absolute, or relative "
            "to the project); name is optional (lower case letters, digits, dashes, then .json "
            "or .csv). At most 2 MB for all the data of a document. Same name replaces.",
            {"document": _STR, "path": _STR, "name": _STR},
            ("document", "path"),
            add_data,
            read_only=False,
        ),
        Tool(
            "remove_data",
            "Delete one data file of a document.",
            {"document": _STR, "name": _STR},
            ("document", "name"),
            remove_data,
            read_only=False,
        ),
        Tool(
            "propose_option",
            "Add or replace one design option as a full HTML page. Pass view (for example "
            "web:/sales/invoices) and title to create a new design. width is the design width "
            "of the page in CSS pixels (320 to 2560), for example 1280 for a desktop page or 390 "
            "for a phone page. The board renders the page in a viewport of that width and scales "
            "it to fit the window, so people can compare full layouts. Give every option of one "
            "design the same width. Do not put zoom or a fixed body width in the HTML. Without "
            "width the page is as wide as the window.",
            {
                "design": _STR,
                "option_id": _STR,
                "html": _STR,
                "note": _STR,
                "serves": _STR_LIST,
                "view": _STR,
                "title": _STR,
                "width": _WIDTH,
            },
            ("design", "option_id", "html", "note"),
            propose_option,
            read_only=False,
        ),
        Tool(
            "list_stories",
            "The stories of the project's component catalog (Storybook): id, title, name and "
            "component file. Pass query to filter by text. Fails with the command to start the "
            "catalog when it is not running.",
            {"query": _STR},
            (),
            list_stories,
            read_only=True,
        ),
        Tool(
            "propose_story_option",
            "Add or replace one design option that shows a real story of the component catalog "
            "(an id from list_stories). The option renders the true component. Same design, "
            "view, title, note, serves and width arguments as propose_option. Use it to compare "
            "variants of real components, for example two stories of one Button.",
            {
                "design": _STR,
                "option_id": _STR,
                "story": _STR,
                "note": _STR,
                "serves": _STR_LIST,
                "view": _STR,
                "title": _STR,
                "width": _WIDTH,
            },
            ("design", "option_id", "story", "note"),
            propose_story_option,
            read_only=False,
        ),
        Tool(
            "propose_url_option",
            "Add or replace one design option that shows a page of the running app (an address "
            "on this computer, for example http://localhost:5173/settings). The option shows the "
            "real page. Same design, view, title, note, serves and width arguments as "
            "propose_option; use width 1280 for a desktop page. The result lists warnings, for "
            "example when nothing answers or the app refuses to be framed.",
            {
                "design": _STR,
                "option_id": _STR,
                "url": _STR,
                "note": _STR,
                "serves": _STR_LIST,
                "view": _STR,
                "title": _STR,
                "width": _WIDTH,
            },
            ("design", "option_id", "url", "note"),
            propose_url_option,
            read_only=False,
        ),
        Tool(
            "get_feedback",
            "The choices and notes that people left on the board and you have not handled yet. "
            "Each has an id, target (design/option or doc/slug), kind (note, changes = changes "
            "wanted, choice, image, answer, labeling) and text. answer is a choice in an ask block of a document: "
            "it has ask (the question), ask_id and choices. labeling means a labeling sitting ended (paused or finished); its text says how many items are done and left. image means the person pasted a screenshot (target "
            "shot/id): read the file at path. A note can have a pin: the spot the person clicked. On an "
            "HTML option or a document, pin.quote is the text the person selected, if any, and "
            "pin.text and pin.selector name the element. quote_found false means the page no longer "
            "has those words. On a story or app page, "
            "pin.x and pin.y are fractions of the visible frame. Pass design to limit it to one "
            "design.",
            {"design": _STR},
            (),
            get_feedback,
            read_only=True,
        ),
        Tool(
            "reply_feedback",
            "Answer one feedback event by id: text is an optional reply the person sees next to "
            "their note, and the event is marked handled (set handled false to only reply).",
            {"id": _STR, "text": _STR, "handled": _BOOL},
            ("id",),
            reply_feedback,
            read_only=False,
        ),
        Tool(
            "wait_for_feedback",
            "Wait until a person chooses an option or leaves a note you have not handled, then "
            "return it. Returns at once if something is waiting, and an empty list after "
            "timeout seconds (1 to 300, default 120). Use it after you propose options.",
            {"timeout": _SECONDS, "design": _STR},
            (),
            wait_for_feedback,
            read_only=True,
        ),
        Tool(
            "write_design_css",
            "Create or replace the stylesheet shared by every option of a design (design must be "
            "a name you already use in propose_option). Each option links it with "
            '<link rel="stylesheet" href="shared.css">. Put the common CSS here and keep each '
            "option's own CSS small. The board reloads the design's pages when it changes.",
            {"design": _STR, "css": _STR},
            ("design", "css"),
            write_design_css,
            read_only=False,
        ),
        Tool(
            "patch_option",
            "Replace one exact piece of an option's HTML without sending the whole page. find "
            "must appear exactly once in the page (include enough context to be unique), else "
            "the call fails and says how many times it matched.",
            {"design": _STR, "option_id": _STR, "find": _STR, "replace": _STR},
            ("design", "option_id", "find", "replace"),
            patch_option,
            read_only=False,
        ),
        Tool(
            "patch_document",
            "Replace one exact piece of a document or slides without sending the whole text. "
            "find is text of the stored source (markdown or html) and must appear exactly once, "
            "else the call fails and lists the line of each match. section (a heading, or a "
            "slide number) limits the change to that part, so a text that is in several parts "
            "is found once; a wrong heading lists the headings.",
            {"slug": _STR, "find": _STR, "replace": _STR, "section": _STR},
            ("slug", "find", "replace"),
            patch_document,
            read_only=False,
        ),
        Tool(
            "point_at",
            "Show on the board what you are looking at, before you change it. target is "
            "design/option (for example web-sales-invoices/b) or doc/slug. note is a few words.",
            {"target": _STR, "note": _STR},
            ("target", "note"),
            point_at,
            read_only=True,
        ),
    )
}


FEEDBACK_TOOLS = ("get_feedback", "reply_feedback", "wait_for_feedback")
# Tools that put something on the board. The first one starts the hub and adds the project to it,
# and each result carries the board link for the agent to give to the person.
BOARD_TOOLS = (
    "propose_option",
    "propose_story_option",
    "propose_url_option",
    "write_document",
    "restore_version",
    "write_design_css",
    "patch_option",
    "patch_document",
)
PROPOSE_TOOLS = ("propose_option", "propose_story_option", "propose_url_option")


class RpcError(Exception):
    """A JSON-RPC error answer."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _check_arguments(tool: Tool, arguments: Any) -> dict[str, Any]:  # noqa: ANN401 (parsed JSON)
    """Return the arguments, or raise a tool error that tells the agent what is wrong."""
    if not isinstance(arguments, dict):
        msg = "arguments must be an object"
        raise ValueError(msg)  # noqa: TRY004 (shown to the agent as a tool error)
    args = cast("dict[str, Any]", arguments)
    for name in tool.required:
        if name not in args:
            msg = f"missing argument: {name}"
            raise ValueError(msg)
    for name, value in args.items():
        schema = tool.properties.get(name)
        if schema is None:
            msg = f"unknown argument: {name}"
            raise ValueError(msg)
        if schema["type"] == "string" and not isinstance(value, str):
            msg = f"argument {name} must be a string"
            raise ValueError(msg)
        if schema["type"] == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
            msg = f"argument {name} must be a whole number"
            raise ValueError(msg)
        if schema["type"] == "boolean" and not isinstance(value, bool):
            msg = f"argument {name} must be true or false"
            raise ValueError(msg)
        if schema["type"] == "array" and not (
            isinstance(value, list) and all(isinstance(v, str) for v in cast("list[Any]", value))
        ):
            msg = f"argument {name} must be a list of strings"
            raise ValueError(msg)
    return args


def call_tool(name: str, arguments: Any) -> dict[str, Any]:  # noqa: ANN401 (parsed JSON)
    """Run a tool and return the ``tools/call`` result.

    A refused input (bad name, missing file) is a result with ``isError`` set, so the agent
    reads the reason. An unknown tool is a protocol error.
    """
    tool = TOOLS.get(name)
    if tool is None:
        raise RpcError(INVALID_PARAMS, f"unknown tool: {name}")
    try:
        text, is_error = _run_tool(tool, arguments), False
    except KeyError as exc:
        text, is_error = f"unknown name: {exc}", True
    except (ValueError, FileNotFoundError, ConnectionError) as exc:
        text, is_error = str(exc) or exc.__class__.__name__, True
    except Exception as exc:  # noqa: BLE001 (one failing tool must not end the server)
        LOG.exception("tool %s failed", name)
        text, is_error = f"{exc.__class__.__name__}: {exc}", True
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _run_tool(tool: Tool, arguments: Any) -> str:  # noqa: ANN401 (parsed JSON)
    """The text a tool answers with, plus the board link and a reminder of waiting feedback."""
    args = _check_arguments(tool, arguments)
    output = tool.run(**args)
    text = output if isinstance(output, str) else json.dumps(output)
    if tool.name in BOARD_TOOLS and SESSION.registration is not None:
        url = SESSION.registration.url
        if tool.name in PROPOSE_TOOLS:
            text += f"\n\nAll options: {url}#{args['design']} (give this link to the person)"
            text += f"\nSee it: {url}#{args['design']}/{args['option_id']}"
        else:
            text += f"\n\nBoard: {url} (give this link to the person)"
    if tool.name not in FEEDBACK_TOOLS:
        waiting = len(SESSION.project.unhandled())
        if waiting:
            text += f"\n\n{waiting} unhandled feedback event(s): call get_feedback."
    return text


def handle(method: str, params: dict[str, Any]) -> dict[str, Any]:
    """Return the result of one request, or raise ``RpcError``."""
    if method == "initialize":
        asked = params.get("protocolVersion")
        client = params.get("clientInfo")
        if isinstance(client, dict) and isinstance(cast("dict[str, Any]", client).get("name"), str):
            AUTHOR["name"] = str(cast("dict[str, Any]", client)["name"])[:40]
        return {
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "deskc", "version": __version__},
            "instructions": INSTRUCTIONS,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [t.listing() for t in TOOLS.values()]}
    if method == "tools/call":
        return call_tool(params.get("name", ""), params.get("arguments", {}))
    raise RpcError(METHOD_NOT_FOUND, f"method not found: {method}")


def answer(line: str, before_call: Callable[[str], None] | None = None) -> dict[str, Any] | None:
    """Return the JSON-RPC answer to one incoming line, or None when no answer is due.

    ``before_call`` runs before each tool call, with the tool's name. ``run`` uses it to start
    the board and to restart a stopped one.
    """
    try:
        loaded: Any = json.loads(line)
    except json.JSONDecodeError:
        return {"jsonrpc": "2.0", "id": None, "error": _error(PARSE_ERROR, "invalid JSON")}
    if not isinstance(loaded, dict):
        return {"jsonrpc": "2.0", "id": None, "error": _error(INVALID_REQUEST, "not an object")}
    message = cast("dict[str, Any]", loaded)
    method = message.get("method")
    if not isinstance(method, str):
        return None  # a response from the client: nothing to answer
    if "id" not in message:
        return None  # a notification, such as notifications/initialized
    params = message.get("params")
    if method == "tools/call" and before_call is not None:
        tool_name = cast("dict[str, Any]", params).get("name") if isinstance(params, dict) else None
        before_call(tool_name if isinstance(tool_name, str) else "")
    try:
        result = handle(method, cast("dict[str, Any]", params) if isinstance(params, dict) else {})
    except RpcError as exc:
        return {"jsonrpc": "2.0", "id": message["id"], "error": _error(exc.code, exc.message)}
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}


def _error(code: int, message: str) -> dict[str, Any]:
    return {"code": code, "message": message}


def keep_board() -> Callable[[str], None]:
    """Return a function that makes sure the hub runs and this project is on it.

    It acts when the project already has a design or a document, or when the tool about to run
    puts something on the board. A project the agent only reads from never gets a board, so the
    hub's list holds only projects that have something to show.

    It never raises: a hub that cannot start must not stop the tools, because they write files
    that the board shows later.
    """

    def keep(tool: str = "") -> None:
        if tool not in BOARD_TOOLS and not SESSION.project.has_content():
            return
        try:
            registration = hub.register(SESSION.project.root)
        except (TimeoutError, OSError, ValueError) as exc:
            LOG.warning("the board is not running: %s", exc)
            return
        if registration != SESSION.registration:
            SESSION.registration = registration
            LOG.info(
                "board: %s (all boards: %s, log: %s)",
                registration.url,
                registration.home,
                hub.log_path(),
            )

    return keep


def run(
    root: Path | None = None,
    *,
    keep: bool = True,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Serve the tools on stdio until the client closes it.

    With ``keep`` it makes sure the hub runs and this project is on it, and checks again before
    each tool call.
    """
    if root is not None:
        configure(root)
    source = stdin or sys.stdin
    sink = stdout or sys.stdout
    before = keep_board() if keep else None
    if before is not None:
        before("")
    for line in source:
        if not line.strip():
            continue
        reply = answer(line, before)
        if reply is not None:
            sink.write(json.dumps(reply) + "\n")
            sink.flush()
