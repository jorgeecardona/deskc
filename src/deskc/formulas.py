"""Math in a page: ``$x^2$`` and ``$$...$$`` in markdown, or ``class="math"`` elements in HTML.

The page draws each formula with KaTeX, which ships with deskc. Nothing is fetched from outside.
A formula that does not parse keeps its source and is reported to the agent.
"""

from __future__ import annotations

import re
from pathlib import Path

KATEX_VERSION = "0.19.1"
KATEX_FOLDER = Path(__file__).parent / "static" / "vendor" / f"katex-{KATEX_VERSION}"
KATEX_URL = f"/vendor/{KATEX_FOLDER.name}"

MATH_CLASS = re.compile(r"""class=(["'])(?:[^"']*\s)?math(?:\s[^"']*)?\1""")

# Served by exact name. The fonts are read by a page with no origin of its own, so the server
# adds a header that lets it (see ``server.py``).
KATEX_FILES = {
    f"{KATEX_URL}/{path.relative_to(KATEX_FOLDER).as_posix()}": path
    for path in sorted(KATEX_FOLDER.rglob("*"))
    if path.suffix in (".js", ".css", ".woff2")
}

# After the diagrams, so that print, pins and the report wait for both. A block that is wider than
# the page scrolls on its own, and a formula never wraps. ``throwOnError`` sends the message of a
# bad formula to the report: ``trust`` stays off, so a formula cannot make a link or run a command.
MATH_RUNNER = f"""<link rel="stylesheet" href="{KATEX_URL}/katex.min.css">
<script src="{KATEX_URL}/katex.min.js"></script>
<style>
.math.block,.math.amsmath{{display:block;margin:1em 0;overflow-x:auto;overflow-y:hidden;max-width:100%}}
.math.block .katex-display,.math.amsmath .katex-display{{margin:0}}
.math[data-deskc-broken]{{font:13px/1.4 ui-monospace,monospace;color:#b3261e;background:#fdf1f0;
  white-space:pre-wrap;text-align:left}}
.math.block[data-deskc-broken]{{padding:10px}}
.math.block[data-deskc-broken]::before{{content:"Math error: " attr(data-deskc-broken);display:block;
  font:13px/1.4 system-ui;margin-bottom:6px}}
@media print{{.math.block,.math.amsmath{{overflow:visible}}}}
</style>
<script>
window.deskcReady = Promise.resolve(window.deskcReady).then(async () => {{
  if (!window.katex) return;
  for (const el of document.querySelectorAll(".math")) {{
    if (el.querySelector(".katex")) continue;
    const source = el.textContent.trim();
    // A block and an amsmath environment are on lines of their own. "$$x$$" inside a line stays in
    // the line, with the big forms of a block (sums with limits above and below).
    const display = el.classList.contains("block") || el.classList.contains("amsmath");
    try {{
      katex.render(el.classList.contains("display") ? "\\\\displaystyle " + source : source, el, {{ displayMode: display, throwOnError: true,
        trust: false, maxSize: 50, maxExpand: 1000, output: "htmlAndMathml" }});
    }} catch (error) {{
      el.textContent = source;
      el.setAttribute("data-deskc-broken", String(error.message || error).slice(0, 300));
    }}
  }}
  await document.fonts.ready;  // the page has its final size before pins and print look at it
  dispatchEvent(new Event("deskc-drawn"));
}});
</script>"""


def has_math(page: str) -> bool:
    """Whether a page has a formula to draw."""
    return MATH_CLASS.search(page) is not None
