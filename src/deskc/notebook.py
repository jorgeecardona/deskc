"""A Jupyter notebook (``.ipynb``) as a page to read.

The page shows the text cells, the code with its colours, and what each cell printed or drew,
as it was saved, laid out as in JupyterLab. Nothing runs. An HTML output is shown in a frame
that runs no script.
"""

from __future__ import annotations

import html
import json
import re
import secrets
from typing import Any, cast

from deskc.notebook_look import look_css
from deskc.render import markdown_html

MAX_TEXT = 20_000  # characters of one output; the rest is cut
MAX_IMAGE = 3_000_000  # characters of one image, as base64
BASE64 = re.compile(r"^[A-Za-z0-9+/=\s]+$")
RULE = re.compile(r"^-{10,}\s*$")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
IMAGES = ("image/png", "image/jpeg", "image/svg+xml")

STRUCTURE = """
html{--paper:var(--nb-page); --ink:var(--nb-ink); --mute:var(--nb-mute); --nb-gutter:4.8em;
  --nb-err:#fdecea; --nb-warn:#fff6ed}
.nb-cell,.nb-md{position:relative;background:var(--nb-cell-bg);border:var(--nb-cell-border);
  border-radius:var(--nb-radius);box-shadow:var(--nb-shadow);margin:var(--nb-gap) 0;overflow:hidden;
  font-size:calc(1em*var(--nb-zoom))}
.nb-md{background:var(--nb-md-bg);border:var(--nb-md-border);padding:var(--nb-md-pad);
  font-family:var(--nb-text)}
.nb-md :is(h1,h2,h3,h4){font-family:var(--nb-head)}
.nb-md h2{padding-bottom:.3em;border-bottom:var(--nb-h2-rule)}
.nb-row{display:grid;grid-template-columns:var(--nb-gutter) minmax(0,1fr);column-gap:.6em;
  align-items:start;padding:.75em 1em}
.nb-row.in{background:var(--nb-box);color:var(--nb-code);box-shadow:inset 3px 0 0 var(--nb-accent);
  -webkit-print-color-adjust:exact;print-color-adjust:exact}
.nb-row.out{background:var(--nb-outbg);border-top:var(--nb-out-line)}
.nb-row.out+.nb-row.out{border-top:0;padding-top:0}
.nb-prompt,.nb-box pre,.nb-box code,.nb-body pre,.nb-body code{font-family:var(--nb-mono)}
.nb-prompt{font-weight:600;font-size:.78em;line-height:2;text-align:right;white-space:nowrap;
  color:var(--nb-accent)}
.nb-prompt.out{color:var(--nb-out)}
.nb-box{min-width:0;overflow:auto}
.nb-box pre,.nb-body pre{margin:0;padding:0;border:0;background:none;font-size:.84em;
  white-space:pre-wrap;overflow-wrap:anywhere}
.nb-box pre{min-height:1.5em;padding-right:4.2em}
.nb-box code{color:var(--nb-code)}
.nb-box .hljs-comment,.nb-box .hljs-quote{color:var(--nb-c-comment)}
.nb-box .hljs-keyword,.nb-box .hljs-selector-tag,.nb-box .hljs-doctag{color:var(--nb-c-keyword)}
.nb-box .hljs-string,.nb-box .hljs-regexp,.nb-box .hljs-template-tag{color:var(--nb-c-string)}
.nb-box .hljs-number,.nb-box .hljs-literal,.nb-box .hljs-symbol,.nb-box .hljs-bullet,
.nb-box .hljs-attr,.nb-box .hljs-attribute,.nb-box .hljs-property{color:var(--nb-c-number)}
.nb-box .hljs-title,.nb-box .hljs-section,.nb-box .hljs-selector-id,
.nb-box .hljs-selector-class{color:var(--nb-c-title)}
.nb-box .hljs-built_in,.nb-box .hljs-type,.nb-box .hljs-name,.nb-box .hljs-meta,
.nb-box .hljs-variable,.nb-box .hljs-template-variable{color:var(--nb-c-builtin)}
.nb-body{min-width:0;overflow:auto;color:var(--nb-ink)}
.nb-body pre.err{background:var(--nb-err);padding:.6em .8em;color:#000;border-radius:0 3px 3px 0;
  border-left:3px solid #d92d20}
.nb-body pre.warn{background:var(--nb-warn);padding:.6em .8em;color:#000;border-radius:0 3px 3px 0;
  border-left:3px solid #f79009}
.nb-body img{max-width:100%;height:auto}
.nb-body iframe{display:block;width:100%;height:3em;border:0;background:none}
.nb-view>:first-child{margin-top:0;padding-right:5.5em}
.nb-view>:last-child{margin-bottom:0}
.nb-md .nb-src{display:none;margin:2.2em 0 0;border:0;padding:0 4.2em 0 0;white-space:pre-wrap}
.nb-tog{appearance:none;position:absolute;top:.5em;right:.6em;margin:0;cursor:pointer;
  font:12px/1.6 var(--sans);color:var(--nb-mute);border:1px solid var(--nb-edge);border-radius:4px;
  padding:0 .7em;background:var(--nb-card)}
.nb-tog::before{content:"Markdown"}
.nb-tog:checked::before{content:"Preview"}
.nb-tog:hover{color:var(--nb-ink)}
.nb-tog:checked~.nb-view{display:none}
.nb-tog:checked~.nb-src{display:block}
"""

NOTEBOOK_STYLE = (
    "<style>"
    + look_css()
    + STRUCTURE
    + """@media (max-width:640px){
  .nb-row{grid-template-columns:minmax(0,1fr);row-gap:.2em;padding:.6em .8em}
  .nb-prompt{text-align:left;line-height:1.6}
  .nb-box pre{font-size:.76em;padding-right:3.6em}
}
</style>
<script>
addEventListener("message",function(e){
  var h=e.data&&e.data.nbHeight;
  if(typeof h!=="number")return;
  document.querySelectorAll("iframe.nb-frame").forEach(function(f){
    if(f.contentWindow===e.source)f.style.height=Math.min(Math.ceil(h),4000)+"px";
  });
});
</script>"""
)

# The base style of an HTML output: a data frame as a clean table, numbers right-aligned.
FRAME_STYLE = (
    "<style>body{margin:0;background:#fff;color:#1f2328;font:14px/1.45 Inter,system-ui,sans-serif;"
    "overflow:auto;font-variant-numeric:tabular-nums}"
    "table{border-collapse:separate;border-spacing:0;border:1px solid #d0d5dd;border-radius:6px;"
    "table-layout:auto}"
    "th,td{padding:.45em .9em;text-align:right;vertical-align:middle;border:0;"
    "border-bottom:1px solid #e6e8ec;white-space:nowrap}"
    "thead th{background:#f1f3f5;color:#344054;font-weight:600;border-bottom:1px solid #d0d5dd}"
    "tbody th{background:#f7f8fa;color:#667085;font-weight:600}"
    "tbody tr:last-child>*{border-bottom:0}"
    "tbody tr:hover>td{background:#eef5ff}</style>"
)

# Runs in the frame, and only this script: the frame's policy allows one script, by its nonce.
FRAME_SCRIPT = (
    '<script nonce="{nonce}">'
    'function s(){{parent.postMessage({{nbHeight:document.documentElement.scrollHeight}},"*")}}'
    'addEventListener("load",s);new ResizeObserver(s).observe(document.body)</script>'
)


def _text(value: object) -> str:
    """A notebook field that is a list of lines, or one text, as one text."""
    if isinstance(value, list):
        return "".join(str(part) for part in cast("list[object]", value))
    return value if isinstance(value, str) else ""


def _cut(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "\n… (cut)"


def _pre(text: str, extra: str = "") -> str:
    return f'<pre class="{extra}">{html.escape(_cut(ANSI.sub("", text)))}</pre>'


def _image(mime: str, data: object) -> str:
    """An ``img`` of base64 data, or "" if the data is not base64 or too large."""
    body = _text(data)
    if len(body) > MAX_IMAGE or not BASE64.match(body):
        return ""
    return f'<img alt="output" src="data:{mime};base64,{"".join(body.split())}">'


def _drawn(bundle: dict[str, Any]) -> str:
    """The HTML of the best form of one result of a cell, from its mime types."""
    for mime in IMAGES:
        if mime in bundle and (shown := _image(mime, bundle[mime])):
            return shown
    if "text/html" in bundle:
        # A table of a data frame shows, a script of the notebook does not run: the frame has no
        # origin, and its policy allows only the one script that sends the page its height.
        nonce = secrets.token_hex(16)
        policy = (
            f'<meta http-equiv="Content-Security-Policy" content="script-src \'nonce-{nonce}\';'
            " object-src 'none'; base-uri 'none'; form-action 'none'\">"
        )
        body = _cut(_text(bundle["text/html"]))
        page = html.escape(
            policy + FRAME_STYLE + body + FRAME_SCRIPT.format(nonce=nonce), quote=True
        )
        return f'<iframe class="nb-frame" sandbox="allow-scripts" srcdoc="{page}"></iframe>'
    if "text/markdown" in bundle:
        return markdown_html(_text(bundle["text/markdown"]))
    return _pre(_text(bundle["text/plain"])) if "text/plain" in bundle else ""


def _output(raw: object) -> tuple[str, str]:
    """The HTML of one output of a code cell, and its ``Out [n]:`` prompt ("" if it has none)."""
    if not isinstance(raw, dict):
        return "", ""
    out = cast("dict[str, Any]", raw)
    kind = out.get("output_type")
    if kind == "stream":
        return _pre(_text(out.get("text")), "warn" if out.get("name") == "stderr" else ""), ""
    if kind == "error":
        lines = (str(line) for line in cast("list[Any]", out.get("traceback") or []))
        trace = "\n".join(line for line in lines if not RULE.match(ANSI.sub("", line)))
        return _pre(trace or f"{out.get('ename', '')}: {out.get('evalue', '')}", "err"), ""
    data = out.get("data")
    body = _drawn(cast("dict[str, Any]", data)) if isinstance(data, dict) else ""
    count = out.get("execution_count")
    prompt = f"Out [{count}]:" if kind == "execute_result" and isinstance(count, int) else ""
    return body, prompt


def _language(book: dict[str, Any]) -> str:
    meta = book.get("metadata")
    info: dict[str, Any] = {}
    if isinstance(meta, dict):
        found = cast("dict[str, Any]", meta).get("language_info")
        info = cast("dict[str, Any]", found) if isinstance(found, dict) else {}
    name = info.get("name")
    return re.sub(r"[^a-z0-9+#-]", "", name.lower()) if isinstance(name, str) else "python"


def _cell(raw: object, language: str) -> str:
    if not isinstance(raw, dict):
        return ""
    cell = cast("dict[str, Any]", raw)
    source = _text(cell.get("source"))
    if cell.get("cell_type") == "markdown":
        if not source.strip():
            return ""
        return (
            '<div class="nb-md"><input type="checkbox" class="nb-tog" '
            'aria-label="Show the markdown text">'
            f'<div class="nb-view">{markdown_html(source)}</div>'
            f'<pre class="nb-src"><code class="language-markdown">{html.escape(source)}</code></pre>'
            "</div>"
        )
    if cell.get("cell_type") != "code":
        return ""
    count = cell.get("execution_count")
    prompt = f"In [{count if isinstance(count, int) else ' '}]:"
    rows = (
        f'<div class="nb-row in"><span class="nb-prompt">{prompt}</span><div class="nb-box">'
        f'<pre><code class="language-{language}">{html.escape(source)}</code></pre></div></div>'
        if source.strip()
        else ""
    )
    for raw_out in cast("list[object]", cell.get("outputs") or []):
        body, out_prompt = _output(raw_out)
        if body:
            rows += (
                f'<div class="nb-row out"><span class="nb-prompt out">{out_prompt}</span>'
                f'<div class="nb-body">{body}</div></div>'
            )
    return f'<div class="nb-cell">{rows}</div>' if rows else ""


def load_notebook(text: str) -> dict[str, Any]:
    """The notebook in ``text``. Raise ``ValueError`` if it is not a notebook."""
    try:
        book: Any = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not a notebook: {exc}") from exc
    if not isinstance(book, dict) or not isinstance(
        cast("dict[str, Any]", book).get("cells"), list
    ):
        raise ValueError("not a notebook: it has no cells (only nbformat 4 is read)")  # noqa: TRY004
    return cast("dict[str, Any]", book)


def notebook_title(text: str) -> str | None:
    """The first ``# heading`` of a notebook's text cells, or None."""
    try:
        book = load_notebook(text)
    except ValueError:
        return None
    for raw in cast("list[object]", book["cells"]):
        if isinstance(raw, dict) and cast("dict[str, Any]", raw).get("cell_type") == "markdown":
            for line in _text(cast("dict[str, Any]", raw).get("source")).splitlines():
                if line.startswith("# "):
                    return line[2:].strip()
    return None


def notebook_html(text: str, *, strict: bool = False) -> str:
    """The body of a notebook's page.

    With ``strict=True`` (used when serving a document page) raises ``ValueError`` for files that
    are not valid notebooks, so the server returns 404 instead of a 200 error paragraph. That lets
    the board skip a reload while the file is still being written and retry when the write is done.

    With ``strict=False`` (the default, used in tests and previews) returns an error paragraph
    instead, so callers that do not expect exceptions keep working.
    """
    try:
        book = load_notebook(text)
    except ValueError as exc:
        if strict:
            raise
        return f"<p>{html.escape(str(exc))}</p>"
    language = _language(book)
    cells = "".join(_cell(c, language) for c in cast("list[object]", book["cells"]))
    return NOTEBOOK_STYLE + (cells or "<p>This notebook has no cells.</p>")
