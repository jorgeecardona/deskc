"""A Jupyter notebook (``.ipynb``) as a page to read.

The page shows the text cells, the code with its colours, and what each cell printed or drew,
as it was saved. Nothing runs. An HTML output is shown in a frame that runs no script.
"""

from __future__ import annotations

import html
import json
import re
from typing import Any, cast

from deskc.render import markdown_html

MAX_TEXT = 20_000  # characters of one output; the rest is cut
MAX_IMAGE = 3_000_000  # characters of one image, as base64
BASE64 = re.compile(r"^[A-Za-z0-9+/=\s]+$")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
IMAGES = ("image/png", "image/jpeg", "image/svg+xml")

NOTEBOOK_STYLE = """<style>
.nb-cell{margin:1.4em 0}
.nb-in{display:grid;grid-template-columns:3.6em 1fr;column-gap:.6em;align-items:start}
.nb-in pre{margin:0}
.nb-label{font:.72em/1.9 var(--sans);color:var(--mute);text-align:right;letter-spacing:.04em;
  text-transform:uppercase;white-space:nowrap}
.nb-out{margin:.5em 0 0 4.2em}
.nb-out pre{border:0;padding:0;margin:0;font-size:.8em;white-space:pre-wrap;overflow-wrap:anywhere}
.nb-out pre.err{color:#9b2c1f}
.nb-out img{max-width:100%;height:auto}
.nb-out iframe{width:100%;height:200px;border:1px solid var(--line);background:#fff;resize:vertical}
.nb-md{margin:1.2em 0}
@media (max-width:640px){.nb-in{grid-template-columns:1fr}.nb-label{text-align:left}.nb-out{margin-left:0}}
</style>"""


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
        # A frame with no permissions: a table of a data frame shows, a script does not run.
        page = html.escape(_cut(_text(bundle["text/html"])), quote=True)
        return f'<iframe sandbox="" loading="lazy" srcdoc="{page}"></iframe>'
    if "text/markdown" in bundle:
        return markdown_html(_text(bundle["text/markdown"]))
    return _pre(_text(bundle["text/plain"])) if "text/plain" in bundle else ""


def _output(raw: object) -> str:
    """The HTML of one output of a code cell."""
    if not isinstance(raw, dict):
        return ""
    out = cast("dict[str, Any]", raw)
    kind = out.get("output_type")
    if kind == "stream":
        return _pre(_text(out.get("text")), "err" if out.get("name") == "stderr" else "")
    if kind == "error":
        trace = "\n".join(str(line) for line in cast("list[Any]", out.get("traceback") or []))
        return _pre(trace or f"{out.get('ename', '')}: {out.get('evalue', '')}", "err")
    data = out.get("data")
    return _drawn(cast("dict[str, Any]", data)) if isinstance(data, dict) else ""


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
    label = f"In [{count}]" if isinstance(count, int) else "In"
    code = (
        f'<div class="nb-in"><span class="nb-label">{label}</span>'
        f'<pre><code class="language-{language}">{html.escape(source)}</code></pre></div>'
        if source.strip()
        else ""
    )
    outputs = "".join(_output(o) for o in cast("list[object]", cell.get("outputs") or []))
    return (
        f'<div class="nb-cell">{code}<div class="nb-out">{outputs}</div></div>'
        if outputs
        else (f'<div class="nb-cell">{code}</div>' if code else "")
    )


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
