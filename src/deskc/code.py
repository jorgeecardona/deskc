"""Code in a page: colours by language, and a Copy button.

highlight.js ships with deskc, so it works offline. Only a block that names a language is
coloured (a ``python`` fence, or ``class="language-python"`` in HTML): no guessing. The colours are
set here, not by a highlight.js theme, so that each one reads well on the grey of a code block.
"""

from __future__ import annotations

import re
from pathlib import Path

HIGHLIGHT_VERSION = "11.12.0"
HIGHLIGHT_FILE = (
    Path(__file__).parent / "static" / "vendor" / f"highlight-{HIGHLIGHT_VERSION}.min.js"
)
HIGHLIGHT_URL = f"/vendor/{HIGHLIGHT_FILE.name}"

CODE_BLOCK = re.compile(r"<pre[^>]*>\s*<code\b", re.IGNORECASE)

# Each colour has a contrast of 4.5 or more on the grey of a code block (#f4f6fa on a page,
# #f0f2f6 on a slide). ``tests/test_code.py`` checks it.
CODE_COLOURS = {
    "comment": "#5b6477",
    "keyword": "#cf222e",
    "string": "#0a3069",
    "number": "#0550ae",
    "title": "#8250df",
    "builtin": "#953800",
    "addition": "#116329",
    "deletion": "#82071e",
}

# The buttons are outside <body>, like the diagram zoom, so quoted words and pins do not see them.
# They show only in the full-size view, and never on slides or in print.
CODE_RUNNER = f"""<script src="{HIGHLIGHT_URL}"></script>
<style>
.hljs-comment,.hljs-quote{{color:{CODE_COLOURS["comment"]};font-style:italic}}
.hljs-keyword,.hljs-selector-tag,.hljs-doctag{{color:{CODE_COLOURS["keyword"]}}}
.hljs-string,.hljs-regexp,.hljs-template-tag{{color:{CODE_COLOURS["string"]}}}
.hljs-number,.hljs-literal,.hljs-symbol,.hljs-bullet,.hljs-attr,.hljs-attribute,.hljs-property
  {{color:{CODE_COLOURS["number"]}}}
.hljs-title,.hljs-section,.hljs-selector-id,.hljs-selector-class{{color:{CODE_COLOURS["title"]}}}
.hljs-built_in,.hljs-type,.hljs-name,.hljs-meta,.hljs-variable,.hljs-template-variable
  {{color:{CODE_COLOURS["builtin"]}}}
.hljs-addition{{color:{CODE_COLOURS["addition"]}}}
.hljs-deletion{{color:{CODE_COLOURS["deletion"]}}}
.hljs-emphasis{{font-style:italic}} .hljs-strong{{font-weight:700}}
[data-deskc-copy]{{display:none;position:absolute;z-index:5;font:12px system-ui;padding:2px 8px;
  border:1px solid #c9ced9;border-radius:6px;background:#fff;color:#5b6477;cursor:pointer}}
[data-deskc-copy]:hover{{color:#1d2433;border-color:#2f5bea}}
html[data-deskc-full] [data-deskc-copy]{{display:block}}
@media print{{[data-deskc-copy]{{display:none!important}}}}
</style>
<script>
(() => {{
const full = () => document.documentElement.setAttribute("data-deskc-full", "");
if (parent === window) full();
addEventListener("message", (e) => {{ if (e.source === parent && e.data?.deskc === "pins") full(); }});
}})();
window.deskcReady = Promise.resolve(window.deskcReady).then(async () => {{
  if (!window.hljs) return;
  hljs.configure({{ ignoreUnescapedHTML: true }});
  for (const code of document.querySelectorAll("pre > code")) {{
    const named = /(?:^|\\s)language-([\\w+#-]+)/.exec(code.className);
    if (named && hljs.getLanguage(named[1]) && !code.classList.contains("hljs")) hljs.highlightElement(code);
  }}
  dispatchEvent(new Event("deskc-drawn"));  // the words are the same, but in other elements
}});
window.deskcReady.then(() => {{
  if (window.deskcSlides || !window.hljs) return;
  const copy = async (text) => {{
    try {{ await navigator.clipboard.writeText(text); return true; }} catch {{}}
    // A page with no origin of its own may not use the clipboard: select and copy instead.
    const box = document.createElement("textarea");
    box.value = text;
    box.style.cssText = "position:fixed;top:0;left:0;opacity:0";
    document.body.append(box);
    box.select();
    let done = false;
    try {{ done = document.execCommand("copy"); }} catch {{}}
    box.remove();
    return done;
  }};
  const shown = [];
  for (const pre of document.querySelectorAll("pre")) {{
    const code = pre.querySelector(":scope > code");
    if (!code) continue;
    const b = document.createElement("button");
    b.textContent = "Copy";
    b.setAttribute("data-deskc-copy", "");
    b.onclick = async () => {{
      b.textContent = (await copy(code.textContent)) ? "Copied" : "Not copied";
      setTimeout(() => {{ b.textContent = "Copy"; }}, 1500);
    }};
    document.documentElement.append(b);
    shown.push([pre, b]);
  }}
  const place = () => {{
    for (const [pre, b] of shown) {{
      const r = pre.getBoundingClientRect();
      b.style.top = `${{r.top + scrollY + 6}}px`;
      b.style.left = `${{r.right + scrollX - b.offsetWidth - 6}}px`;
    }}
  }};
  // The buttons show once the board says the view is full size: place them then.
  addEventListener("message", (e) => {{ if (e.source === parent && e.data?.deskc === "pins") setTimeout(place); }});
  new ResizeObserver(place).observe(document.body);
  addEventListener("deskc-drawn", place);
  addEventListener("resize", place);
  place();
}});
</script>"""


def has_code(page: str) -> bool:
    """Whether a page has a block of code."""
    return CODE_BLOCK.search(page) is not None
