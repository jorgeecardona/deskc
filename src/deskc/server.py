"""The hub: one process per user that serves the board of every project.

Run: ``deskc serve``. The hub listens on ``127.0.0.1:8765``. Each project has its own address,
``<name>.localhost:8765``, and ``localhost:8765`` lists them all.

- The hub watches ``product/designs/`` and ``product/docs/`` of each project that has an open page.
  A changed file is pushed to every open page of that project, whoever changed it: a person on the
  page, or an agent through the MCP server.
- What the agent is doing, and which people have a page open, is relayed live to the pages of that
  project (not saved).
- A request is served only when its ``Host`` is ``localhost``, ``127.0.0.1`` or ``*.localhost``,
  and a ``POST`` only when its ``Origin`` (if it has one) is the page's own address. This stops a
  web page from another site from driving the board.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import itertools
import json
import os
import queue
import re
import signal
import sys
import threading
import time
import uuid
import webbrowser
from collections.abc import Callable
from dataclasses import asdict
from email.message import Message
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import FrameType
from typing import Any, cast
from urllib.parse import parse_qs, quote, urlsplit

from deskc import __version__, catalog, discover, hub
from deskc.addspace import add_space
from deskc.asks import ASK_RUNNER, has_ask, with_answers
from deskc.charts import chart_runner, has_chart
from deskc.code import CODE_RUNNER, HIGHLIGHT_FILE, HIGHLIGHT_URL, has_code
from deskc.data import data_stamp, with_data
from deskc.declarations import open_folds, short_headings
from deskc.events import Notifier
from deskc.export import PAPERS, ExportError, page_url, to_pdf
from deskc.fonts import FONT_FILES
from deskc.formulas import KATEX_FILES, MATH_RUNNER, has_math
from deskc.kinds import SPECS, DocumentKind, kind_of
from deskc.label_block import LABEL_RUNNER, Sittings, counts_of, has_label, with_state
from deskc.log import LOG
from deskc.notebook_look import clean_look, looks_for_board
from deskc.pdf import PDF_MARK, PDFJS_FILES, pdf_token, token_ok
from deskc.projects import Registry
from deskc.react import REACT_FILE, REACT_RUNNER, REACT_URL, has_react
from deskc.render import (
    IMAGE_ZOOM,
    MERMAID_FILE,
    MERMAID_RUNNER,
    MERMAID_URL,
    MERMAID_ZOOM,
    has_mermaid,
)
from deskc.reports import PageReport, parse_report, version_of, with_report
from deskc.search import SearchIndex
from deskc.spaces import ConfigError
from deskc.store import (
    ASSET_FILE,
    MAX_SHOT_BYTES,
    SHOT_FILE,
    Project,
    load_document,
    parse_pin,
    render_page,
)
from deskc.tables import TABLE_RUNNER, has_table
from deskc.wrapper import TOKEN, wrapper_page
from deskc.wrapper import token_ok as hub_token_ok

STATIC = Path(__file__).parent / "static"
POLL_SECONDS = 0.25
KEEPALIVE_SECONDS = 15
SLOW_PASS_SECONDS = 0.1
SLOW_REQUEST_SECONDS = 0.5
# Python hands the GIL to a waiting thread every 5 ms. A request that makes 600 file calls waits
# for the GIL after each one while another thread (a search index, a watcher) computes: 2.3 s.
SWITCH_SECONDS = 0.0005
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
LABEL = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
# Agent pages run scripts in an origin of their own, so they cannot choose or write notes.
# A page may use its own code, styles, images and fonts (inline, data:, blob:, or this hub), and
# nothing else: no request leaves the page, so a document from a cloned repo cannot send the
# board's data out. ``connect-src``, ``form-action``, ``frame-src`` and ``base-uri`` are shut.
# Forms and pop-ups are blocked by the sandbox itself.
FRAME_RULES = (
    "default-src 'none'",
    "script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "media-src 'self' data: blob:",
    "connect-src 'none'",
    "form-action 'none'",
    "frame-src 'none'",
    "base-uri 'none'",
)
# The board page itself. It runs only its own inline script and style, reads from this hub, and
# frames this hub's pages and the running app of a url option (this computer only: ``check_page_url``).
LOOPBACK_FRAMES = " ".join(
    f"{scheme}://{host}:*"
    for scheme in ("http", "https")
    for host in ("localhost", "127.0.0.1", "*.localhost")
)
BOARD_POLICY = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self' 'unsafe-inline'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self'",
        f"frame-src 'self' {LOOPBACK_FRAMES}",
        "form-action 'none'",
        "base-uri 'none'",
        "object-src 'none'",
        "frame-ancestors 'none'",
    )
)
SANDBOXED = {"Content-Security-Policy": "; ".join(("sandbox allow-scripts", *FRAME_RULES))}
VENDORED = {
    MERMAID_URL: MERMAID_FILE,
    REACT_URL: REACT_FILE,
    HIGHLIGHT_URL: HIGHLIGHT_FILE,
    **KATEX_FILES,
    **FONT_FILES,
    **PDFJS_FILES,
}  # served by exact name only
VENDORED_TYPES = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".woff2": "font/woff2",
}
PRINTING = {
    "Content-Security-Policy": "; ".join(("sandbox allow-scripts allow-modals", *FRAME_RULES))
}


def frame_headers(*, pdf: bool = False, printing: bool = False) -> dict[str, str]:
    """The security headers of a page of an agent.

    A document of the PDF kind may also read its one file from this hub (``connect-src 'self'``):
    the file is sent only with the token in the page. The kind of the document decides, never the
    text of the page: a document that only names the viewer does not get it.

    The page has no ``frame-ancestors``: its frame is inside the wrapper, which has an opaque
    origin, and Chromium then refuses every ``frame-ancestors`` value (measured, 23-12-2026). The
    page is given only with the hub token that the wrapper puts in its address, and the wrapper
    carries ``frame-ancestors``.
    """
    headers = dict(PRINTING if printing else SANDBOXED)
    if pdf:
        headers["Content-Security-Policy"] = headers["Content-Security-Policy"].replace(
            "connect-src 'none'", "connect-src 'self'"
        )
    return headers


SLIDE_PAGE = "@page{size:1280px 720px"  # a slide deck prints at the size of its slides
IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
MAX_POST_BYTES = 1024 * 1024  # every post but a screenshot
OPEN_COOLDOWN_SECONDS = 600  # a project's page is opened for the person at most this often


# A heading shows a "#" on hover: pressing it puts the address of the heading in the address bar.
HEADING_LINK_STYLE = (
    "<style>:is(h1,h2,h3,h4,h5,h6):hover{cursor:pointer}"
    ":is(h1,h2,h3,h4,h5,h6):hover::after{content:' #';color:#8a8f8d}</style>"
)


class Feed:
    """Send each message to every open page of one project, and remember where the agents are."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._agents: dict[str, tuple[float, dict[str, Any]]] = {}
        self.boot_id: str = str(uuid.uuid4())
        self._revision: int = 0

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
        return q

    def subscribe_with_hello(self) -> tuple[queue.Queue[dict[str, Any]], int]:
        """Subscribe and return the queue with the revision at subscribe time.

        The caller puts a hello message on the queue using the returned revision so the
        page knows the board state at the moment it connected. Any publish after subscribe
        is queued after the hello, so no change is lost.
        """
        q: queue.Queue[dict[str, Any]] = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
            revision = self._revision
        return q, revision

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.remove(q)

    def set_agent(self, message: dict[str, Any]) -> None:
        """Remember where an agent is, so a page that opens later sees it, and tell open pages."""
        with self._lock:
            self._agents[message["id"]] = (time.time(), message)
        self.publish(message)

    def agents_now(self) -> list[dict[str, Any]]:
        """Each known agent's last message, with ``age`` in seconds."""
        with self._lock:
            return [{**m, "age": round(time.time() - at, 1)} for at, m in self._agents.values()]

    def count(self) -> int:
        """The number of open pages."""
        with self._lock:
            return len(self._subscribers)

    def publish(self, message: dict[str, Any]) -> None:
        with self._lock:
            self._revision += 1
            for q in self._subscribers:
                q.put(message)


class Shared:
    """One answer for the requests that ask for it together, kept until its files change.

    Every open page asks for the whole board, and after a restart they all ask at once. Making it
    reads every document, so it is made once and reused while ``stamp`` gives the same value.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._turns = itertools.count()
        self._checked = -1
        self._stamp: object = None
        self._body = b""

    def get(self, stamp: Callable[[], object], make: Callable[[], bytes]) -> bytes:
        """The bytes ``make`` gives for the files as they are no earlier than this call."""
        arrived = next(self._turns)
        with self._lock:
            # A look at the files that began after this request arrived has seen every change
            # made before it, so the requests that waited for that look share it.
            if self._checked < arrived:
                began = next(self._turns)
                now = stamp()
                if now != self._stamp:
                    self._body = make()
                    self._stamp = now
                self._checked = began
            return self._body


class ProjectBoard:
    """A project with its feed and the last file snapshot the watcher took."""

    def __init__(self, project: Project) -> None:
        self.project = project
        self.feed = Feed()
        self.seen: dict[str, float] | None = None  # None until the first page opens
        self.opened_at: float | None = None  # when the hub last opened a page for this project
        self.reports: dict[str, PageReport] = {}  # by target, what each page last reported
        self.search = SearchIndex()
        self.listed = Shared()  # the answer of /api/board
        self.last_pass_seconds: float = 0.0  # how long the last watcher pass took
        self.last_pass_at: float = 0.0  # monotonic time of the last watcher pass


class Boards:
    """The boards of every registered project."""

    def __init__(self, registry: Registry) -> None:
        self.registry = registry
        self._lock = threading.Lock()
        self._boards: dict[str, ProjectBoard] = {}
        self.dropped: tuple[str, ...] = ()  # projects left out at start: nothing in them

    def get(self, name: str) -> ProjectBoard | None:
        """The board called ``name``, or None when no such project is registered."""
        project = self.registry.get(name)
        if project is None:
            return None
        with self._lock:
            board = self._boards.get(name)
            if board is None or board.project != project:
                board = self._boards[name] = ProjectBoard(project)
            return board

    def add(self, root: Path) -> ProjectBoard:
        """Register ``root`` if it is new and return its board."""
        project = self.registry.register(root)
        LOG.info("[%s] project at %s", project.name, project.root)
        board = self.get(project.name)
        assert board is not None  # noqa: S101 (it was just registered)
        return board

    def forget(self, name: str) -> bool:
        with self._lock:
            self._boards.pop(name, None)
        return self.registry.forget(name)

    def all(self) -> list[ProjectBoard]:
        boards = (self.get(p.name) for p in self.registry.projects())
        return [b for b in boards if b is not None]


def _building(index: SearchIndex) -> dict[str, str]:
    """The headers that say how far the search index is, when it is not ready."""
    if not index.building:
        return {}
    return {"X-Deskc-Building": f"{index.done}/{index.total}"}


def shorten_switch_interval() -> None:
    """Make Python hand the GIL to a waiting thread every ``SWITCH_SECONDS``, not every 5 ms."""
    sys.setswitchinterval(SWITCH_SECONDS)


def publish_file_changes(board: ProjectBoard) -> None:
    """Run one pass of the watcher for ``board``: send one ``files`` message with all changes.

    With no open page it sends nothing and clears ``board.seen``, so the first page that opens
    starts from a fresh snapshot. The first pass after that only takes the snapshot.
    """
    if board.feed.count() == 0:
        board.seen = None
        return
    now = board.project.snapshot()
    before = board.seen
    board.seen = now
    if before is None:
        return
    changes: list[dict[str, str]] = []
    for name in sorted(now.keys() | before.keys()):
        if now.get(name) != before.get(name):
            what = "added" if name not in before else "removed" if name not in now else "changed"
            changes.append({"path": name, "what": what})
    board.project.note_file_edits([c["path"] for c in changes if c["what"] != "removed"])
    if changes:
        LOG.info(
            "[%s] %d file(s) changed (%d pages open)",
            board.project.name,
            len(changes),
            board.feed.count(),
        )
        board.feed.publish({"type": "files", "changes": changes})


def watch_files(boards: Boards) -> None:
    """Publish a ``file`` message each time a watched file of a project with open pages changes."""
    while True:
        time.sleep(POLL_SECONDS)
        for board in boards.all():
            start = time.monotonic()
            try:
                publish_file_changes(board)
            except Exception:  # noqa: BLE001
                LOG.exception("[%s] watcher pass failed", board.project.name)
            board.last_pass_seconds = time.monotonic() - start
            board.last_pass_at = time.monotonic()
            if board.last_pass_seconds > SLOW_PASS_SECONDS:
                LOG.warning(
                    "[%s] slow watcher pass %.3fs", board.project.name, board.last_pass_seconds
                )


# Added to every option and document page. The board cannot reach into a sandboxed frame, so the
# page does these on a message from the board: it goes to a part, reports the spot a person pins,
# and draws the pin markers. A marker is drawn only while its element is found with the same text,
# and a comment on selected text only while those words are found. It also marks what is new in a
# document: it compares the two sources, so what a page's own script draws is not marked.
PAGE_BRIDGE = """<script>
(() => {
let pinning = false, swallow = false, pins = [], draft = null, layer = null;
const label = (el) => {
  if (el === document.body || el === document.documentElement) return null;
  const t = el.innerText || el.getAttribute("aria-label") || el.getAttribute("alt") || el.value || el.textContent || "";
  return Array.from(String(t).replace(/\\s+/g, " ").trim()).slice(0, 80).join("") || null;
};
const selectorOf = (el) => {
  const parts = [];
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    if (n.id) { parts.unshift("#" + CSS.escape(n.id)); break; }
    if (n === document.body || n === document.documentElement) { parts.unshift(n.localName); break; }
    let i = 1;
    for (let s = n.previousElementSibling; s; s = s.previousElementSibling) if (s.localName === n.localName) i++;
    parts.unshift(`${CSS.escape(n.localName)}:nth-of-type(${i})`);
  }
  return parts.join(" > ");
};
(() => {
  const versions = window.deskcChanges;
  if (!versions) return;
  const blocks = (root) => [...root.querySelectorAll("h1,h2,h3,h4,h5,h6,p,li,pre,tr,blockquote,figcaption,dt,dd,svg,img")]
    .filter((el) => !el.parentElement.closest("svg"));
  const key = (el) => el.localName + " " + (el.localName === "img" ? el.getAttribute("src")
    : (el.localName === "svg" ? el.innerHTML : el.textContent).replace(/\\s+/g, " ").trim());
  const parsed = (source) => blocks(new DOMParser().parseFromString(source, "text/html")).map(key);
  const had = new Map();
  for (const k of parsed(versions.old)) had.set(k, (had.get(k) || 0) + 1);
  const fresh = new Set();
  for (const k of parsed(versions.now)) {
    if (had.get(k) > 0) had.set(k, had.get(k) - 1);
    else fresh.add(k);
  }
  for (const el of blocks(document)) if (fresh.has(key(el))) el.setAttribute("data-deskc-new", "");
  const style = document.createElement("style");
  style.textContent = "[data-deskc-new]{background:#f2e9bf}"
    + "svg[data-deskc-new],img[data-deskc-new]{outline:2px solid #8c2f1b}";
  document.documentElement.append(style);
})();
// A list of a long document's headings, in the empty margin beside it when there is room.
(() => {
  if (!window.deskcDocument || window.deskcSlides) return;
  const headings = [...document.querySelectorAll("h2, h3")];
  if (headings.length < 3) return;
  const nav = document.createElement("nav");
  const style = document.createElement("style");
  style.textContent = "[data-deskc]{position:fixed;top:32px;left:20px;max-height:calc(100vh - 64px);overflow:auto;"
    + "font:13px/1.35 system-ui}[data-deskc] button{all:unset;display:block;overflow-wrap:anywhere;cursor:pointer;color:#5b6477;padding:4px 0}"
    + "[data-deskc] button:hover{color:#1d2433}[data-deskc] button.sub{padding-left:12px}@media print{[data-deskc]{display:none}}";
  nav.setAttribute("data-deskc", "contents");
  for (const h of headings) {
    const b = document.createElement("button");
    // A card's heading and a dotted name are listed by their short name, with the full name on
    // hover. A long name may wrap at "_" and ".".
    const full = h.querySelector(".deskc-name")?.title || h.textContent.trim();
    const short = h.dataset.short || window.deskcShortNames?.[full];
    b.textContent = (short || full).replace(/([_.])(?=[^\\s\\d])/g, "$1\u200b");
    b.title = full;
    if (h.dataset.kind) b.dataset.kind = h.dataset.kind;
    // A name with a formula is copied as the card draws it: its short name is TeX source.
    const name = h.querySelector(".deskc-name .math")?.closest(".deskc-name");
    if (name) {
      const copy = () => b.replaceChildren(...name.cloneNode(true).childNodes);
      copy();
      addEventListener("deskc-drawn", copy);
    }
    if (h.localName === "h3") b.className = "sub";
    b.onclick = () => h.scrollIntoView({ behavior: "smooth" });
    nav.append(b);
  }
  const place = () => {
    // The margin left of the text. Outside <body>, so pins and quotes do not see the list.
    const box = document.body.getBoundingClientRect();
    const room = box.left + parseFloat(getComputedStyle(document.body).paddingLeft);
    nav.style.display = room >= 190 ? "" : "none";
    nav.style.width = `${Math.min(240, room - 40)}px`;
  };
  document.documentElement.append(style, nav);
  place();
  addEventListener("resize", place);
})();
// The page's text as one string, and where each text node starts in it.
const pageText = () => {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => n.parentElement.closest("script, style") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
  });
  const nodes = [];
  let all = "";
  for (let n = walker.nextNode(); n; n = walker.nextNode()) { nodes.push([n, all.length]); all += n.data; }
  return { all, nodes };
};
// The range of the text between two offsets of the page's text.
const span = (nodes, from, to) => {
  const point = (offset, end) => {
    const [node, start] = nodes.findLast(([, at]) => end ? at < offset : at <= offset);
    return [node, offset - start];
  };
  const range = document.createRange();
  range.setStart(...point(from, false));
  range.setEnd(...point(to, true));
  return range;
};
// The range of a quoted comment, or null when its words are gone or could be in two places.
const locate = (p) => {
  const { all, nodes } = pageText();
  const before = p.prefix || "", after = p.suffix || "";
  let at = all.indexOf(before + p.quote + after);
  if (at >= 0) at += before.length;
  else if (all.indexOf(p.quote) === all.lastIndexOf(p.quote)) at = all.indexOf(p.quote);
  if (at < 0) return null;
  return span(nodes, at, at + p.quote.length);
};
const highlightStyle = () => {
  if (document.getElementById("deskc-highlight")) return;
  const style = document.createElement("style");
  style.id = "deskc-highlight";
  style.textContent = "::highlight(deskc){background:#ffd98a;color:#1d2433}::highlight(deskc-find){background:#ffe14d;color:#1d2433}";
  document.documentElement.append(style);
};
const highlight = (ranges) => {
  if (!window.Highlight) return;
  highlightStyle();
  CSS.highlights.set("deskc", new Highlight(...ranges));
};
// A card folds long text (DK-27). Whatever is found, linked or commented in a fold opens it, and
// printing opens them all.
const reveal = (node) => {
  for (let d = (node?.nodeType === 1 ? node : node?.parentElement)?.closest("details.deskc-fold"); d;
    d = d.parentElement.closest("details.deskc-fold")) d.open = true;
};
// Selecting words of a folded text does not open or close it.
addEventListener("click", (e) => {
  if (e.target.closest?.("details.deskc-expl > summary") && !getSelection().isCollapsed) e.preventDefault();
});
addEventListener("beforeprint", () => {
  for (const d of document.querySelectorAll("details.deskc-fold")) d.open = true;
});
// Words a person searched for are marked for a few seconds, and the first is scrolled to. Letters
// are folded as the search folds them: lower case, no accents.
const fold = (text) => {
  let out = "";
  const origin = [];
  for (let i = 0; i < text.length; i++) {
    for (const c of text[i].normalize("NFKD").replace(/\\p{M}/gu, "").toLowerCase()) { out += c; origin.push(i); }
  }
  return { out, origin };
};
let found = 0;
const find = (words, part) => {
  clearTimeout(found);
  if (window.Highlight) CSS.highlights.delete("deskc-find");
  if (!Array.isArray(words) || !window.Highlight) return;
  const { all, nodes } = pageText();
  const page = fold(all);
  const spans = [];
  for (const w of words.slice(0, 6)) {
    const word = fold(String(w).slice(0, 100)).out;
    for (let at = word ? page.out.indexOf(word) : -1; at >= 0 && spans.length < 300; at = page.out.indexOf(word, at + word.length)) {
      spans.push([page.origin[at], page.origin[at + word.length - 1] + 1]);
    }
  }
  const heading = part ? findPart(part) : null;  // the heading the search hit is under
  if (!spans.length) return heading?.scrollIntoView();
  spans.sort((a, b) => a[0] - b[0]);
  const ranges = spans.map(([a, b]) => span(nodes, a, b));
  for (const r of ranges) reveal(r.startContainer);
  highlightStyle();
  CSS.highlights.set("deskc-find", new Highlight(...ranges));
  const under = heading && ranges.find((r) => heading.compareDocumentPosition(r.startContainer) & Node.DOCUMENT_POSITION_FOLLOWING);
  const first = (under || ranges[0]).startContainer.parentElement;
  // The heading at the top, unless the first word under it would then be out of sight.
  if (heading && (!under || first.getBoundingClientRect().top - heading.getBoundingClientRect().top < innerHeight * 0.8)) heading.scrollIntoView();
  else if (first.getClientRects().length) first.scrollIntoView({ block: "center" });  // not on a slide that is hidden
  found = setTimeout(() => CSS.highlights.delete("deskc-find"), 6000);
};
const draw = () => {
  if (layer) layer.remove();
  const all = draft ? [...pins, draft] : pins;
  highlight(all.map(p => p.range).filter(Boolean));
  if (!all.length) return;
  layer = document.createElement("div");
  layer.style.cssText = "all:initial;position:fixed;inset:0;pointer-events:none;z-index:2147483647";
  const zoomed = document.querySelector("[data-deskc-zoom]");
  for (const p of all) {
    let r = null, ex = p.ex, ey = p.ey, at = null;
    if (p.quote) {
      r = p.range?.getClientRects()[0];
      at = p.range?.commonAncestorContainer;
      ex = 0; ey = 0;
    } else {
      let el = null;
      try { el = p.selector && document.querySelector(p.selector); } catch { el = null; }
      if (el && (label(el) || null) === (p.text || null)) r = el.getBoundingClientRect();
      at = el;
    }
    if (!r || (!r.width && !r.height)) continue;  // gone, or on a slide that is not shown
    if (zoomed && !zoomed.contains(at)) continue;  // behind the zoomed diagram
    const m = document.createElement("div");
    m.textContent = p.n;
    m.style.cssText = "all:initial;pointer-events:none;position:fixed;width:22px;height:22px;border-radius:50%;background:#d9480f;color:#fff;"
      + "border:2px solid #fff;box-shadow:0 1px 4px #0006;font:700 12px/22px system-ui;text-align:center;"
      + `transform:translate(${p.quote ? "-90%,-90%" : "-50%,-50%"});`
      + `left:${r.left + ex * r.width}px;top:${r.top + ey * r.height}px`;
    layer.append(m);
  }
  document.documentElement.append(layer);
};
const swallowEvent = (e) => { e.preventDefault(); e.stopImmediatePropagation(); };
for (const type of ["pointerdown", "mousedown", "mouseup"]) {
  addEventListener(type, (e) => { if (pinning || swallow) swallowEvent(e); }, true);
}
addEventListener("click", (e) => { if (pinning || swallow) { swallowEvent(e); swallow = false; } }, true);
addEventListener("pointerup", (e) => {
  if (!pinning || e.button !== 0) return;
  swallowEvent(e);
  pinning = false;
  swallow = true;
  setTimeout(() => { swallow = false; }, 300);
  document.documentElement.style.cursor = "";
  const el = document.elementFromPoint(e.clientX, e.clientY) || document.body;
  const r = el.getBoundingClientRect();
  const part = (v) => Math.min(1, Math.max(0, v));
  const pin = {
    space: "page",
    x: part((e.clientX + scrollX) / document.documentElement.scrollWidth),
    y: Math.max(0, e.clientY + scrollY),
    width: innerWidth, height: innerHeight,
    selector: selectorOf(el), text: label(el),
    ex: r.width ? part((e.clientX - r.left) / r.width) : 0.5,
    ey: r.height ? part((e.clientY - r.top) / r.height) : 0.5,
  };
  parent.postMessage({ deskc: "pinned", pin }, "*");
}, true);
// Selected words become the spot of a comment.
const selectionPin = () => {
  const selection = getSelection();
  if (!selection.rangeCount || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  const { all, nodes } = pageText();
  let start = null, end = null;
  for (const [node, from] of nodes) {
    if (!range.intersectsNode(node)) continue;
    const a = node === range.startContainer ? range.startOffset : 0;
    const b = node === range.endContainer ? range.endOffset : node.length;
    if (b <= a) continue;
    start ??= from + a;
    end = from + b;
  }
  if (start === null || !all.slice(start, end).trim()) return null;
  // Cut on whole characters: half of an emoji cannot be saved.
  const chars = (s) => s.replace(/^[\\udc00-\\udfff]|[\\ud800-\\udbff]$/g, "");
  const quote = chars(all.slice(start, Math.min(end, start + 500)));
  const el = range.commonAncestorContainer.nodeType === 1 ? range.commonAncestorContainer : range.commonAncestorContainer.parentElement;
  const r = range.getClientRects()[0] || el.getBoundingClientRect();
  return {
    space: "page",
    x: Math.min(1, Math.max(0, (r.left + scrollX) / document.documentElement.scrollWidth)),
    y: Math.max(0, r.top + scrollY),
    width: innerWidth, height: innerHeight,
    selector: selectorOf(el), text: label(el),
    quote, prefix: chars(all.slice(Math.max(0, start - 40), start)), suffix: chars(all.slice(start + quote.length, start + quote.length + 40)),
  };
};
let settle = 0;
document.addEventListener("selectionchange", () => {
  clearTimeout(settle);
  settle = setTimeout(() => { if (!pinning) parent.postMessage({ deskc: "selected", pin: selectionPin() }, "*"); }, 300);
});
// A drawn diagram changes the page's text, so quoted words are looked for again.
addEventListener("deskc-drawn", () => {
  for (const p of draft ? [...pins, draft] : pins) if (p.quote) p.range = locate(p);
  draw();
});
addEventListener("deskc-moved", draw);
addEventListener("toggle", draw, true);  // a fold moves what is below it
addEventListener("scroll", draw, true);
addEventListener("resize", draw);
// A link in a document must not load over the document. Another document opens on the board, and
// an outside address is offered by the board. A link to a part of this page works as always.
addEventListener("click", (e) => {
  const a = e.target.closest?.("a");
  const href = a?.getAttribute("href") ?? a?.getAttribute("xlink:href");  // a link in a diagram
  if (href == null || !window.deskcDocument || parent === window || e.defaultPrevented) return;
  const doc = href.match(/^(?:\\.\\/)?([a-z0-9][a-z0-9-]*)\\.(?:md|html)(?:#(.*))?$/) || href.match(/^#doc\\/([a-z0-9-]+)(?:\\/(.*))?$/);
  if (!doc && href.startsWith("#")) {
    const part = findPart(href.slice(1));
    if (part && !document.getElementById(href.slice(1))) { e.preventDefault(); part.scrollIntoView(); }
    return;
  }
  e.preventDefault();
  if (doc) parent.postMessage({ deskc: "open", slug: doc[1], part: doc[2] || "" }, "*");
  else parent.postMessage({ deskc: "link", href: String(a.href?.baseVal ?? a.href ?? href) }, "*");
});
// The name of each heading as GitHub makes it: its id, else its words. A second heading of one
// name is "name-1".
function headingNames() {
  const named = (text) => text.trim().toLowerCase().replace(/[^\\p{L}\\p{N}\\s_-]/gu, "").replace(/\\s/g, "-");
  const seen = {};
  return [...document.querySelectorAll("h1,h2,h3,h4,h5,h6")].map((h) => {
    const link = named(h.textContent);
    seen[link] = (seen[link] ?? -1) + 1;
    return [h, h.id || (seen[link] ? `${link}-${seen[link]}` : link)];
  });
}
// A part of a page: an element with that id, or the heading GitHub would name like that.
function findPart(name) {
  let id = name;
  try { id = decodeURIComponent(name); } catch { /* keep it as written */ }
  if (!id) return null;
  const heading = headingNames().find(([, n]) => n.toLowerCase() === id.toLowerCase());
  return document.getElementById(id) || heading?.[0];
}
// A press on a heading (not on a link, not a selection) asks the board for its address.
addEventListener("click", (e) => {
  const h = e.target.closest?.("h1,h2,h3,h4,h5,h6");
  if (!h || !window.deskcDocument || window.deskcSlides || parent === window || pinning) return;
  if (e.target.closest("a") || !getSelection().isCollapsed) return;
  const name = headingNames().find(([x]) => x === h)?.[1];
  if (name) parent.postMessage({ deskc: "heading", part: name }, "*");
});
// The board remembers how far a document was read, and sends the page back there.
let moved = 0;
addEventListener("scroll", () => {
  if (!window.deskcDocument || window.deskcSlides) return;
  clearTimeout(moved);
  moved = setTimeout(() => parent.postMessage({ deskc: "at", y: Math.round(scrollY) }, "*"), 200);
}, { passive: true });
addEventListener("load", () => parent.postMessage({ deskc: "ready" }, "*"));
// The notebook look (DK-23): a theme, fonts and size are attributes, the accent a variable.
// The styles of every choice are in the notebook page, so a change needs no reload.
function applyNotebookLook(look) {
  const root = document.documentElement;
  for (const key of ["theme", "mono", "text", "size"]) {
    const value = look && look[key];
    if (typeof value === "string" && /^[a-z]{1,12}$/.test(value)) root.setAttribute("data-nb-" + key, value);
    else root.removeAttribute("data-nb-" + key);
  }
  if (look && /^#[0-9a-f]{6}$/i.test(look.accent)) root.style.setProperty("--nb-accent", look.accent);
  else root.style.removeProperty("--nb-accent");
  dispatchEvent(new Event("resize"));
}
if (window.deskcNotebookLook) applyNotebookLook(window.deskcNotebookLook);
addEventListener("message", (e) => {
  const m = e.data;
  if (e.source !== parent || !m) return;
  if (m.deskc === "goto") Promise.resolve(window.deskcReady).then(() => {  // after diagrams
    const part = m.part && findPart(m.part);
    if (part) part.scrollIntoView();
    else if (m.y > 0) scrollTo(0, m.y);
    if (m.part) parent.postMessage({ deskc: "went", y: Math.round(scrollY) }, "*");
  });
  if (m.deskc === "find") Promise.resolve(window.deskcReady).then(() => find(m.words, m.part));
  if (m.deskc === "look") {  // the reader's style, text size and margins
    const style = document.documentElement.style;
    if (["sans", "serif", "editorial"].includes(m.style)) document.documentElement.dataset.style = m.style;
    if (m.scale >= 0.5 && m.scale <= 2) style.setProperty("--scale", m.scale); else style.removeProperty("--scale");
    if (/^([0-9]{3,4}px|none)$/.test(m.measure)) style.setProperty("--measure", m.measure); else style.removeProperty("--measure");
    dispatchEvent(new Event("resize"));  // the contents list finds its room
    dispatchEvent(new Event("deskc-moved"));  // pin markers follow
  }
  if (m.deskc === "nb-look") applyNotebookLook(m.look);
  if (m.deskc === "pin-mode") { pinning = m.on; document.documentElement.style.cursor = m.on ? "crosshair" : ""; }
  if (m.deskc === "pins") {
    if (draft?.quote && !m.draft) getSelection().removeAllRanges();
    pins = m.pins; draft = m.draft;
    for (const p of draft ? [...pins, draft] : pins) {
      if (p.quote) p.range = locate(p);
      if (p.range) reveal(p.range.startContainer);
    }
    draw();
  }
});
})();
addEventListener("keydown", (e) => {
  if (e.key === "Escape") parent.postMessage({ deskc: "key", key: "Escape" }, "*");
  // F shows the document full screen, also when the keyboard is inside the page.
  else if ((e.key === "f" || e.key === "F") && !e.ctrlKey && !e.metaKey && !e.altKey
    && !e.target.closest?.("input, textarea, select, [contenteditable]"))
    parent.postMessage({ deskc: "key", key: "f" }, "*");
});
</script>"""


def changes_script(project: Project, slug: str, page: str) -> str:
    """The version the person last read and the one served, for the bridge to mark what is new."""
    before = project.unread_version(slug)
    if before is None:
        return ""
    versions = json.dumps(
        {
            "old": render_page(before, project.data_folder(slug), project.look_of(slug)),
            "now": page,
        }
    ).replace("<", "\\u003c")
    return f"<script>window.deskcChanges = {versions};</script>"


def names_script(page: str) -> str:
    """The short names of the headings of a page, for its contents list. "" when there are none."""
    short = short_headings(page)
    if not short:
        return ""
    data = json.dumps(short).replace("<", "\\u003c")
    return f"<script>window.deskcShortNames = {data};</script>"


def with_title(page: str, title: str) -> str:
    """Return ``page`` with ``title`` as its ``<title>``, unless it has one or has nowhere to put it."""
    if "<title" in page.lower():
        return page
    head = re.search(r"<head[^>]*>|<meta charset=[^>]*>", page, re.IGNORECASE)
    if not head:
        return page
    return f"{page[: head.end()]}<title>{html.escape(title)}</title>{page[head.end() :]}"


# A page may not open a WebRTC connection: it sends UDP packets to any address, and no header stops
# it (22-12-2026 issue). The names are removed before any script of the page runs.
NO_WEBRTC = (
    "<script>for (const n of ['RTCPeerConnection', 'webkitRTCPeerConnection', 'RTCDataChannel', "
    "'RTCRtpSender', 'RTCRtpReceiver', 'RTCIceTransport', 'RTCDtlsTransport', 'RTCSctpTransport'])"
    " delete window[n];</script>"
)
DOCTYPE = re.compile(r"\s*<!doctype[^>]*>", re.IGNORECASE)


def before_the_page(page: str) -> str:
    """Return ``page`` with the script that removes WebRTC before its own scripts (after the doctype)."""
    found = DOCTYPE.match(page)
    end = found.end() if found else 0
    return page[:end] + NO_WEBRTC + page[end:]


def with_page_bridge(page: str) -> str:
    """Return ``page`` with the page bridge, and mermaid or React when the page uses it."""
    diagrams = MERMAID_RUNNER + MERMAID_ZOOM if has_mermaid(page) else ""
    tables = TABLE_RUNNER if has_table(page) else ""
    asks = ASK_RUNNER if has_ask(page) else ""
    labels = LABEL_RUNNER if has_label(page) else ""
    pictures = IMAGE_ZOOM if "<img" in page else ""
    react = REACT_RUNNER if has_react(page) else ""
    charts = chart_runner(with_bundle=not react) if has_chart(page) else ""
    formulas = MATH_RUNNER if has_math(page) else ""
    code = CODE_RUNNER if has_code(page) else ""
    return (
        before_the_page(page)
        + PAGE_BRIDGE
        + diagrams
        + tables
        + asks
        + labels
        + pictures
        + react
        + charts
        + formulas
        + code
    )


def parse_host(header: str | None) -> tuple[bool, str | None]:
    """Read a ``Host`` header. Returns ``(allowed, project name)``.

    ``localhost`` and ``127.0.0.1`` are the hub itself (name None). ``<name>.localhost`` is a
    project. Anything else is refused, which stops DNS rebinding.
    """
    if not header:
        return False, None
    host = header.lower()
    host = host.split("]")[0] + "]" if host.startswith("[") else host.split(":")[0]
    if host in LOCAL_HOSTS:
        return True, None
    label = host.removesuffix(".localhost")
    if label != host and LABEL.match(label):
        return True, label
    return False, None


# The log the board page shows: the last lines, and never more bytes than this.
LOG_LINES = 200
LOG_BYTES = 64 * 1024


def origin_ok(origin: str | None, host: str | None) -> bool:
    """Whether a request may change something: no ``Origin``, or the page's own address."""
    return origin is None or origin == f"http://{host}"


def board_page_asks(headers: Message) -> bool:
    """Whether the request comes from the board page itself and not from a frame inside it.

    A document runs in a sandboxed frame with an opaque origin: its requests carry ``Origin:
    null`` and ``Sec-Fetch-Site: cross-site``, and a custom header makes the browser ask first
    (the hub answers no). The board page sends ``X-Deskc-Board`` from its own origin.
    """
    if headers.get("X-Deskc-Board") != "1":
        return False
    if headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
        return False
    return origin_ok(headers.get("Origin"), headers.get("Host"))


class NeedsConfirmError(ValueError):
    """The answer comes from a document that runs its own code: the person must confirm it."""


class CodeLabelsError(ValueError):
    """A label from a document that runs its own code is refused."""


def agent_message(body: dict[str, Any]) -> dict[str, Any]:
    """Return the ``agent`` message for a posted body. Raises ``ValueError`` if it is invalid."""
    fields = {key: body.get(key) for key in ("id", "name", "color", "action")}
    if not all(isinstance(v, str) and v for v in fields.values()):
        msg = "id, name, color and action must be non-empty strings"
        raise ValueError(msg)
    target = body.get("target")
    if target is not None and not isinstance(target, str):
        msg = "target must be a string or null"
        raise ValueError(msg)
    return {"type": "agent", **{k: str(v)[:80] for k, v in fields.items()}, "target": target}


def presence_message(body: dict[str, Any]) -> dict[str, Any]:
    """Return the ``presence`` message for a posted body. Raises ``ValueError`` if it is invalid."""
    fields = {key: body.get(key) for key in ("id", "name", "color")}
    if not all(isinstance(v, str) and v for v in fields.values()):
        msg = "id, name and color must be non-empty strings"
        raise ValueError(msg)
    return {"type": "presence", **{k: str(v)[:80] for k, v in fields.items()}}


def home_page(boards: Boards, port: int) -> str:
    """The list of every project, as HTML."""
    rows: list[str] = []
    for board in boards.all():
        p = board.project
        url = f"http://{html.escape(p.name)}.localhost:{port}/"
        counts = f"{len(p.load_designs()) if p.designs.exists() else 0} designs, "
        counts += f"{len(p.load_documents()) if p.docs.exists() or p.outside() else 0} documents"
        rows.append(
            f'<li><a href="{url}">{html.escape(p.name)}</a> <small>{counts} · '
            f"{html.escape(str(p.root))}</small></li>"
        )
    body = (
        "".join(rows) or "<li>No project yet. Run <code>deskc open</code> in a project folder.</li>"
    )
    return (
        '<!doctype html><meta charset="utf-8"><title>deskc</title>'
        "<style>body{font:15px system-ui;margin:40px auto;max-width:640px;color:#1d2433}"
        "li{margin:8px 0}small{color:#5b6477}</style>"
        f"<h1>deskc</h1><p>Boards on this machine:</p><ul>{body}</ul>"
    )


def hub_status(boards: Boards, port: int) -> dict[str, object]:
    """What ``deskc restart`` reports: the version, and each project with what is in it."""
    projects: list[dict[str, object]] = []
    for board in boards.all():
        p = board.project
        found = p.root.is_dir()
        projects.append(
            {
                "name": p.name,
                "root": str(p.root),
                "url": f"http://{p.name}.localhost:{port}/",
                "missing": not found,
                "designs": len(p.load_designs()) if found and p.designs.exists() else 0,
                "documents": len(p.load_documents())
                if found and (p.docs.exists() or p.outside())
                else 0,
                "problem": p.spaces_problem() if found else None,
                "watcher_pass_seconds": board.last_pass_seconds,
            }
        )
    return {
        "version": __version__,
        "pid": os.getpid(),
        "projects": projects,
        "dropped": list(boards.dropped),
    }


def open_browser(url: str) -> None:
    """Open ``url`` in the person's browser, unless this machine has no screen to open it on.

    ``DESKC_NO_OPEN=1`` turns it off. Without a display (SSH, a server) it does nothing, so it
    never starts a text browser in the hub's terminal.
    """
    if os.environ.get("DESKC_NO_OPEN"):
        return
    headless_linux = (
        sys.platform.startswith("linux")
        and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    ) or os.environ.get("SSH_CONNECTION")
    if headless_linux:
        return
    webbrowser.open(url)


def _terminate(signum: int, frame: FrameType | None) -> None:
    """Turn SIGTERM into a normal exit, so the state file is removed."""
    del signum, frame
    sys.exit(0)


class HubServer(ThreadingHTTPServer):
    """The HTTP server of the hub. It holds the boards."""

    daemon_threads = True
    # Connections that wait to be accepted. The default of 5 overflows when many open pages load
    # at once, as after a restart, and the system then drops the rest.
    request_queue_size = 128

    def __init__(
        self, port: int, boards: Boards, opener: Callable[[str], None] = open_browser
    ) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.boards = boards
        self.opener = opener
        self.notifier = Notifier()
        self.sittings = Sittings(self._labeling_event)

    def _labeling_event(self, name: str, slug: str, block: str, words: str) -> None:
        """Tell the agent that a labeling sitting ended: one event, kind ``labeling``."""
        board = self.boards.get(name)
        if board is None:
            return
        try:
            note = board.project.add_note(f"doc/{slug}", "person", "labeling", words)
        except ValueError:  # the document has gone
            return
        LOG.info("[%s] labeling of %s in %s ended: %s", name, block, slug, words)
        self.notifier.send(board.project, note)

    def open_for(self, board: ProjectBoard, target: str | None) -> bool:
        """Open the board in the person's browser if none of its pages is open. Returns whether.

        It opens a project's board at most once every ``OPEN_COOLDOWN_SECONDS``, so a person who
        closed the page is not pulled back by each new proposal.
        """
        now = time.monotonic()
        if board.feed.count() > 0:
            return False
        if board.opened_at is not None and now - board.opened_at < OPEN_COOLDOWN_SECONDS:
            return False
        board.opened_at = now
        url = f"http://{board.project.name}.localhost:{self.server_address[1]}/"
        if target:
            url += (
                f"#{quote(target, safe='/')}"  # the page the agent is working on opens to be read
            )
        LOG.info("[%s] opening the board for the person: %s", board.project.name, url)
        threading.Thread(target=self.opener, args=(url,), daemon=True).start()
        return True


class Handler(BaseHTTPRequestHandler):
    server: HubServer  # pyright: ignore[reportIncompatibleVariableOverride]

    def handle_one_request(self) -> None:
        """Time the request and warn when it takes more than 500 ms."""
        start = time.monotonic()
        super().handle_one_request()
        elapsed = time.monotonic() - start
        if elapsed > SLOW_REQUEST_SECONDS:
            LOG.warning("slow request %s %.3fs", self.requestline, elapsed)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Log only the requests that failed."""
        del format
        if len(args) > 1 and str(args[1]) >= "400":
            LOG.warning("request failed: %s", " ".join(str(a) for a in args))

    def send_body(
        self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            if status != HTTPStatus.NOT_MODIFIED:
                self.send_header("Content-Length", str(len(body)))
            sent = {"Cache-Control": "no-store", **(headers or {})}
            if self.path.split("?")[0].startswith("/api/"):
                # A browser must not read data as a page, and another site must not embed it.
                sent.setdefault("X-Content-Type-Options", "nosniff")
                sent.setdefault("Cross-Origin-Resource-Policy", "same-origin")
            if content_type.startswith("text/html") and "Content-Security-Policy" not in sent:
                sent["Content-Security-Policy"] = (
                    "frame-ancestors 'none'"  # no site frames a hub page
                )
            for name, value in sent.items():
                self.send_header(name, value)
            self.end_headers()
            if body:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # The browser left before the page was sent (a tab closed, a frame replaced).
            self.close_connection = True
            LOG.debug("the browser closed the connection before %s was sent", self.path)

    def _json(self, status: int, payload: object) -> None:
        self.send_body(status, json.dumps(payload).encode(), "application/json")

    def _not_found(self) -> None:
        self.send_body(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

    def _port(self) -> int:
        return int(self.server.server_address[1])

    def _route(self) -> tuple[str | None, ProjectBoard | None] | None:
        """Check the ``Host``. Returns ``(name, board)``, or None after answering an error."""
        allowed, name = parse_host(self.headers.get("Host"))
        if not allowed:
            self.send_body(HTTPStatus.MISDIRECTED_REQUEST, b"unknown host", "text/plain")
            return None
        if name is None:
            return None, None
        board = self.server.boards.get(name)
        if board is None:
            self.send_body(HTTPStatus.NOT_FOUND, f"no project called {name}".encode(), "text/plain")
            return None
        return name, board

    def do_GET(self) -> None:
        routed = self._route()
        if routed is None:
            return
        _, board = routed
        path = self.path.split("?")[0]
        if board is None:
            self._hub_get(path)
        else:
            self._board_get(board, path)

    def _hub_get(self, path: str) -> None:
        if path == "/":
            page = home_page(self.server.boards, self._port())
            self.send_body(200, page.encode(), "text/html; charset=utf-8")
        elif path == "/api/ping":
            self._json(200, {"hub": True, "version": __version__, "pid": os.getpid()})
        elif path == "/api/projects":
            self._json(
                200,
                [
                    {"name": b.project.name, "root": str(b.project.root)}
                    for b in self.server.boards.all()
                ],
            )
        elif path == "/api/status":
            self._json(200, hub_status(self.server.boards, self._port()))
        else:
            self._not_found()

    @staticmethod
    def _catalog_info(project: Project) -> dict[str, object]:
        """The catalog address the page points story frames at. ``url`` is None without one."""
        try:
            config = catalog.load_config(project.root)
        except ValueError as exc:
            return {"url": None, "error": str(exc)}
        return {"url": config.url if config else None}

    def _board_json(self, project: Project) -> bytes:
        """Everything the page draws its lists from."""
        designs, problems = project.read_designs()
        return json.dumps(
            {
                "designs": [asdict(d) for d in designs],
                "problems": [asdict(p) for p in problems],
                "docs": [asdict(d) for d in project.load_documents()],
                "spaces": project.spaces_info(),
                "notes": [asdict(n) for n in project.load_notes()],
                "shots": [asdict(s) for s in project.load_shots()],
                "catalog": self._catalog_info(project),
                "kinds": {kind: asdict(spec) for kind, spec in SPECS.items()},
            }
        ).encode()

    def _board_reply(self, board: ProjectBoard) -> None:
        """The board list, or a 304 with no body when the page already holds this one."""
        project = board.project
        body = board.listed.get(project.board_stamp, lambda: self._board_json(project))
        tag = '"' + hashlib.blake2b(body, digest_size=12).hexdigest() + '"'
        headers = {"ETag": tag, "Cache-Control": "no-cache"}
        if self.headers.get("If-None-Match") == tag:
            self.send_body(304, b"", "application/json", headers)
        else:
            self.send_body(200, body, "application/json", headers)

    def _board_get(self, board: ProjectBoard, path: str) -> None:  # noqa: C901 (one branch per route)
        project = board.project
        if path == "/api/board":
            self._board_reply(board)
            return
        api: dict[str, Callable[[], object]] = {
            "/api/ping": lambda: {
                "project": project.name,
                "root": str(project.root),
                "version": __version__,
            },
            "/api/designs": lambda: [asdict(d) for d in project.load_designs()],
            "/api/docs": lambda: [asdict(d) for d in project.load_documents()],
            "/api/spaces": project.spaces_info,
            "/api/notes": lambda: [asdict(n) for n in project.load_notes()],
            "/api/shots": lambda: [asdict(s) for s in project.load_shots()],
            "/api/catalog": lambda: self._catalog_info(project),
            "/api/notebook-looks": looks_for_board,
        }
        if path == "/":
            self.send_body(
                200,
                (STATIC / "index.html").read_bytes(),
                "text/html; charset=utf-8",
                {"Content-Security-Policy": BOARD_POLICY},
            )
        elif path in api:
            self._json(200, api[path]())
        elif path.startswith("/api/doc/") and path.removeprefix("/api/doc/") in (
            "versions",
            "compare",
            "version",
        ):
            self._history_get(project, path.removeprefix("/api/doc/"))
        elif path == "/api/logs":
            self._send_logs()
        elif path == "/events":
            self._events(board)
        elif path == "/api/search":
            wanted = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
            board.search.start(project)
            found = [asdict(h) for h in board.search.lookup(wanted)]
            self.send_body(
                200,
                json.dumps(found).encode(),
                "application/json",
                {"X-Deskc-Indexing": str(board.search.indexing), **_building(board.search)},
            )
        elif path == "/api/pdfs":
            board.search.start(project)
            self.send_body(
                200,
                json.dumps(board.search.states()).encode(),
                "application/json",
                _building(board.search),
            )
        elif path == "/api/report":
            wanted = parse_qs(urlsplit(self.path).query).get("target", [""])[0]
            report = board.reports.get(wanted)
            self._json(200, {"pages": board.feed.count(), "report": report and asdict(report)})
        elif path in VENDORED:
            # The name holds the version, so a browser can keep it.
            headers = {
                "Cache-Control": "max-age=31536000, immutable",
                "X-Content-Type-Options": "nosniff",
                # A page with no origin of its own reads the fonts, and fonts need this header.
                "Access-Control-Allow-Origin": "*",
            }
            kind = VENDORED_TYPES[VENDORED[path].suffix]
            self.send_body(200, VENDORED[path].read_bytes(), f"{kind}; charset=utf-8", headers)
        elif path.startswith("/shots/"):
            self._send_shot(project, path.removeprefix("/shots/"))
        else:
            query = parse_qs(urlsplit(self.path).query)
            style = query.get("style", [""])[0]
            self._board_page(
                project,
                path,
                printing=query.get("print") == ["1"],
                style=style if style in READER_STYLES else None,
                look=notebook_look_of(query.get("nb", [""])[0]),
                token=query.get("t", [""])[0],
                paper=(
                    query.get("paper", [""])[0]
                    if query.get("export") == ["1"] and self._granted(path)
                    else None
                ),
            )

    def _board_page(  # noqa: PLR0913 (the page and how it is shown)
        self,
        project: Project,
        path: str,
        *,
        printing: bool,
        style: str | None = None,
        look: dict[str, str] | None = None,
        token: str = "",
        paper: str | None = None,
    ) -> None:
        """An option or document as a page, a design's stylesheet, or a document's picture.

        ``paper`` is set when a browser makes the PDF file: the page prints at once, on that paper.
        """
        if self._wrap(path, printing=printing, exporting=paper is not None):
            return
        if path.startswith("/docs/assets/"):
            self._send_asset(project, path.removeprefix("/docs/assets/"))
        elif path.startswith("/files/"):
            target = (project.designs / path.removeprefix("/files/")).resolve()
            if project.designs.resolve() not in target.parents or not target.is_file():
                self._not_found()
            elif target.suffix == ".css":
                self.send_body(200, target.read_bytes(), "text/css; charset=utf-8")
            else:
                source = target.read_text()
                page = with_page_bridge(with_report(source, version_of(source)))
                self.send_body(
                    200,
                    page.encode(),
                    "text/html; charset=utf-8",
                    frame_headers(),
                )
        elif path.startswith("/docs/") and path.endswith(".html"):
            self._document_page(
                project, path, printing=printing, style=style, look=look, paper=paper
            )
        elif path.startswith("/docs/") and path.endswith(".pdf"):
            self._send_pdf(project, path.removeprefix("/docs/").removesuffix(".pdf"), token)
        else:
            self._not_found()

    def _granted(self, path: str) -> bool:
        """Whether the request holds the hub token of ``path``: only the export browser has it."""
        given = parse_qs(urlsplit(self.path).query).get(TOKEN, [""])[0]
        return hub_token_ok(path, given)

    def _wrap(self, path: str, *, printing: bool, exporting: bool) -> bool:
        """Serve the wrapper instead of a page of an agent, when the browser asks for the page."""
        is_page = path.endswith(".html") and path.startswith(("/docs/", "/files/"))
        if not is_page or exporting or self._granted(path):
            return False
        wrapped = wrapper_page(self.headers.get("Host"), self.path, printing=printing)
        if wrapped is None:
            self._not_found()
        else:
            self.send_body(200, wrapped[0].encode(), "text/html; charset=utf-8", wrapped[1])
        return True

    def _document_page(  # noqa: PLR0913 (the page and how it is shown)
        self,
        project: Project,
        path: str,
        *,
        printing: bool,
        style: str | None,
        look: dict[str, str] | None = None,
        paper: str | None = None,
    ) -> None:
        """A document as the page the board shows, or the page that prints."""
        try:
            slug = path.removeprefix("/docs/").removesuffix(".html")
            page = project.render_document(slug).replace(
                PDF_MARK, f'data-token="{pdf_token(slug)}"'
            )
            needs_data = (
                "<script" in page or has_react(page) or has_label(page)
            )  # before the board adds its own
            if style:  # before the first paint, so a reader's choice does not flash
                page += f"<script>document.documentElement.dataset.style = '{style}';</script>"
            if look and "nb-cell" in page:  # a notebook, in the look the reader chose
                page += f"<script>window.deskcNotebookLook = {json.dumps(look)};</script>"
            if printing:
                page = open_folds(page)
                # The browser prints the title where it would print the address.
                page = with_title(page, load_document(project.doc_path(slug)).title)
                if paper is None:
                    # Diagrams are drawn first.
                    page += (
                        "<script>addEventListener('load', async () => "
                        "{ await window.deskcReady; print(); });</script>"
                    )
                elif paper in PAPERS and SLIDE_PAGE not in page:  # a slide deck sets its own size
                    page += f"<style>@page{{size:{paper}}}</style>"
            else:
                names = names_script(page)
                page += changes_script(project, slug, page) + names
                page += "<script>window.deskcDocument = true;</script>" + HEADING_LINK_STYLE
                stamp = data_stamp(project.data_folder(slug))
                page = with_report(page, version_of(project.read_document(slug) + stamp))
            # After the old version is embedded, so the data is sent once.
            page = with_data(page, project.data_folder(slug), needed=needs_data)
            if not printing:
                page = with_answers(page, project.latest_answers(slug))
                page = with_state(page, project.label_state(slug))
        except (ValueError, OSError):
            self._not_found()
        else:
            # The print dialog is a modal, which the sandbox blocks unless allowed.
            bridged = with_page_bridge(page)
            is_pdf = kind_of(project.doc_path(slug)) is DocumentKind.PDF
            self.send_body(
                200,
                bridged.encode(),
                "text/html; charset=utf-8",
                frame_headers(pdf=is_pdf, printing=printing),
            )

    def _send_logs(self) -> None:
        """The end of the hub log, to the board page only. Paths in it are private."""
        if not board_page_asks(self.headers):
            self.send_body(HTTPStatus.FORBIDDEN, b"only the board page reads the log", "text/plain")
            return
        text = hub.read_log(LOG_LINES, LOG_BYTES)
        self._json(200, {"version": __version__, "path": str(hub.log_path()), "text": text})

    def _send_pdf(self, project: Project, slug: str, token: str) -> None:
        """The bytes of a PDF of the repository, to the page that holds the token of this run."""
        try:
            file = project.doc_path(slug)
        except ValueError:
            self._not_found()
            return
        if kind_of(file) is not DocumentKind.PDF:
            file = Path()
        if not file.is_file() or not token_ok(slug, token):
            self._not_found()
            return
        headers = {
            "Access-Control-Allow-Origin": "*",  # a page with no origin of its own reads it
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        }
        try:
            data = file.read_bytes()
        except OSError:  # gone since the check above
            self._not_found()
            return
        self.send_body(200, data, "application/pdf", headers)

    def _send_asset(self, project: Project, name: str) -> None:
        target = project.assets / name
        links = (project.docs, project.assets, target.parent, target)
        if not ASSET_FILE.match(name) or any(p.is_symlink() for p in links) or not target.is_file():
            self._not_found()
            return
        # No same-origin policy here: a document's page has an origin of its own and must load it.
        kind = IMAGE_TYPES[name.rsplit(".", 1)[1]]
        self.send_body(200, target.read_bytes(), kind, {"X-Content-Type-Options": "nosniff"})

    def _send_shot(self, project: Project, name: str) -> None:
        target = project.shots / name
        if not SHOT_FILE.match(name) or not target.is_file():
            self._not_found()
            return
        # Another site must not load a person's screenshot, nor a browser read it as a page.
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin",
        }
        self.send_body(200, target.read_bytes(), IMAGE_TYPES[name.rsplit(".", 1)[1]], headers)

    def _body_length(self, limit: int) -> int | None:
        """The size of the request body, or None after refusing one that is bad or too big."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if 0 <= length <= limit:
            return length
        self._json(413, {"error": f"the body must be at most {limit} bytes"})
        return None

    def _shot_post(self, board: ProjectBoard) -> None:
        """Take a pasted image: raw bytes in the body, its size in the query."""
        # Stricter than other posts: only a page of this board, so ``Origin`` must be there.
        if self.headers.get("Origin") is None:
            self.send_body(HTTPStatus.FORBIDDEN, b"no origin", "text/plain")
            return
        length = self._body_length(MAX_SHOT_BYTES)
        if length is None:
            return
        query = parse_qs(urlsplit(self.path).query)
        data = self.rfile.read(length)
        try:
            width, height = (int(query[k][0]) for k in ("w", "h"))
            x, y = (int(query.get(k, ["0"])[0]) for k in ("x", "y"))
            shot, note = board.project.add_shot(data, width, height, x, y)
        except (KeyError, ValueError) as exc:
            self._json(400, {"error": str(exc)})
            return
        LOG.info("[%s] person added screenshot %s", board.project.name, shot.id)
        self.server.notifier.send(board.project, note)
        self._json(200, {"ok": True, "id": shot.id})

    def _json_body(self) -> dict[str, Any] | None:
        """The JSON object in the request, or None after refusing the request."""
        length = self._body_length(MAX_POST_BYTES)
        if length is None:
            return None
        try:
            body: Any = json.loads(self.rfile.read(length))
        except ValueError:
            self._json(400, {"error": "body must be JSON"})
            return None
        if not isinstance(body, dict):
            self._json(400, {"error": "body must be a JSON object"})
            return None
        return cast("dict[str, Any]", body)

    def _move(self, project: Project, body: dict[str, Any]) -> None:
        """Save ``x`` and ``y`` of an option or screenshot. The page no longer sends it (DK-31)."""
        x, y = round(body["x"]), round(body["y"])
        if body.get("kind") == "doc":
            raise ValueError("documents have no place to save")
        if body.get("kind") == "shot":
            project.move_shot(str(body["id"]), x, y)
        else:
            project.move_option(body["design"], body["option"], x, y)
            LOG.info(
                "[%s] person moved option %s of design %s",
                project.name,
                body["option"],
                body["design"],
            )

    def _card_post(self, project: Project, body: dict[str, Any]) -> None:
        """The person read a document, or removed a document or a screenshot."""
        if self.path == "/api/doc/read":
            project.mark_read(str(body["slug"]))
        elif self.path == "/api/doc/delete":
            kept = project.remove_document(str(body["slug"]))
            LOG.info(
                "[%s] person removed document %s, kept at %s", project.name, body["slug"], kept
            )
        else:
            project.remove_shot(str(body["id"]))
            LOG.info("[%s] person removed screenshot %s", project.name, body["id"])

    # HEAD piggybacks on GET: the page script can use HEAD to check whether a space doc is
    # ready without fetching the full HTML.  BaseHTTPRequestHandler returns 501 by default
    # for any method that has no do_<METHOD> handler; map it to do_GET so that callers get a
    # real status code instead.
    do_HEAD = do_GET  # noqa: N815

    def do_POST(self) -> None:  # noqa: PLR0911 (one return for each refusal)
        routed = self._route()
        if routed is None:
            return
        if not origin_ok(self.headers.get("Origin"), self.headers.get("Host")):
            self.send_body(HTTPStatus.FORBIDDEN, b"foreign origin", "text/plain")
            return
        _, board = routed
        if board is not None and urlsplit(self.path).path == "/api/shot":
            self._shot_post(board)
            return
        if board is not None and urlsplit(self.path).path == "/api/export":
            self._export_post(board)
            return
        data = self._json_body()
        if data is None:
            return
        try:
            result = self._hub_post(data) if board is None else self._board_post(board, data)
        except NeedsConfirmError as exc:
            self._json(409, {"confirm": True, "error": str(exc)})
            return
        except CodeLabelsError as exc:
            LOG.warning("refused %s: %s", self.path, exc)
            self._json(403, {"error": str(exc)})
            return
        except (KeyError, ValueError, FileNotFoundError, TypeError) as exc:
            LOG.warning("refused %s: unknown or invalid name", self.path)
            # A refused folder says why. Other errors keep their one answer.
            self._json(
                400,
                {"error": str(exc) if isinstance(exc, ConfigError) else "unknown or invalid name"},
            )
            return
        if result is None:
            self._not_found()
        else:
            self._json(200, result)

    def _export_post(self, board: ProjectBoard) -> None:
        """Answer with the PDF file of a document. Only a page of this board may ask."""
        body = self._json_body()
        if body is None:
            return
        project = board.project
        slug, style, paper = body.get("slug"), body.get("style"), body.get("paper", "a4")
        file = None
        if isinstance(slug, str):
            with contextlib.suppress(ValueError):
                file = project.doc_path(slug)
        problem = None
        if self.headers.get("Origin") is None:
            problem = "not an export from this board"
        elif not isinstance(slug, str) or file is None or not file.is_file():
            problem = "unknown document"
        elif paper not in PAPERS:
            problem = f"paper must be one of {', '.join(PAPERS)}"
        elif not SPECS[kind_of(file)].can_save_pdf:
            problem = "this document is a PDF file already"
        if problem or not isinstance(slug, str) or not isinstance(paper, str):
            self._json(400, {"error": problem})
            return
        base = f"http://{self.headers.get('Host')}"
        reader = style if isinstance(style, str) and style in READER_STYLES else None
        try:
            look = notebook_look_of(json.dumps(body.get("nb")))
            data = to_pdf(page_url(base, slug, paper=paper, style=reader, look=look))
        except ExportError as exc:
            LOG.warning("[%s] export of %s failed: %s", project.name, slug, exc)
            self._json(503, {"error": str(exc)})
            return
        LOG.info("[%s] saved %s as a PDF (%d KB)", project.name, slug, len(data) // 1024)
        disposition = f'attachment; filename="{slug}.pdf"'
        self.send_body(200, data, "application/pdf", {"Content-Disposition": disposition})

    def _hub_post(self, body: dict[str, Any]) -> dict[str, Any] | None:
        boards = self.server.boards
        if self.path == "/api/projects":
            root = Path(str(body["root"]))
            if not root.is_absolute() or not root.is_dir():
                msg = "root must be an existing absolute folder"
                raise ValueError(msg)
            name = boards.add(root).project.name
            return {"name": name, "url": f"http://{name}.localhost:{self._port()}/"}
        if self.path == "/api/forget":
            return {"ok": boards.forget(str(body["name"]))}
        return None

    def _from_board(self) -> bool:
        """Whether a post is from the board page: its header, same-origin, and an ``Origin``."""
        return self.headers.get("Origin") is not None and board_page_asks(self.headers)

    def _answer_post(self, board: ProjectBoard, body: dict[str, Any]) -> dict[str, Any]:
        """Record a person's answer to a question of a document. Only this board's page sends one."""
        project = board.project
        target, choices = body["target"], body["choices"]
        if not self._from_board() or not isinstance(target, str):
            raise ValueError("not an answer from this board")
        if not target.startswith("doc/") or not isinstance(choices, list):
            raise ValueError("an answer is to a document")
        if project.has_own_code(target.removeprefix("doc/")) and body.get("confirmed") is not True:
            raise NeedsConfirmError("the code of the document wants to record this answer")
        if not all(isinstance(c, str) for c in cast("list[object]", choices)):
            raise ValueError("choices are text")
        slide = None if body.get("slide") is None else int(body["slide"])
        note = project.answer(
            target.removeprefix("doc/"), str(body["ask"]), cast("list[str]", choices), slide
        )
        LOG.info("[%s] person answered %s in %s", project.name, note.ask_id, note.target)
        self.server.notifier.send(project, note)
        return {"ok": True, "id": note.id}

    def _label_post(self, board: ProjectBoard, body: dict[str, Any]) -> dict[str, Any]:
        """Write the person's answer to one item of a label block. Only this board's page sends one.

        The hub is the only writer of an answers file, and one lock covers every write.
        """
        project = board.project
        target = body["target"]
        if not self._from_board() or not isinstance(target, str):
            raise ValueError("not an answer from this board")
        if not target.startswith("doc/"):
            raise ValueError("a label is for a document")
        slug, block_id = target.removeprefix("doc/"), str(body["block"])
        if project.has_own_code(slug):
            raise CodeLabelsError(
                "labels are off in a document that runs its own code (HTML or a react block)"
            )
        answer, item = str(body["answer"]), str(body["item"])
        label = body.get("label")
        if label is not None and not isinstance(label, str):
            raise ValueError("label is text")
        block = project.find_label_block(slug, block_id)
        key = (project.name, slug, block_id)
        if answer == "pause":
            self.server.sittings.end(key, "paused", counts_of(block, project.data_folder(slug)))
            return {"ok": True}
        ms, query, rank, source = (
            body.get("ms"),
            body.get("query"),
            body.get("rank"),
            body.get("source"),
        )
        if query is not None and not isinstance(query, str):
            raise ValueError("query is text")
        if rank is not None and (not isinstance(rank, int) or isinstance(rank, bool)):
            raise ValueError("rank is a whole number")
        if source is not None and not isinstance(source, str):
            raise ValueError("source is text")
        state = project.label(
            slug, block_id, item, answer, label, ms if isinstance(ms, int) else 0,
            query=query, rank=rank, source=source,
        )  # fmt: skip
        counts = counts_of(block, project.data_folder(slug))
        self.server.sittings.touch(key, counts, -1 if answer == "undo" else 1)
        return {"ok": True, "state": state}

    def _report_post(self, board: ProjectBoard, body: dict[str, Any]) -> None:
        """Keep what an option's or document's page reported. Only this board's page sends one."""
        # A board page opened before 0.1.37 sends a document's slug instead of the target.
        target = str(body["target"]) if "target" in body else f"doc/{body['slug']}"
        if self.headers.get("Origin") is None or not board.project.target_exists(target):
            raise ValueError("not a report of this board")
        board.reports[target] = parse_report(body)

    def _history_get(self, project: Project, what: str) -> None:
        """The versions of a document, or the lines that differ between two of them (DK-20)."""
        query = parse_qs(urlsplit(self.path).query)
        slug = query.get("slug", [""])[0]
        try:
            if what == "versions":
                listed = project.list_versions(slug) if project.has_history(slug) else []
                self._json(200, {"versions": [asdict(v) for v in listed]})
                return
            if what == "version":
                self._json(200, {"text": project.read_version(slug, int(query["number"][0]))})
                return
            older = int(query.get("older", [""])[0])
            newer = query.get("newer", [""])[0]
            lines = project.compare_versions(slug, older, int(newer) if newer else None)
            self._json(200, {"lines": [asdict(line) for line in lines]})
        except (KeyError, ValueError):
            self._json(404, {"error": "no such document or version"})

    def _history_post(self, project: Project, body: dict[str, Any]) -> None:
        """The person named a version, or restored one."""
        slug, number = str(body["slug"]), int(body["version"])
        if self.path == "/api/doc/name":
            project.name_version(slug, number, str(body.get("name", "")))
            LOG.info("[%s] person named version %d of %s", project.name, number, slug)
        else:
            made = project.restore_version(slug, number, "person")
            LOG.info(
                "[%s] person restored %s to version %d (now %d)",
                project.name,
                slug,
                number,
                made.number,
            )

    def _board_post(  # noqa: C901, PLR0912 (one branch per route)
        self, board: ProjectBoard, body: dict[str, Any]
    ) -> dict[str, Any] | None:
        project = board.project
        if self.path == "/api/choose":
            self.server.notifier.send(project, project.choose(body["design"], body["option"]))
            LOG.info(
                "[%s] person chose %s in design %s", project.name, body["option"], body["design"]
            )
        elif self.path == "/api/move":
            self._move(project, body)
        elif self.path in ("/api/doc/read", "/api/doc/delete", "/api/shot/delete"):
            self._card_post(project, body)
        elif self.path in ("/api/doc/name", "/api/doc/restore"):
            self._history_post(project, body)
        elif self.path == "/api/note":
            kind = str(body.get("kind", "note"))
            if kind not in ("note", "changes"):
                raise ValueError("kind must be note or changes")
            raw_pin = body.get("pin")
            note = project.add_note(
                str(body["target"]),
                "person",
                kind,
                str(body["text"]),
                pin=None if raw_pin is None else parse_pin(raw_pin),
                slide=None if body.get("slide") is None else int(body["slide"]),
            )
            LOG.info("[%s] person left a %s on %s", project.name, note.kind, note.target)
            self.server.notifier.send(project, note)
            return {"ok": True, "id": note.id}
        elif self.path == "/api/answer":
            return self._answer_post(board, body)
        elif self.path == "/api/label":
            return self._label_post(board, body)
        elif self.path == "/api/report":
            self._report_post(board, body)
        elif self.path == "/api/agent":
            board.feed.set_agent(agent_message(body))
            if body.get("attention") is True:
                target = body.get("target")
                self.server.open_for(board, target if isinstance(target, str) else None)
        elif self.path == "/api/presence":
            board.feed.publish(presence_message(body))
        elif self.path.startswith("/api/spaces/"):
            return self._spaces_post(project, body)
        else:
            return None
        return {"ok": True}

    def _spaces_post(self, project: Project, body: dict[str, Any]) -> dict[str, Any] | None:
        """``add`` appends a ``[[space]]`` to ``deskc.toml``. ``rescan`` looks for folders now.

        A refused folder raises ``ConfigError``, which answers 400 with its reason.
        """
        if self.path == "/api/spaces/rescan":
            discover.forget(project.root)
            return {"ok": True}
        if self.path != "/api/spaces/add":
            return None
        raw = body.get("include")
        space = add_space(
            project.root,
            str(body["path"]),
            name=str(body["name"]) if body.get("name") else None,
            include=[str(i) for i in cast("list[Any]", raw)] if isinstance(raw, list) else None,
        )
        LOG.info(
            "[%s] person added the folder %s as space %s", project.name, space.path, space.name
        )
        return {"ok": True, "name": space.name, "path": space.path}

    def _events(self, board: ProjectBoard) -> None:
        feed = board.feed
        q, revision = feed.subscribe_with_hello()
        q.put({"type": "hello", "boot_id": feed.boot_id, "revision": revision})
        for known in feed.agents_now():
            q.put(known)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        who = self.client_address[0] + ":" + str(self.client_address[1])
        LOG.info("[%s] page connected from %s (%d open)", board.project.name, who, feed.count())
        try:
            while True:
                try:
                    line = f"data: {json.dumps(q.get(timeout=KEEPALIVE_SECONDS))}\n\n"
                except queue.Empty:
                    line = ": keepalive\n\n"
                self.wfile.write(line.encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return
        finally:
            feed.unsubscribe(q)
            LOG.info("[%s] page left %s (%d open)", board.project.name, who, feed.count())


def make_server(
    port: int, boards: Boards, opener: Callable[[str], None] = open_browser
) -> HubServer | None:
    """Bind the hub to ``127.0.0.1:port``. Returns None when the port is taken."""
    try:
        return HubServer(port, boards, opener)
    except OSError:
        return None


def notebook_look_of(raw: str) -> dict[str, str] | None:
    """The valid notebook look in ``raw`` (JSON text from an address), or None if it has none."""
    try:
        return clean_look(json.loads(raw)) or None
    except ValueError:
        return None


READER_STYLES = ("sans", "serif", "editorial")  # the Style row of the Aa button

UPGRADE_SECONDS = 20.0  # how often a hub looks for a newer deskc on disk


def watch_upgrade(server: HubServer, upgraded: threading.Event, every: float) -> None:
    """Stop ``server`` when a newer deskc is installed, and say so in ``upgraded``."""
    while not upgraded.wait(every):
        found = hub.installed_version()
        if hub.is_upgraded(found):
            LOG.info("deskc %s is installed and this hub is %s: restarting", found, __version__)
            upgraded.set()
            server.shutdown()


def serve(port: int, state: Path | None = None) -> None:
    """Run the hub in this process until it is stopped.

    It does nothing when a hub already answers on ``port``. It exits with a message when another
    program holds the port.
    """
    running = hub.read()
    if running is not None and hub.answers(running):
        sys.stdout.write(f"{hub.home_url(running.port)}\n")
        return
    boards = Boards(Registry((state or hub.state_dir()) / "projects.json"))
    server = make_server(port, boards)
    if server is None:
        sys.exit(f"deskc: port {port} is used by another program. Set DESKC_PORT to another port.")
    me = hub.Hub(os.getpid(), port, __version__)
    hub.write(me)
    LOG.info("hub %s on %s", __version__, hub.home_url(port))
    dropped = boards.registry.prune()
    boards.dropped = tuple(dropped)
    if dropped:
        LOG.info("dropped projects with no designs or documents: %s", ", ".join(dropped))
    LOG.info("projects: %s", ", ".join(b.project.name for b in boards.all()) or "none yet")
    signal.signal(signal.SIGTERM, _terminate)
    shorten_switch_interval()
    for board in boards.all():
        board.search.start(board.project)  # the first call after a restart finds it ready
    threading.Thread(target=watch_files, args=(boards,), daemon=True).start()
    upgraded = threading.Event()
    if os.environ.get(hub.DETACHED):  # a hub in a terminal is the person's to stop
        threading.Thread(
            target=watch_upgrade, args=(server, upgraded, UPGRADE_SECONDS), daemon=True
        ).start()
    sys.stdout.write(f"{hub.home_url(port)}\n")
    sys.stdout.flush()
    LOG.info("press Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        hub.remove(me.pid)
        server.server_close()
        LOG.info("stopped")
    if upgraded.is_set():
        hub.spawn(port)  # after the socket is closed, so the new hub can take the port
