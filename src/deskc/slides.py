"""A document shown as slides: one at a time, 1280 by 720, moved with the arrow keys.

A slide is a ``<section>``. In markdown, a line that is only ``---`` starts the next slide.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from deskc.render import MARKDOWN_CSS

FENCE = re.compile(r"^(`{3,}|~{3,})")
SECTION = re.compile(r"<section[\s>]", re.IGNORECASE)


def slide_breaks(lines: Sequence[str]) -> list[int]:
    """The lines that end a slide: ``---`` outside a code block."""
    breaks: list[int] = []
    fence = ""
    for number, line in enumerate(lines):
        found = FENCE.match(line)
        if fence:
            if found and found[1].startswith(fence) and not line[len(found[1]) :].strip():
                fence = ""
        elif found:
            fence = found[1]
        elif line.rstrip() == "---":
            breaks.append(number)
    return breaks


def split_slides(body: str) -> list[str]:
    """The markdown of each slide. ``---`` inside a code block does not split; empty ones drop."""
    lines = body.splitlines()
    ends = [*slide_breaks(lines), len(lines)]
    starts = [0, *(end + 1 for end in ends[:-1])]
    texts = ("\n".join(lines[a:b]).strip("\n") for a, b in zip(starts, ends, strict=True))
    return [text for text in texts if text.strip()]


STYLE = (
    """<!doctype html><meta charset="utf-8"><style>
html{background:#2b2f3a}
body{margin:0;font:28px/1.45 system-ui,sans-serif;color:#1d2433}
h1{font-size:56px;line-height:1.15;margin:0 0 .6em} h2{font-size:42px;line-height:1.2;margin:0 0 .6em}
h3{font-size:32px;margin:0 0 .5em} li{margin:.3em 0}
img,svg,canvas,video{max-width:100%} img{max-height:540px}
code{background:#f0f2f6;padding:1px 6px;border-radius:6px;font-size:.85em}
pre{background:#f0f2f6;padding:16px;overflow:auto;border-radius:8px} pre code{padding:0}
table{border-collapse:collapse;font-size:.85em} td,th{border:1px solid #d5d9e2;padding:6px 14px}
blockquote{margin:0;padding-left:20px;border-left:5px solid #d5d9e2;color:#5b6477}
section[data-deskc-slide]{position:fixed!important;left:50%!important;top:calc(50% - 16px)!important;
  width:1280px!important;height:720px!important;margin:0!important;box-sizing:border-box;padding:64px 80px;
  overflow:auto;background:#fff;transform:translate(-50%,-50%) scale(var(--deskc-scale,1))!important}
@media screen{section[data-deskc-slide]:not([data-deskc-current]){display:none!important}}
[data-deskc-bar]{position:fixed;left:8px;right:8px;bottom:6px;display:flex;justify-content:center;gap:4px;overflow:auto}
[data-deskc-bar] button{all:unset;cursor:pointer;min-width:22px;text-align:center;border-radius:5px;
  font:12px/20px system-ui;color:#c9ced9}
[data-deskc-bar] button.changed{background:#2e9e5b;color:#fff}
[data-deskc-bar] button.current{background:#fff;color:#1d2433}
[data-deskc-bar] button.current.changed{box-shadow:0 0 0 2px #2e9e5b}
@page{size:1280px 720px;margin:0}
@media print{html{background:none} [data-deskc-bar]{display:none}
  section[data-deskc-slide]{position:relative!important;left:0!important;top:0!important;transform:none!important;
    overflow:hidden;break-after:page}
  section[data-deskc-slide]:last-of-type{break-after:auto}}
"""
    + MARKDOWN_CSS
    + """</style><body>
"""
)

# The numbers are outside <body>, so pins and comments on selected words do not see them.
SCRIPT = """
<script>
(() => {
window.deskcSlides = true;
const slides = [...document.querySelectorAll("section")].filter((s) => !s.parentElement.closest("section"));
if (!slides.length) return;
let current = 0;
const bar = document.createElement("nav");
bar.setAttribute("data-deskc-bar", "");
const numbers = slides.map((s, i) => {
  s.setAttribute("data-deskc-slide", "");
  const b = document.createElement("button");
  b.textContent = i + 1;
  b.onclick = () => go(i + 1);
  bar.append(b);
  return b;
});
const paint = () => {
  slides.forEach((s, i) => s.toggleAttribute("data-deskc-current", i === current));
  numbers.forEach((b, i) => b.classList.toggle("current", i === current));
};
const fit = () => document.documentElement.style.setProperty(
  "--deskc-scale", Math.min(innerWidth / 1280, Math.max(1, innerHeight - 32) / 720));
const go = (n) => {
  current = Math.min(slides.length, Math.max(1, n)) - 1;
  getSelection().removeAllRanges();
  paint();
  dispatchEvent(new Event("resize"));  // pin markers are drawn again
  // In its own tab a page is its own parent: it would answer itself without end.
  if (parent !== window) parent.postMessage({ deskc: "slide", n: current + 1 }, "*");
};
const STEPS = { ArrowRight: 1, ArrowDown: 1, PageDown: 1, " ": 1, ArrowLeft: -1, ArrowUp: -1, PageUp: -1,
  Home: -slides.length, End: slides.length };
addEventListener("keydown", (e) => {
  if (!(e.key in STEPS) || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented
    || e.target.closest?.("input, textarea, select")) return;
  if (e.key === " " && e.target.closest?.("button, summary, [role=button]")) return;  // press it
  e.preventDefault();
  go(current + 1 + STEPS[e.key]);
});
addEventListener("message", (e) => {
  const m = e.data;
  if (parent === window || e.source !== parent || !m || m.deskc !== "slide") return;
  go(m.n ?? current + 1 + (STEPS[m.key] || 0));
});
addEventListener("resize", fit);
addEventListener("load", () => slides.forEach((s, i) => numbers[i].classList.toggle("changed", !!s.querySelector("[data-deskc-new]"))));
document.documentElement.append(bar);
fit();
paint();
})();
</script>"""


def deck_page(sections: str) -> str:
    """A full page that shows the ``<section>`` elements in ``sections`` as slides."""
    return f"{STYLE}{sections}{SCRIPT}"
