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
from mdit_py_plugins.gfm import gfm_plugin

MERMAID_VERSION = "12.4.1"
MERMAID_FILE = Path(__file__).parent / "static" / "vendor" / f"mermaid-{MERMAID_VERSION}.min.js"
MERMAID_URL = f"/vendor/{MERMAID_FILE.name}"

MERMAID_CLASS = re.compile(r"""class=(["'])(?:[^"']*\s)?mermaid(?:\s[^"']*)?\1""")

# Added after the page bridge, so that what is new in a document is marked on the diagram's source
# first. One diagram at a time: ``render`` also works on a slide that is not shown, and a bad
# diagram keeps its source and does not stop the others.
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
  mermaid.initialize({{ startOnLoad: false, securityLevel: "strict", suppressErrorRendering: true }});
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

# For the documents and slides deskc lays out itself.
MARKDOWN_CSS = """
.task-list-item{list-style:none} .task-list-item input{margin:0 .5em 0 -1.4em}
.markdown-alert{border-left:4px solid #2f5bea;background:#f4f6fd;padding:2px 14px;margin:1em 0}
.markdown-alert-title{font-weight:600;font-family:system-ui;color:#2f5bea}
.markdown-alert-tip{border-color:#2e9e5b} .markdown-alert-tip .markdown-alert-title{color:#2e9e5b}
.markdown-alert-important{border-color:#8e4ec6} .markdown-alert-important .markdown-alert-title{color:#8e4ec6}
.markdown-alert-warning{border-color:#c47a00} .markdown-alert-warning .markdown-alert-title{color:#c47a00}
.markdown-alert-caution{border-color:#d64545} .markdown-alert-caution .markdown-alert-title{color:#d64545}
.footnotes{font-size:.85em;color:#5b6477}
"""


def _highlight(code: str, language: str, attrs: str) -> str:
    """A mermaid block as the element the runner draws. "" leaves other code to the default."""
    del attrs
    if language != "mermaid":
        return ""
    return f'<pre class="mermaid">{html.escape(code)}</pre>'


_MARKDOWN = MarkdownIt("commonmark", {"html": False, "highlight": _highlight}).use(gfm_plugin)


def markdown_html(text: str, part: str = "") -> str:
    """Markdown as HTML. ``part`` keeps footnote ids apart when a page is rendered in pieces."""
    env: dict[str, str] = {"docId": part} if part else {}
    return _MARKDOWN.render(text, env)


def markdown_slides(slides: Sequence[str]) -> str:
    """Each markdown text as one ``<section>``."""
    return "\n".join(
        f"<section>\n{markdown_html(text, f's{n}')}</section>" for n, text in enumerate(slides, 1)
    )


def has_mermaid(page: str) -> bool:
    """Whether a page has a diagram to draw."""
    return MERMAID_CLASS.search(page) is not None
