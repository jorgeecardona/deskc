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

from deskc.render import markdown_html

MAX_TEXT = 20_000  # characters of one output; the rest is cut
MAX_IMAGE = 3_000_000  # characters of one image, as base64
BASE64 = re.compile(r"^[A-Za-z0-9+/=\s]+$")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
IMAGES = ("image/png", "image/jpeg", "image/svg+xml")

NOTEBOOK_STYLE = """<style>
html{--nb-in:#307fc1; --nb-out:#d84315; --nb-box:#f5f5f5; --nb-edge:#cfcfcf; --nb-err:#fdecea;
  --nb-gutter:6.4em}
.nb-cell{margin:1.4em 0}
.nb-row{display:grid;grid-template-columns:var(--nb-gutter) minmax(0,1fr);column-gap:.5em;
  align-items:start}
.nb-prompt{font:.72em/2.1 var(--mono);text-align:right;white-space:nowrap;color:var(--nb-in)}
.nb-prompt.out{color:var(--nb-out)}
.nb-box{background:var(--nb-box);border:1px solid var(--nb-edge);border-radius:2px;
  padding:.35em .7em;overflow:auto}
.nb-box pre{margin:0;padding:0;border:0;background:none;min-height:30px}
.nb-row.out{margin-top:.5em}
.nb-body{min-width:0;overflow:auto}
.nb-body pre{border:0;padding:0;margin:0;font-size:.8em;white-space:pre-wrap;
  overflow-wrap:anywhere}
.nb-body pre.err{background:var(--nb-err);padding:.5em .7em;color:#000}
.nb-body img{max-width:100%;height:auto}
.nb-body iframe{display:block;width:100%;height:3em;border:0;background:none}
.nb-md{margin:1.2em 0}
@media (max-width:640px){
  .nb-row{grid-template-columns:minmax(0,1fr);row-gap:.1em}
  .nb-prompt{text-align:left;line-height:1.6}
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

# The base style of an HTML output: a pandas table as JupyterLab draws it.
FRAME_STYLE = (
    "<style>body{margin:0;font:13px/1.4 Inter,system-ui,sans-serif;color:#000;overflow:auto}"
    "table{border:none;border-collapse:collapse;border-spacing:0;font-size:13px;table-layout:fixed}"
    "thead{border-bottom:1px solid #000;vertical-align:bottom}"
    "tr,th,td{text-align:right;vertical-align:middle;padding:.5em;line-height:normal;"
    "white-space:normal;max-width:none;border:none}"
    "th{font-weight:bold}tbody tr:nth-child(odd){background:#f5f5f5}"
    "tbody tr:hover{background:rgba(66,165,245,.2)}</style>"
)

# Runs in the frame, and only this script: the frame's policy allows one script, by its nonce.
FRAME_SCRIPT = (
    "<script nonce=\"{nonce}\">"
    "function s(){{parent.postMessage({{nbHeight:document.documentElement.scrollHeight}},\"*\")}}"
    "addEventListener(\"load\",s);new ResizeObserver(s).observe(document.body)</script>"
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
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"script-src 'nonce-{nonce}';"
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
        return _pre(_text(out.get("text")), "err" if out.get("name") == "stderr" else ""), ""
    if kind == "error":
        trace = "\n".join(str(line) for line in cast("list[Any]", out.get("traceback") or []))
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
        return f'<div class="nb-md">{markdown_html(source)}</div>' if source.strip() else ""
    if cell.get("cell_type") != "code":
        return ""
    count = cell.get("execution_count")
    prompt = f"In [{count if isinstance(count, int) else ' '}]:"
    rows = (
        f'<div class="nb-row"><span class="nb-prompt">{prompt}</span><div class="nb-box">'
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


def notebook_html(text: str) -> str:
    """The body of a notebook's page. A file that is not a notebook shows why."""
    try:
        book = load_notebook(text)
    except ValueError as exc:
        return f"<p>{html.escape(str(exc))}</p>"
    language = _language(book)
    cells = "".join(_cell(c, language) for c in cast("list[object]", book["cells"]))
    return NOTEBOOK_STYLE + (cells or "<p>This notebook has no cells.</p>")
