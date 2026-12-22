"""How markdown becomes HTML, and how mermaid diagrams are drawn.

Markdown is CommonMark with the GitHub additions (tables, task lists, strikethrough, bare links,
footnotes, alerts). HTML written in markdown is escaped. A ``mermaid`` code block, or an element
with ``class="mermaid"`` in an HTML page, is drawn by the mermaid copy that ships with deskc, so
no diagram needs the network.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from pathlib import Path

from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.amsmath import amsmath_plugin
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.gfm import gfm_plugin

MERMAID_VERSION = "12.4.1"
MERMAID_FILE = Path(__file__).parent / "static" / "vendor" / f"mermaid-{MERMAID_VERSION}.min.js"
MERMAID_URL = f"/vendor/{MERMAID_FILE.name}"

MERMAID_CLASS = re.compile(r"""class=(["'])(?:[^"']*\s)?mermaid(?:\s[^"']*)?\1""")

# Added after the page bridge, so that what is new in a document is marked on the diagram's source
# first. One diagram at a time: ``render`` also works on a slide that is not shown, and a bad
# diagram keeps its source and does not stop the others.
# Eight colours that stay apart for colour-blind readers, in a fixed order.
CHART_COLOURS = (
    "#257de0",
    "#f47230",
    "#00b894",
    "#f2a600",
    "#ee7fac",
    "#008a17",
    "#6a4ce2",
    "#ec4647",
)
MERMAID_RUNNER = f"""<script src="{MERMAID_URL}"></script>
<style>
pre.mermaid{{background:none;padding:0;text-align:center;overflow:auto}}
.mermaid svg{{max-width:100%;height:auto}}
section .mermaid svg{{max-height:540px}}
pre.mermaid[data-deskc-broken],[data-deskc-broken]{{text-align:left;background:#fdf1f0;padding:10px}}
[data-deskc-broken]::before{{content:"Diagram error: " attr(data-deskc-broken);display:block;color:#b3261e;
  font:13px/1.4 system-ui;white-space:pre-wrap}}
</style>
<script>
window.deskcReady = (async () => {{
  if (!window.mermaid) return;
  // Chart colours: mermaid's own bars and slices are very pale on a white page.
  const colours = "{",".join(CHART_COLOURS)}";
  // A sans-serif font (the <pre> around a diagram is monospace) and a quiet grey outline, so a diagram reads as part of the page.
  const themeVariables = {{ xyChart: {{ plotColorPalette: colours }}, pieOpacity: "1",
    pieStrokeColor: "#fff", pieOuterStrokeColor: "#fff", fontFamily: "system-ui, 'Segoe UI', Arial, sans-serif", fontSize: "15px",
    primaryColor: "#f3f5f9", primaryBorderColor: "#9aa3b5", primaryTextColor: "#1d2433",
    lineColor: "#6b7385", secondaryColor: "#eaf1fb", tertiaryColor: "#fff" }};
  colours.split(",").forEach((colour, i) => {{ themeVariables[`pie${{i + 1}}`] = colour; }});
  mermaid.initialize({{ startOnLoad: false, securityLevel: "strict", suppressErrorRendering: true,
    theme: "base", flowchart: {{ wrappingWidth: 280, padding: 14, nodeSpacing: 40, rankSpacing: 44 }},
    themeVariables,  // a halo keeps a slice's number readable on a dark colour
    themeCSS: "text.slice{{paint-order:stroke;stroke:#fff;stroke-width:4px}}" }});
  let n = 0;
  for (const el of document.querySelectorAll(".mermaid")) {{
    if (el.querySelector("svg")) continue;
    try {{
      const {{ svg }} = await mermaid.render(`deskc-mermaid-${{++n}}`, el.textContent);
      el.innerHTML = svg;
    }} catch (error) {{
      el.setAttribute("data-deskc-broken", String(error.message || error).slice(0, 300));
    }}
  }}
  dispatchEvent(new Event("deskc-drawn"));  // pins and quotes are placed again
}})();
</script>"""

# A large diagram is unreadable at the width of a page. "Zoom" shows it over the whole page: the
# same drawing, moved and scaled, so pins on it stay where they are. The buttons are outside
# <body>, so quoted words and pins do not see them. Slides have no buttons.
MERMAID_ZOOM = """<style>
[data-deskc-grow]{display:none;position:absolute;z-index:5;font:12px system-ui;padding:3px 9px;border:1px solid #c9ced9;
  border-radius:6px;background:#fff;color:#5b6477;cursor:pointer}
[data-deskc-grow]:hover{color:#1d2433;border-color:#8c2f1b}
[data-deskc-grow=close]{position:fixed;top:12px;right:12px;z-index:2147483001}
/* Only in the full-size view, not in a page that is drawn to be checked or printed. */
html[data-deskc-full] [data-deskc-grow]{display:block}
/* Room above a diagram for its button, so the button covers no box. */
@media screen{html[data-deskc-full] .mermaid[data-deskc-room]{padding-top:28px!important}}
@media print{html[data-deskc-full] [data-deskc-grow]{display:none}}
@media screen{
.mermaid[data-deskc-zoom]{position:fixed!important;inset:0;margin:0!important;padding:0!important;
  z-index:2147483000;background:#fff;overflow:hidden;cursor:grab;touch-action:none}
.mermaid[data-deskc-zoom] svg{width:100%!important;height:100%!important;max-width:none!important;
  max-height:none!important;transform-origin:0 0}
}
</style>
<script>
(() => {
// The board sends pins only to the full-size view. A page opened on its own is full size too.
const full = () => document.documentElement.setAttribute("data-deskc-full", "");
if (parent === window) full();
addEventListener("message", (e) => { if (e.source === parent && e.data?.deskc === "pins") full(); });
})();
window.deskcReady.then(() => {
  if (window.deskcSlides) return;
  const redraw = () => dispatchEvent(new Event("deskc-moved"));  // pin markers follow
  const button = (label, kind) => {
    const b = document.createElement("button");
    b.textContent = label;
    b.setAttribute("data-deskc-grow", kind);
    document.documentElement.append(b);
    return b;
  };
  const shown = [];
  let open = null;
  const place = () => {
    for (const [el, b] of shown) {
      if (open?.el === el) continue;
      const r = el.getBoundingClientRect();
      b.style.top = `${r.top + scrollY}px`;
      b.style.left = `${r.right + scrollX - b.offsetWidth}px`;
    }
  };
  const paint = () => {
    open.el.querySelector("svg").style.transform = `translate(${open.x}px, ${open.y}px) scale(${open.k})`;
    redraw();
  };
  const close = () => {
    if (!open) return;
    open.el.querySelector("svg").style.transform = "";
    open.el.removeAttribute("data-deskc-zoom");
    open.shut.remove();
    scrollTo(scrollX, open.was);  // the page was shorter while the diagram was out of it
    open = null;
    place();
    redraw();
  };
  const grow = (el) => {
    close();
    const was = scrollY;
    el.setAttribute("data-deskc-zoom", "");
    open = { el, was, x: 0, y: 0, k: 1, drag: null, shut: button("Close zoom (Esc)", "close") };
    open.shut.onclick = close;
    redraw();
  };
  for (const el of document.querySelectorAll(".mermaid")) {
    if (!el.querySelector("svg")) continue;
    const b = button("Zoom", "open");
    b.onclick = () => grow(el);
    shown.push([el, b]);
    el.setAttribute("data-deskc-room", "");
    // The wheel zooms at the pointer, a drag moves.
    el.addEventListener("wheel", (e) => {
      if (open?.el !== el) return;
      e.preventDefault();
      const k = Math.min(20, Math.max(0.5, open.k * Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.03 : 0.002))));
      open.x = e.clientX - (e.clientX - open.x) * (k / open.k);
      open.y = e.clientY - (e.clientY - open.y) * (k / open.k);
      open.k = k;
      paint();
    }, { passive: false });
    el.addEventListener("pointerdown", (e) => {
      if (open?.el !== el || e.button !== 0) return;
      e.preventDefault();
      open.drag = { x: e.clientX - open.x, y: e.clientY - open.y };
      el.setPointerCapture(e.pointerId);
    });
    el.addEventListener("pointermove", (e) => {
      if (open?.el !== el || !open.drag) return;
      open.x = e.clientX - open.drag.x;
      open.y = e.clientY - open.drag.y;
      paint();
    });
    el.addEventListener("pointerup", () => { if (open) open.drag = null; });
  }
  // Escape closes the zoom before the board hears of it.
  addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !open) return;
    e.stopImmediatePropagation();
    close();
  }, true);
  // The room made for the buttons moves the text down, so the pin markers are drawn again too.
  new ResizeObserver(() => { place(); redraw(); }).observe(document.body);
});
</script>"""

# A picture in a document is often too small to read. A click shows it over the whole page: the
# wheel zooms at the pointer, a drag moves, a double click switches between fit and full size, Esc
# or a click on the background closes. Only in documents (not options, not slides), and only in
# the full-size view. The view is outside <body>, so quoted words do not see it.
IMAGE_ZOOM = """<style>
@media screen{
html[data-deskc-full] img[data-deskc-big]{cursor:zoom-in}
[data-deskc-view]{position:fixed;inset:0;z-index:2147483000;background:#141821ee;overflow:hidden;
  cursor:grab;touch-action:none}
[data-deskc-view] img{position:absolute;left:0;top:0;transform-origin:0 0;max-width:none;
  user-select:none;-webkit-user-drag:none}
[data-deskc-view] p{position:fixed;left:0;right:0;bottom:0;margin:0;padding:8px 16px;text-align:center;
  font:13px system-ui;color:#e6e9f2;background:#141821cc;pointer-events:none}
[data-deskc-view] button{position:fixed;top:12px;right:12px;font:12px system-ui;padding:3px 9px;
  border:1px solid #c9ced9;border-radius:6px;background:#fff;color:#5b6477;cursor:pointer}
}
@media print{[data-deskc-view]{display:none}}
</style>
<script>
(() => {
const root = document.documentElement;
if (parent === window) root.setAttribute("data-deskc-full", "");
addEventListener("message", (e) => {
  if (e.source === parent && e.data?.deskc === "pins") root.setAttribute("data-deskc-full", "");
});
const marks = () => {
  for (const img of document.images) {
    if (!img.closest("a, .mermaid") && img.naturalWidth >= 48) img.setAttribute("data-deskc-big", "");
  }
};
addEventListener("load", marks);
document.addEventListener("load", marks, true);
let open = null;
const redraw = () => dispatchEvent(new Event("deskc-moved"));  // pin markers hide and return
const paint = () => {
  open.img.style.transform = `translate(${open.x}px, ${open.y}px) scale(${open.k})`;
};
const fit = () => {
  const { img } = open;
  open.k = Math.min(4, (innerWidth * 0.96) / img.naturalWidth, (innerHeight * 0.92) / img.naturalHeight);
  open.x = (innerWidth - img.naturalWidth * open.k) / 2;
  open.y = (innerHeight - img.naturalHeight * open.k) / 2;
  open.fitted = true;
  paint();
};
const close = () => {
  if (!open) return;
  open.view.remove();
  open = null;
  redraw();
};
const show = (source) => {
  close();
  const view = document.createElement("div");
  view.setAttribute("data-deskc-view", "");
  view.setAttribute("data-deskc-zoom", "");
  const img = new Image();
  img.src = source.currentSrc || source.src;
  img.alt = source.alt;
  const shut = document.createElement("button");
  shut.textContent = "Close (Esc)";
  view.append(img, shut);
  if (source.alt) {
    const caption = document.createElement("p");
    caption.textContent = source.alt;
    view.append(caption);
  }
  root.append(view);
  open = { view, img, x: 0, y: 0, k: 1, drag: null, fitted: true };
  fit();
  redraw();
  shut.onclick = close;
  view.addEventListener("wheel", (e) => {
    e.preventDefault();
    const k = Math.min(40, Math.max(0.05, open.k * Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.03 : 0.002))));
    open.x = e.clientX - (e.clientX - open.x) * (k / open.k);
    open.y = e.clientY - (e.clientY - open.y) * (k / open.k);
    open.k = k;
    open.fitted = false;
    paint();
  }, { passive: false });
  view.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || e.target === shut) return;
    e.preventDefault();
    open.drag = { x: e.clientX - open.x, y: e.clientY - open.y, from: [e.clientX, e.clientY], moved: false };
    view.setPointerCapture(e.pointerId);
  });
  view.addEventListener("pointermove", (e) => {
    const d = open?.drag;
    if (!d) return;
    if (Math.hypot(e.clientX - d.from[0], e.clientY - d.from[1]) > 4) d.moved = true;
    open.x = e.clientX - d.x;
    open.y = e.clientY - d.y;
    open.fitted = false;
    paint();
  });
  view.addEventListener("pointerup", (e) => {
    const d = open?.drag;
    if (!d) return;
    open.drag = null;
    if (!d.moved && e.target === view) close();  // a click on the background
  });
  view.addEventListener("dblclick", (e) => {
    if (e.target !== open.img) return;
    if (open.fitted && open.k < 1) {  // full size, around the pointer
      open.x = e.clientX - (e.clientX - open.x) / open.k;
      open.y = e.clientY - (e.clientY - open.y) / open.k;
      open.k = 1;
      open.fitted = false;
      paint();
    } else {
      fit();
    }
  });
};
addEventListener("click", (e) => {
  const img = e.target;
  if (open || !(img instanceof HTMLImageElement) || !img.hasAttribute("data-deskc-big")) return;
  if (!window.deskcDocument || window.deskcSlides) return;
  if (!root.hasAttribute("data-deskc-full") || e.button !== 0) return;
  show(img);
});
// Escape closes the view before the board hears of it.
addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !open) return;
  e.stopImmediatePropagation();
  close();
}, true);
})();
</script>"""

# For the documents and slides deskc lays out itself.
MARKDOWN_CSS = """
.task-list-item{list-style:none} .task-list-item input{margin:0 .5em 0 -1.4em}
.markdown-alert{border:0;border-top:1px solid var(--ink,#17191b);border-bottom:1px solid var(--line,#c8cbc4);
  background:none;padding:.7em 0;margin:1.6em 0;font-size:.92em}
.markdown-alert>:first-child{margin-top:0} .markdown-alert>:last-child{margin-bottom:0}
.markdown-alert-title{display:inline;font:600 .78em var(--sans,system-ui);letter-spacing:.08em;
  text-transform:uppercase;color:var(--ink,#17191b);margin-right:.6em}
.markdown-alert-caution .markdown-alert-title{color:#9b2c1f}
.footnotes{font-size:.85em;color:var(--mute,#575c5a)}
p.deskc-relation{font:.8em/1.6 var(--sans,system-ui);color:var(--mute,#575c5a);margin:0 0 .4em}
p.deskc-relation a{color:inherit;text-decoration:none}
p.deskc-relation a:hover{color:var(--accent,#8c2f1b);text-decoration:underline}
p.deskc-relation.deskc-nothing{display:none}
"""


# The code blocks that deskc draws. Any other name is plain code. ``help("documents")`` lists them
# from here (DK-21).
BLOCK_NAMES = ("mermaid", "react", "table", "chart", "ask", "label")


def _highlight(code: str, language: str, attrs: str) -> str:
    """A block named in ``BLOCK_NAMES`` as the element a runner draws. "" leaves other code alone."""
    del attrs
    if language not in BLOCK_NAMES:
        return ""
    return f'<pre class="{language}">{html.escape(code)}</pre>'


# Money stays text: "$5 and $10" has a space after the first "$" that closes it, and a digit after
# the second. Write "\\$" for a "$" that is next to a formula.
_MARKDOWN = (
    MarkdownIt("commonmark", {"html": False, "highlight": _highlight})
    .use(gfm_plugin)
    .use(
        dollarmath_plugin,
        allow_space=False,
        allow_digits=False,
        allow_labels=False,
        allow_blank_lines=False,
        double_inline=True,  # "$$x$$" inside a line is a formula, not two dollar signs
    )
    .use(amsmath_plugin)
)


def markdown_tokens(text: str, env: dict[str, str] | None = None) -> list[Token]:
    """The tokens of a markdown text, as the board reads it. ``env`` is for ``tokens_html``."""
    return _MARKDOWN.parse(_latex_delimiters(text), {} if env is None else env)


def tokens_html(tokens: Sequence[Token], env: dict[str, str]) -> str:
    """Tokens of ``markdown_tokens``, or a part of them, as HTML."""
    return _MARKDOWN.renderer.render(tokens, _MARKDOWN.options, env)


def _double_inline(self: object, tokens: Sequence[Token], idx: int, *rest: object) -> str:
    """``$$x$$`` inside a line: a formula that stays in the line, drawn in its big form."""
    del self, rest
    return f'<span class="math inline display">{html.escape(tokens[idx].content.strip())}</span>'


_MARKDOWN.add_render_rule("math_inline_double", _double_inline)


# A paragraph "Table: words" right above a table is its caption. A paragraph "Figure: words"
# right below a picture or a diagram is its caption. The page numbers them.
_TABLE_CAPTION = re.compile(r"<p>Table: (?P<words>(?:(?!</p>).)+)</p>\s*<table>", re.DOTALL)
_FIGURE_CAPTION = re.compile(
    r'(?P<what><p><img [^>]*></p>|<pre class="mermaid">(?:(?!</pre>).)*</pre>)\s*<p>Figure: (?P<words>(?:(?!</p>).)+)</p>',
    re.DOTALL,
)


def captions(page: str) -> str:
    """Turn the ``Table:`` and ``Figure:`` paragraphs of a rendered page into captions."""
    page = _TABLE_CAPTION.sub(r'<table>\n<caption class="numbered">\g<words></caption>', page)

    def figure(found: re.Match[str]) -> str:
        what = found["what"].removeprefix("<p>").removesuffix("</p>")
        return f'<figure>{what}<figcaption class="numbered">{found["words"]}</figcaption></figure>'

    return _FIGURE_CAPTION.sub(figure, page)


_CODE = re.compile(
    r"(?ms)^ {0,3}(?P<fence>`{3,}|~{3,}).*?^ {0,3}(?P=fence)[ \t]*$|(?P<tick>`+)(?!`)[^\n]+?(?<!`)(?P=tick)(?!`)"
)
_BRACKET_BLOCK = re.compile(r"(?ms)^[ \t]*\\\[(?P<body>(?:(?!\n[ \t]*\n).)*?)\\\][ \t]*$")
_BRACKET_INLINE = re.compile(r"(?s)(?<!\\)\\\[(?P<body>(?:(?!\n[ \t]*\n).)+?)(?<!\\)\\\]")
_PAREN = re.compile(r"(?s)(?<!\\)\\\((?P<body>(?:(?!\n[ \t]*\n).)+?)(?<!\\)\\\)")


def _latex_delimiters(text: str) -> str:
    r"""``\(x\)`` and ``\[x\]`` as ``$x$`` and ``$$x$$``, outside code. No line is added or lost."""

    def convert(piece: str) -> str:
        piece = _BRACKET_BLOCK.sub(lambda m: f"$${m['body']}$$", piece)
        piece = _BRACKET_INLINE.sub(lambda m: f"$${m['body'].strip()}$$", piece)
        return _PAREN.sub(lambda m: m[0] if "$" in m["body"] else f"${m['body'].strip()}$", piece)

    out: list[str] = []
    last = 0
    for found in _CODE.finditer(text):
        out.append(convert(text[last : found.start()]))
        out.append(found.group())
        last = found.end()
    out.append(convert(text[last:]))
    return "".join(out)


_RELATION = re.compile(
    r"<p>(?P<label>Uses|Used by): "
    r"(?P<rest>(?:<a\b[^>]*>(?:(?!</a>).)*</a>(?:,?\s*))+|nothing in this project)</p>",
    re.DOTALL,
)


def relation_lines(page: str) -> str:
    """Mark a paragraph ``Uses: links`` or ``Used by: links`` so the page draws it small and grey.

    A paragraph whose rest is ``nothing in this project`` is hidden. A paragraph with other
    words after the label stays as it is.
    """

    def mark(found: re.Match[str]) -> str:
        nothing = " deskc-nothing" if found["rest"].startswith("nothing") else ""
        return f'<p class="deskc-relation{nothing}">{found["label"]}: {found["rest"]}</p>'

    return _RELATION.sub(mark, page)


def markdown_html(text: str, part: str = "") -> str:
    """Markdown as HTML. ``part`` keeps footnote ids apart when a page is rendered in pieces."""
    env: dict[str, str] = {"docId": part} if part else {}
    return relation_lines(captions(_MARKDOWN.render(_latex_delimiters(text), env)))


def markdown_headings(text: str) -> list[tuple[int, str, int]]:
    """Each heading of markdown, not in a quote or a list: its level, words and first line."""
    tokens = _MARKDOWN.parse(text, {})
    return [
        (
            int(token.tag[1]),
            "".join(c.content for c in tokens[i + 1].children or ()),
            token.map[0],
        )
        for i, token in enumerate(tokens)
        if token.type == "heading_open" and token.level == 0 and token.map
    ]


def markdown_slides(slides: Sequence[str]) -> str:
    """Each markdown text as one ``<section>``."""
    return "\n".join(
        f"<section>\n{markdown_html(text, f's{n}')}</section>" for n, text in enumerate(slides, 1)
    )


def has_mermaid(page: str) -> bool:
    """Whether a page has a diagram to draw."""
    return MERMAID_CLASS.search(page) is not None
